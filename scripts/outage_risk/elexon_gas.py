"""Elexon REMIT forced gas outages: declared audit and gate for a second-source Elia run.

    python -m scripts.outage_risk.elexon_gas --register-dir DIR

DIR is the outage register folder (``raw/elexon/detail/*.json`` plus its manifest). Every
setting is read from ``config/elexon_gas_protocol.json``, written before any gas count
existed; the report records its SHA-256.

What it does: verifies every stored file against the manifest, narrows 16k messages to
forced gas outages, merges them into episodes per unit with the same ``merge_intervals`` the
Elia pipeline uses, counts episodes and units under the declared setting and each declared
sensitivity, and applies three gates:

* G1 count: at least the declared episodes on at least the declared units.
* G2 point in time: every message comes with all of its revisions (the Elia protocol needs
  each revision's publication time).
* G3 span: enough months of event data for rolling windows.

If any gate fails the result is descriptive only. This module never trains a model; if all
three pass, the next step is to run the Elia protocol on the gas panel.

Read-only on the register folder. Counts and distributions only; no message is copied.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from scripts.data_audit.outage_register_audit import manifest_items, verify_files
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.episodes import merge_intervals
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "elexon_gas_protocol.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "outage_risk"
COLUMNS = (
    "mrid", "revisionNumber", "publishTime", "eventType", "unavailabilityType", "assetId",
    "affectedUnit", "fuelType", "normalCapacity", "unavailableCapacity", "eventStatus",
    "eventStartTime", "eventEndTime", "cause", "relatedInformation",
)
TIME_COLUMNS = ("publishTime", "eventStartTime", "eventEndTime")
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")
ONE_NS = pd.Timedelta(1, "ns")
HOUR_NS = 3_600_000_000_000
DAYS_PER_MONTH = 30.4375


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "scope", "unit_key", "episodes", "reasons", "gates"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


def _ns(series: pd.Series) -> np.ndarray:
    """tz-aware timestamps (no NaT) -> int64 nanoseconds since the epoch, at any resolution."""
    return ((series - EPOCH) // ONE_NS).to_numpy(dtype="int64")


def _parse_utc(text: str) -> pd.Timestamp:
    return pd.Timestamp(text).tz_convert("UTC") if pd.Timestamp(text).tzinfo else pd.Timestamp(text, tz="UTC")


# --------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------

def load_messages(register_dir: Path, verify: bool = True) -> Tuple[pd.DataFrame, dict]:
    """All stored REMIT messages (one row per stored message) and facts about the extract."""
    register_dir = Path(register_dir)
    items = manifest_items(register_dir)["elexon_json"]
    integrity = verify_files(items) if verify else {"checked": 0, "problems": [], "skipped": True}
    if integrity["problems"]:
        raise ValueError(f"{len(integrity['problems'])} Elexon file(s) differ from the manifest: "
                         f"{integrity['problems'][:3]}")
    manifest_path = register_dir / "raw" / "elexon" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rows: List[dict] = []
    for label, path, _sha, _size in items:
        if not label.startswith("detail/"):
            continue
        for message in json.loads(path.read_bytes())["data"]:
            rows.append({c: message.get(c) for c in COLUMNS})
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    for column in TIME_COLUMNS:
        frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
    meta = {
        "source": manifest["source"],
        "window": list(manifest["window"]),
        "retrieved_utc": manifest["retrieved_utc"],
        "manifest_sha256": sha256_file(manifest_path),
        "message_ids_in_manifest": manifest["message_ids"],
        "detail_files": sum(1 for label, *_ in items if label.startswith("detail/")),
        "integrity": {"checked": integrity["checked"], "problems": len(integrity["problems"]),
                      "skipped": bool(integrity.get("skipped", False))},
        "messages_loaded": int(len(frame)),
    }
    return frame, meta


# --------------------------------------------------------------------------
# scope and episodes
# --------------------------------------------------------------------------

def forced_gas_scope(messages: pd.DataFrame, protocol: dict) -> Tuple[pd.DataFrame, List[dict]]:
    """Messages in the declared scope (any status), plus the step-by-step funnel."""
    scope = protocol["scope"]
    funnel = [{"step": "all messages", "n": int(len(messages))}]
    frame = messages[messages["eventType"] == scope["eventType"]]
    funnel.append({"step": f"eventType = {scope['eventType']}", "n": int(len(frame))})
    frame = frame[frame["fuelType"] == scope["fuelType"]]
    funnel.append({"step": f"fuelType = {scope['fuelType']}", "n": int(len(frame))})
    forced = scope["forced"].split("=")[-1].strip()
    frame = frame[frame["unavailabilityType"] == forced]
    funnel.append({"step": f"unavailabilityType = {forced}", "n": int(len(frame))})
    return frame.copy(), funnel


def prepare_messages(frame: pd.DataFrame, unit_key: str, statuses: List[str],
                     retrieval: pd.Timestamp) -> Tuple[pd.DataFrame, dict]:
    """Apply a status list and a unit key; drop and count unusable rows; clip open ends."""
    out = frame[frame["eventStatus"].isin(statuses)].copy()
    dropped = {"status_not_in_list": int(len(frame) - len(out))}
    if unit_key == "assetId":
        unit = out["assetId"]
    elif unit_key == "affectedUnit":
        unit = out["affectedUnit"].where(out["affectedUnit"].fillna("").str.strip() != "", out["assetId"])
    else:
        raise ValueError(f"unknown unit key '{unit_key}'")
    out["unit"] = unit.fillna("").astype(str).str.strip()
    no_unit = out["unit"] == ""
    no_time = out["eventStartTime"].isna() | out["eventEndTime"].isna()
    dropped["no_unit_key"] = int(no_unit.sum())
    dropped["no_start_or_end_time"] = int((no_time & ~no_unit).sum())
    out = out[~no_unit & ~no_time]
    backwards = out["eventEndTime"] < out["eventStartTime"]
    dropped["end_before_start"] = int(backwards.sum())
    out = out[~backwards].copy()
    retrieval_ns = int((retrieval - EPOCH) // ONE_NS)
    out["start_ns"] = _ns(out["eventStartTime"])
    end_ns = _ns(out["eventEndTime"])
    out["open"] = end_ns > retrieval_ns
    out["end_ns"] = np.minimum(end_ns, retrieval_ns)
    dropped["starts_after_retrieval_kept"] = int((out["start_ns"] > retrieval_ns).sum())
    return out, dropped


def build_episodes(messages: pd.DataFrame, gap_hours: float, retrieval_ns: int) -> pd.DataFrame:
    """Episodes per unit: columns unit, start_ns, end_ns, open."""
    gap = int(round(gap_hours * HOUR_NS))
    units, starts, ends = [], [], []
    for unit, group in messages.groupby("unit", sort=True):
        s, e = merge_intervals(group["start_ns"].to_numpy(), group["end_ns"].to_numpy(), gap)
        units.append(np.full(s.shape, unit, dtype=object))
        starts.append(s)
        ends.append(e)
    if not units:
        return pd.DataFrame({"unit": [], "start_ns": [], "end_ns": [], "open": []})
    episodes = pd.DataFrame({"unit": np.concatenate(units), "start_ns": np.concatenate(starts),
                             "end_ns": np.concatenate(ends)})
    episodes["open"] = episodes["end_ns"] >= retrieval_ns
    return episodes


def overlapping_messages(messages: pd.DataFrame) -> int:
    """Messages that start before an earlier message of the same unit has ended."""
    if messages.empty:
        return 0
    ordered = messages.sort_values(["unit", "start_ns"], kind="stable")
    running = ordered.groupby("unit")["end_ns"].cummax()
    previous = running.groupby(ordered["unit"]).shift()
    return int((ordered["start_ns"] < previous).sum())


def _quantiles(values: np.ndarray, qs=(0.1, 0.5, 0.9)) -> Optional[dict]:
    values = np.asarray(values, dtype=float)
    if values.size == 0:
        return None
    return {f"p{int(q * 100)}": float(np.quantile(values, q)) for q in qs}


def summarise(messages: pd.DataFrame, episodes: pd.DataFrame, dropped: dict, window_start_ns: int) -> dict:
    per_unit = episodes.groupby("unit").size() if len(episodes) else pd.Series(dtype=int)
    closed = episodes[~episodes["open"]] if len(episodes) else episodes
    hours = (closed["end_ns"] - closed["start_ns"]).to_numpy(dtype=float) / HOUR_NS
    return {
        "messages": int(len(messages)),
        "units": int(per_unit.size),
        "episodes": int(len(episodes)),
        "open_episodes": int(episodes["open"].sum()) if len(episodes) else 0,
        "episodes_starting_before_window": int((episodes["start_ns"] < window_start_ns).sum()) if len(episodes) else 0,
        "episodes_per_unit": None if per_unit.empty else {
            "min": int(per_unit.min()), "median": float(per_unit.median()),
            "p90": float(per_unit.quantile(0.9)), "max": int(per_unit.max()),
            "units_with_3_or_more": int((per_unit >= 3).sum()),
        },
        "closed_episode_duration_hours": _quantiles(hours),
        "overlapping_messages_before_merge": overlapping_messages(messages),
        "dropped": dropped,
    }


# --------------------------------------------------------------------------
# gates
# --------------------------------------------------------------------------

def history_check(scope_all_status: pd.DataFrame) -> dict:
    """Does each message in scope come with revisions 1..n? (one stored row per revision)"""
    if scope_all_status.empty:
        return {"messages": 0, "complete": 0, "share_complete": None, "max_revision": None,
                "messages_with_revision_above_1": 0, "rows_per_message_max": None}
    g = scope_all_status.groupby("mrid")["revisionNumber"].agg(["count", "min", "max", "nunique"])
    complete = (g["count"] == g["max"]) & (g["nunique"] == g["count"]) & (g["min"] >= 1)
    return {
        "messages": int(len(g)),
        "complete": int(complete.sum()),
        "share_complete": float(complete.mean()),
        "max_revision": int(g["max"].max()),
        "messages_with_revision_above_1": int((g["max"] > 1).sum()),
        "rows_per_message_max": int(g["count"].max()),
    }


def apply_gates(protocol: dict, primary: dict, history: dict, window: List[str]) -> dict:
    gates = protocol["gates"]
    g1 = gates["G1_count"]
    months = (pd.Timestamp(window[1]) - pd.Timestamp(window[0])).days / DAYS_PER_MONTH
    g3_min = gates["G3_span"]["min_months_of_event_data"]
    out = {
        "G1_count": {
            "episodes": primary["episodes"], "units": primary["units"],
            "needed_episodes": g1["min_forced_episodes"], "needed_units": g1["min_units_with_a_forced_episode"],
            "passes": primary["episodes"] >= g1["min_forced_episodes"]
                      and primary["units"] >= g1["min_units_with_a_forced_episode"],
        },
        "G2_point_in_time": {
            "share_of_messages_with_full_history": history["share_complete"],
            "messages_with_revision_above_1": history["messages_with_revision_above_1"],
            "passes": history["messages"] > 0 and history["complete"] == history["messages"],
        },
        "G3_span": {
            "months": round(months, 2), "needed_months": g3_min, "passes": months >= g3_min,
        },
    }
    out["all_pass"] = all(out[k]["passes"] for k in ("G1_count", "G2_point_in_time", "G3_span"))
    return out


def fuller_fetch_needs(gate_result: dict) -> List[str]:
    needs = []
    if not gate_result["G2_point_in_time"]["passes"]:
        needs.append("Every revision of each in-scope message with its own publication time. The stored files "
                     "hold the latest revision only. Whether the Elexon Insights API serves revision histories "
                     "has not been checked; fetching them is a download and needs the user's yes.")
    if not gate_result["G3_span"]["passes"]:
        g3 = gate_result["G3_span"]
        needs.append(f"At least {g3['needed_months']} months of event data (the stored window is "
                     f"{g3['months']} months). An earlier window is a download and needs the user's yes.")
    if not gate_result["G1_count"]["passes"]:
        g1 = gate_result["G1_count"]
        needs.append(f"More forced gas episodes or units ({g1['episodes']} episodes on {g1['units']} units "
                     f"against {g1['needed_episodes']} on {g1['needed_units']}).")
    return needs


# --------------------------------------------------------------------------
# descriptive extras
# --------------------------------------------------------------------------

def reason_summary(messages: pd.DataFrame, uninformative: List[str]) -> dict:
    text = messages["relatedInformation"].fillna("").astype(str).str.strip().str.lower()
    cause = messages["cause"].fillna("").astype(str).str.strip()
    empty = text == ""
    status_note = text.str.startswith("status changed to")
    listed = text.isin(set(uninformative)) & ~empty
    n = len(messages)
    top_text = text[~empty].str.slice(0, 60).value_counts().head(10)
    return {
        "field_used": "relatedInformation (free text); cause is a category",
        "messages": int(n),
        "uninformative_share": float((empty | listed).mean()) if n else None,
        "empty_share": float(empty.mean()) if n else None,
        "declared_list_share": float(listed.mean()) if n else None,
        "status_change_note_share": float(status_note.mean()) if n else None,
        "top_related_information": [{"text": k, "n": int(v)} for k, v in top_text.items()],
        "cause_values": [{"cause": k or "(empty)", "n": int(v)} for k, v in cause.value_counts().head(10).items()],
    }


def publication_delay(messages: pd.DataFrame) -> dict:
    """publishTime minus start, only where the stored message is revision 1 (never revised)."""
    first = messages[messages["revisionNumber"] == 1]
    ok = first[first["publishTime"].notna()]
    delay = ((ok["publishTime"] - ok["eventStartTime"]) // pd.Timedelta(1, "s")).to_numpy(dtype=float) / 3600.0
    return {
        "subset": "messages whose latest stored revision is revision 1 (never revised); biased towards simple outages",
        "n": int(len(ok)),
        "hours_after_start": _quantiles(delay),
        "share_published_after_start": float((delay > 0).mean()) if delay.size else None,
    }


def post_hoc_checks(messages: pd.DataFrame) -> dict:
    """Added after the first run, not in the declared settings."""
    normal = messages["normalCapacity"]
    lost = messages["unavailableCapacity"]
    usable = normal.notna() & lost.notna() & (normal > 0)
    full = (lost[usable] >= 0.9 * normal[usable])
    return {
        "label": "post hoc: added after the first run, not in the declared settings",
        "messages_with_both_capacities": int(usable.sum()),
        "share_unavailable_at_least_90pct_of_normal": float(full.mean()) if usable.any() else None,
    }


def capacity_summary(messages: pd.DataFrame, units_with_episodes: List[str]) -> dict:
    cap = messages[messages["unit"].isin(units_with_episodes)].groupby("unit")["normalCapacity"].median()
    cap = cap.dropna()
    return {"units_with_capacity": int(cap.size),
            "normal_capacity_mw": None if cap.empty else {
                "min": float(cap.min()), "median": float(cap.median()), "max": float(cap.max()),
                "sum": float(cap.sum())}}


def episodes_by_month(episodes: pd.DataFrame) -> Dict[str, int]:
    if episodes.empty:
        return {}
    months = pd.to_datetime(episodes["start_ns"], unit="ns", utc=True).dt.strftime("%Y-%m")
    return {k: int(v) for k, v in months.value_counts().sort_index().items()}


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def variant_specs(protocol: dict) -> List[dict]:
    scope, unit, ep = protocol["scope"], protocol["unit_key"], protocol["episodes"]
    primary_gap = ep["primary_merge_gap_hours"]
    specs = [
        {"name": "primary", "statuses": scope["primary_statuses"], "unit_key": unit["primary"], "gap": primary_gap},
        {"name": "active_only", "statuses": scope["sensitivity_statuses"], "unit_key": unit["primary"], "gap": primary_gap},
        {"name": "unit_key_affectedUnit", "statuses": scope["primary_statuses"], "unit_key": "affectedUnit", "gap": primary_gap},
    ]
    specs += [{"name": f"gap_{g}h", "statuses": scope["primary_statuses"], "unit_key": unit["primary"], "gap": g}
              for g in ep["sensitivity_merge_gap_hours"]]
    return specs


def variant_table(scoped: pd.DataFrame, protocol: dict, retrieval: pd.Timestamp,
                  window_start_ns: int) -> Tuple[Dict[str, dict], pd.DataFrame, pd.DataFrame]:
    """The declared variants on the scoped messages: {name: setting and summary}, primary messages, primary episodes."""
    retrieval_ns = int((retrieval - EPOCH) // ONE_NS)
    variants: Dict[str, dict] = {}
    primary_messages = primary_episodes = None
    for spec in variant_specs(protocol):
        prepared, dropped = prepare_messages(scoped, spec["unit_key"], spec["statuses"], retrieval)
        episodes = build_episodes(prepared, spec["gap"], retrieval_ns)
        variants[spec["name"]] = {"setting": {k: spec[k] for k in ("statuses", "unit_key", "gap")},
                                  **summarise(prepared, episodes, dropped, window_start_ns)}
        if spec["name"] == "primary":
            primary_messages, primary_episodes = prepared, episodes
    return variants, primary_messages, primary_episodes


def run_audit(messages: pd.DataFrame, meta: dict, protocol: dict) -> dict:
    retrieval = _parse_utc(meta["retrieved_utc"])
    declared = _parse_utc(protocol["scope"]["retrieval_utc"])
    if retrieval != declared:
        raise ValueError(f"manifest retrieval time {retrieval} differs from the declared {declared}")
    window_start_ns = int((_parse_utc(meta["window"][0]) - EPOCH) // ONE_NS)
    scoped, funnel = forced_gas_scope(messages, protocol)
    status_counts = {k: int(v) for k, v in scoped["eventStatus"].value_counts().items()}
    variants, primary_messages, primary_episodes = variant_table(scoped, protocol, retrieval, window_start_ns)
    primary = variants["primary"]
    units_any_gas = messages[(messages["eventType"] == protocol["scope"]["eventType"])
                             & (messages["fuelType"] == protocol["scope"]["fuelType"])]["assetId"].nunique()
    history = history_check(scoped[scoped["eventStatus"].isin(protocol["scope"]["primary_statuses"])])
    gate_result = apply_gates(protocol, primary, history, meta["window"])
    unit_list = sorted(primary_episodes["unit"].unique()) if len(primary_episodes) else []
    decision = ("gates_pass: run the Elia protocol on the gas panel" if gate_result["all_pass"]
                else "descriptive_only: no gas model is trained")
    return {
        "funnel": funnel,
        "status_counts_in_scope": status_counts,
        "variants": variants,
        "gas_units_with_any_production_unavailability_message": int(units_any_gas),
        "share_of_gas_units_with_a_forced_episode": (primary["units"] / units_any_gas) if units_any_gas else None,
        "primary_episodes_by_start_month": episodes_by_month(primary_episodes),
        "primary_capacity": capacity_summary(primary_messages, unit_list),
        "primary_reasons": reason_summary(primary_messages, protocol["reasons"]["uninformative"]),
        "primary_publication_delay": publication_delay(primary_messages),
        "post_hoc": post_hoc_checks(primary_messages),
        "revision_history": history,
        "gates": gate_result,
        "decision": decision,
        "fuller_fetch_needs": fuller_fetch_needs(gate_result),
    }


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH, verify: bool = True) -> dict:
    protocol = load_protocol(protocol_path)
    messages, meta = load_messages(register_dir, verify=verify)
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Audit of the Elexon REMIT extract for forced gas outages (Great Britain), and the gate for "
                  "running the Elia protocol on it. Research only. No model is trained here."),
        "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "data": meta,
        "results": run_audit(messages, meta, protocol),
    }
    return _clean(report)


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _num(x, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def render_markdown(report: dict) -> str:
    r, d = report["results"], report["data"]
    p, g = r["variants"]["primary"], r["gates"]
    ok = lambda b: "pass" if b else "FAIL"  # noqa: E731
    L = [
        "# Elexon forced gas outages: audit and gate", "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` "
        f"(SHA-256 `{report['protocol']['sha256'][:12]}`, declared {report['protocol']['declared_utc']}), "
        "written before any gas episode or unit was counted. Nothing is committed, so this is a declared "
        "protocol, not a registered pre-registration.", "",
        f"Source {d['source']}, window {d['window'][0]} to {d['window'][1]}, retrieved {d['retrieved_utc']}. "
        f"{d['messages_loaded']:,} messages from {d['detail_files']} message files; "
        f"{d['integrity']['checked']} files in the manifest (message files and weekly id lists) checked, "
        f"{d['integrity']['problems']} differ.", "",
        f"**Decision: {r['decision']}.**", "",
        "## Gates", "",
        "| Gate | Result | Detail |", "|---|---|---|",
        f"| G1 count | {ok(g['G1_count']['passes'])} | {g['G1_count']['episodes']} episodes on "
        f"{g['G1_count']['units']} units; floor {g['G1_count']['needed_episodes']} on {g['G1_count']['needed_units']} |",
        f"| G2 point in time | {ok(g['G2_point_in_time']['passes'])} | "
        f"{_pct(g['G2_point_in_time']['share_of_messages_with_full_history'])} of messages carry all their revisions; "
        f"{g['G2_point_in_time']['messages_with_revision_above_1']} have a revision above 1 |",
        f"| G3 span | {ok(g['G3_span']['passes'])} | {g['G3_span']['months']} months; needs {g['G3_span']['needed_months']} |", "",
        "G3's 15-month floor was declared after the 12-month window was known, so that gate is a design "
        "choice, not an independent test. G1 was fixed before the extract was looked at.", "",
        "## Funnel", "", "| Step | Messages |", "|---|---|",
    ]
    L += [f"| {s['step']} | {s['n']:,} |" for s in r["funnel"]]
    L += ["", "Status of the in-scope messages: "
          + ", ".join(f"{k} {v}" for k, v in r["status_counts_in_scope"].items()) + ".", "",
          "## Episodes under each declared setting", "",
          "| Setting | Messages | Units | Episodes | Open | Median per unit | Max per unit | Units with 3+ |",
          "|---|---|---|---|---|---|---|---|"]
    for name, v in r["variants"].items():
        e = v["episodes_per_unit"] or {}
        L.append(f"| {name} | {v['messages']} | {v['units']} | {v['episodes']} | {v['open_episodes']} | "
                 f"{_num(e.get('median'))} | {e.get('max', 'n/a')} | {e.get('units_with_3_or_more', 'n/a')} |")
    dur = p["closed_episode_duration_hours"] or {}
    cap = r["primary_capacity"]["normal_capacity_mw"] or {}
    dl = r["primary_publication_delay"]
    rs = r["primary_reasons"]
    L += ["", "## Primary setting, descriptive", "",
          f"- Gas units with any production unavailability message: {r['gas_units_with_any_production_unavailability_message']}; "
          f"{_pct(r['share_of_gas_units_with_a_forced_episode'])} of them have a forced episode.",
          f"- Closed episode duration (hours): p10 {_num(dur.get('p10'))}, median {_num(dur.get('p50'))}, p90 {_num(dur.get('p90'))}. "
          f"{p['open_episodes']} open episodes are cut at the retrieval time and left out of this.",
          f"- Normal capacity of units with a forced episode (MW): min {_num(cap.get('min'), 0)}, "
          f"median {_num(cap.get('median'), 0)}, max {_num(cap.get('max'), 0)}, sum {_num(cap.get('sum'), 0)}.",
          f"- Messages overlapping an earlier message of the same unit before merging: {p['overlapping_messages_before_merge']}.",
          f"- Episodes starting before the window opened: {p['episodes_starting_before_window']}.",
          f"- Reason text (`relatedInformation`): {_pct(rs['empty_share'])} empty, {_pct(rs['declared_list_share'])} on the "
          f"declared uninformative list (total {_pct(rs['uninformative_share'])}); another {_pct(rs['status_change_note_share'])} "
          "is the system note 'Status changed to ...', which replaces the original reason in the stored latest revision.",
          f"- Publication delay ({dl['subset']}): n {dl['n']}; published {_num((dl['hours_after_start'] or {}).get('p50'))} h "
          f"relative to the start time at the median (negative is before), p10 {_num((dl['hours_after_start'] or {}).get('p10'))} h, "
          f"p90 {_num((dl['hours_after_start'] or {}).get('p90'))} h; {_pct(dl['share_published_after_start'])} published after the start.",
          f"- Post hoc (added after the first run): {_pct(r['post_hoc']['share_unavailable_at_least_90pct_of_normal'])} of "
          f"{r['post_hoc']['messages_with_both_capacities']} messages take at least 90% of normal capacity out; the rest are partial.",
          "- Dropped before counting: " + ", ".join(f"{k} {v}" for k, v in p["dropped"].items()) + ".", "",
          "Episodes by start month: " + ", ".join(f"{k} {v}" for k, v in r["primary_episodes_by_start_month"].items()) + ".", ""]
    if r["fuller_fetch_needs"]:
        L += ["## What a fuller fetch would need", ""] + [f"- {n}" for n in r["fuller_fetch_needs"]] + [""]
    L += ["## Limits", "",
          "- The files hold the latest revision of each message, so the state of a message at an earlier time "
          "cannot be rebuilt.",
          "- Counts depend on the merge gap and the unit key; every declared sensitivity is shown, none is selected.",
          "- Great Britain gas units only. Nothing here concerns the 600 MW unit.", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", required=True, type=Path)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--allow-hash-mismatch", action="store_true")
    args = parser.parse_args(argv)
    report = build_report(args.register_dir, args.protocol, verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "elexon_gas_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "elexon_gas_audit.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}: {report['results']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
