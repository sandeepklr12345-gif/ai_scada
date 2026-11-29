"""Elexon forced gas outages: the three gates re-run with revision histories and 24 months of events.

    python -m scripts.outage_risk.elexon_gas_revisions --register-dir DIR [--out DIR]

Settings are in ``config/elexon_gas_revisions_protocol.json``, written before any in-scope gate number was
computed on the combined files; the report records its SHA-256. The gas audit protocol (scope, floors, cut-off
time) and the fetch protocol are fixed by hash. Inputs: the held extract (``raw/elexon``) and the files fetched
under the fetch protocol (``raw/elexon_revisions``). Each message is seen as of the held retrieval time, so
the two windows are comparable. G2 is strict: one in-scope message with a gap in its revisions fails it.
This module never trains a model, never touches the network, and is read-only on the register folder.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from scripts.data_audit.outage_register_audit import manifest_items, verify_files
from scripts.outage_risk import elexon_gas as eg
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "elexon_gas_revisions_protocol.json"
FETCH_PROTOCOL_PATH = PROJECT_ROOT / "config" / "elexon_revisions_protocol.json"
DEFAULT_OUT = eg.DEFAULT_OUT
FETCHED = Path("raw") / "elexon_revisions"
RECORD_COLUMNS = ("id",) + eg.COLUMNS
RECORD_FILES = (("detail_earlier.jsonl", "earlier"), ("detail_revisions.jsonl", "revisions"))
BUCKETS = ([0, 1, 2, 5, 20, np.inf], ["1", "2", "3-5", "6-20", "21+"])


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "fixed_by_hash", "inputs", "cutoff", "gates", "reproduction_check", "decision", "outputs"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


def check_fixed_inputs(protocol: dict, paths: Optional[Dict[str, Path]] = None) -> Dict[str, dict]:
    paths = paths or {"gas_audit_protocol": eg.PROTOCOL_PATH, "revisions_fetch_protocol": FETCH_PROTOCOL_PATH}
    out = {}
    for name, spec in protocol["fixed_by_hash"].items():
        digest = sha256_file(Path(paths[name]))
        if digest != spec["sha256"]:
            raise ValueError(f"{spec['file']} differs from the hash declared in the re-run protocol")
        out[name] = {"file": spec["file"], "sha256": digest}
    return out


# --------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------

def _records(messages: Iterable[dict], source: str) -> List[dict]:
    return [{**{c: m.get(c) for c in RECORD_COLUMNS}, "source": source} for m in messages]


def load_records(register_dir: Path, verify: bool = True) -> Tuple[pd.DataFrame, dict]:
    """One row per stored revision from the held files and the fetched files, with the source of each."""
    register_dir = Path(register_dir)
    items = manifest_items(register_dir)["elexon_json"]
    held_integrity = verify_files(items) if verify else {"checked": 0, "problems": [], "skipped": True}
    if held_integrity["problems"]:
        raise ValueError(f"{len(held_integrity['problems'])} held Elexon file(s) differ from the manifest: "
                         f"{held_integrity['problems'][:3]}")
    held_manifest_path = register_dir / "raw" / "elexon" / "manifest.json"
    held_manifest = json.loads(held_manifest_path.read_text(encoding="utf-8"))
    fetched_dir = register_dir / FETCHED
    fetched_manifest_path = fetched_dir / "manifest.json"
    fetched = json.loads(fetched_manifest_path.read_text(encoding="utf-8"))
    if fetched["status"] != "complete" or any(fetched["pending"].values()):
        raise ValueError(f"the fetched files are not complete: status {fetched['status']}, pending {fetched['pending']}")
    fetched_items = [(name, fetched_dir / name, spec["sha256"], spec["size_bytes"]) for name, spec in fetched["files"].items()]
    fetched_integrity = verify_files(fetched_items) if verify else {"checked": 0, "problems": [], "skipped": True}
    if fetched_integrity["problems"]:
        raise ValueError(f"{len(fetched_integrity['problems'])} fetched file(s) differ from their manifest: "
                         f"{fetched_integrity['problems'][:3]}")
    rows: List[dict] = []
    for label, path, _sha, _size in items:
        if label.startswith("detail/"):
            rows += _records(json.loads(path.read_bytes())["data"], "held")
    for name, source in RECORD_FILES:
        with open(fetched_dir / name, encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows += _records(json.loads(line)["response"].get("data", []), source)
    frame = pd.DataFrame(rows, columns=list(RECORD_COLUMNS) + ["source"])
    by_source = {k: int(v) for k, v in frame["source"].value_counts().items()}
    duplicated = frame.duplicated("id", keep=False)
    if duplicated.any() and frame[duplicated].drop(columns="source").drop_duplicates()["id"].duplicated().any():
        raise ValueError("records with the same id differ between the files")
    frame = frame.drop_duplicates("id", keep="first").reset_index(drop=True)
    for column in eg.TIME_COLUMNS:
        frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
    meta = {
        "held": {"source": held_manifest["source"], "window": list(held_manifest["window"]),
                 "retrieved_utc": held_manifest["retrieved_utc"], "manifest_sha256": sha256_file(held_manifest_path),
                 "integrity": {"checked": held_integrity["checked"], "problems": 0,
                               "skipped": bool(held_integrity.get("skipped", False))}},
        "fetched": {"manifest_sha256": sha256_file(fetched_manifest_path), "protocol_sha256": fetched["protocol"]["sha256"],
                    "status": fetched["status"], "integrity": {"checked": fetched_integrity["checked"], "problems": 0,
                                                              "skipped": bool(fetched_integrity.get("skipped", False))}},
        "records_by_source": by_source,
        "duplicate_ids_across_files": int(duplicated.sum() // 2) if duplicated.any() else 0,
        "records_loaded": int(len(frame)),
    }
    return frame, meta


# --------------------------------------------------------------------------
# state at the cut-off
# --------------------------------------------------------------------------

SOURCE_RANK = {"held": 0, "earlier": 1, "revisions": 2}


def state_at(frame: pd.DataFrame, cutoff: pd.Timestamp) -> Tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(state of each message at the cut-off, the records published by then, counts).

    The state is the record with the highest revisionNumber among those published by the cut-off. Ties (amendment 1
    of the protocol): the record the listing gave (held file, then earlier-window detail file, then the history),
    then the later publishTime, then the higher id.
    """
    usable = frame[frame["mrid"].notna()]
    kept = usable[usable["publishTime"] <= cutoff].copy()
    kept["_rank"] = kept["source"].map(SOURCE_RANK)
    kept = kept.sort_values(["mrid", "revisionNumber", "_rank", "publishTime", "id"],
                            ascending=[True, False, True, False, False], kind="stable").drop(columns="_rank")
    state = kept.drop_duplicates("mrid", keep="first")
    top = kept["revisionNumber"] == kept.groupby("mrid")["revisionNumber"].transform("max")
    counts = {
        "records": int(len(frame)),
        "no_mrid": int(len(frame) - len(usable)),
        "no_publish_time": int(usable["publishTime"].isna().sum()),
        "published_after_cutoff": int((usable["publishTime"] > cutoff).sum()),
        "messages_seen": int(usable["mrid"].nunique()),
        "messages_with_a_record_by_cutoff": int(len(state)),
        "messages_dropped_for_having_none": int(usable["mrid"].nunique() - len(state)),
        "messages_with_tied_top_revision": int((kept[top].groupby("mrid").size() > 1).sum()),
    }
    return state.reset_index(drop=True), kept, counts


# --------------------------------------------------------------------------
# histories
# --------------------------------------------------------------------------

def message_histories(rows: pd.DataFrame) -> pd.DataFrame:
    """Per mrid: stored rows, lowest and highest revision number, distinct numbers, complete, numbers missing."""
    g = rows.groupby("mrid")["revisionNumber"].agg(["count", "min", "max", "nunique"])
    g["complete"] = (g["count"] == g["max"]) & (g["nunique"] == g["count"]) & (g["min"] >= 1)
    g["missing"] = g["max"] - g["nunique"]
    return g


def _split(hist: pd.DataFrame, key: pd.Series) -> Dict[str, dict]:
    d = pd.DataFrame({"key": key.reindex(hist.index).astype(str), "gap": ~hist["complete"]})
    g = d.groupby("key")["gap"].agg(["size", "sum"])
    return {str(k): {"messages": int(r["size"]), "with_gaps": int(r["sum"])} for k, r in g.iterrows()}


def anatomy(hist: pd.DataFrame, status: pd.Series, held_mrids: set) -> dict:
    n = int(len(hist))
    if n == 0:
        return {"messages": 0, "highest_revision_above_1": 0, "complete": 0, "with_gaps": 0, "share_complete": None}
    gap = ~hist["complete"]
    where = pd.Series(np.where(hist.index.isin(held_mrids), "in the held extract", "earlier window only"), index=hist.index)
    bucket = pd.Series(pd.cut(hist["max"], bins=BUCKETS[0], labels=BUCKETS[1]).astype(str), index=hist.index)
    return {
        "messages": n,
        "highest_revision_above_1": int((hist["max"] > 1).sum()),
        "complete": int(hist["complete"].sum()),
        "with_gaps": int(gap.sum()),
        "share_complete": float(hist["complete"].mean()),
        "gap_patterns_not_exclusive": {
            "revision_1_missing": int((gap & (hist["min"] > 1)).sum()),
            "later_revisions_missing": int((gap & (hist["min"] == 1) & (hist["missing"] > 0)).sum()),
            "duplicate_revision_numbers": int((hist["count"] > hist["nunique"]).sum()),
            "exactly_one_revision_missing": int((gap & (hist["missing"] == 1)).sum()),
        },
        "by_window": _split(hist, where),
        "by_status": _split(hist, status),
        "by_highest_revision": _split(hist, bucket),
    }


def first_revision_delay(rows: pd.DataFrame, in_scope: set) -> dict:
    first = rows[(rows["revisionNumber"] == 1) & rows["mrid"].isin(in_scope)]
    ok = first[first["publishTime"].notna() & first["eventStartTime"].notna()]
    delay = ((ok["publishTime"] - ok["eventStartTime"]) // pd.Timedelta(1, "s")).to_numpy(dtype=float) / 3600.0
    return {
        "subset": "in-scope messages whose revision 1 is present; delay is that record's publishTime minus its eventStartTime",
        "n": int(len(ok)),
        "hours_after_start": eg._quantiles(delay),
        "share_published_after_start": float((delay > 0).mean()) if delay.size else None,
        "in_scope_messages_without_revision_1": int(len(in_scope) - first["mrid"].nunique()),
    }


# --------------------------------------------------------------------------
# the re-run
# --------------------------------------------------------------------------

def _window_ns(text: str) -> int:
    return int((eg._parse_utc(text) - eg.EPOCH) // eg.ONE_NS)


def reproduction_check(frame: pd.DataFrame, state: pd.DataFrame, gas_protocol: dict, retrieval: pd.Timestamp,
                       held_window_start: str) -> dict:
    """The held messages as of the cut-off must be the held records, and give the same six variants."""
    held = frame[frame["source"] == "held"].sort_values(["mrid", "revisionNumber"], kind="stable").drop_duplicates("mrid", keep="last")
    seen = state[state["mrid"].isin(set(held["mrid"]))]
    merged = held[["mrid", "id"]].merge(seen[["mrid", "id"]], on="mrid", how="left", suffixes=("_held", "_state"))
    changed = int((merged["id_held"] != merged["id_state"]).sum())
    start = _window_ns(held_window_start)
    from_held = eg.variant_table(eg.forced_gas_scope(held, gas_protocol)[0], gas_protocol, retrieval, start)[0]
    from_state = eg.variant_table(eg.forced_gas_scope(seen, gas_protocol)[0], gas_protocol, retrieval, start)[0]
    same = _clean(from_held) == _clean(from_state)
    result = {"held_messages": int(len(held)), "held_messages_whose_state_record_differs": changed,
              "variants_equal": bool(same), "held_primary_episodes": from_held["primary"]["episodes"],
              "held_primary_units": from_held["primary"]["units"], "passes": changed == 0 and same}
    if not result["passes"]:
        raise ValueError(f"reproduction check failed: {changed} held message(s) have another state record at the cut-off, "
                         f"variants equal: {same}")
    return result


def run_rerun(frame: pd.DataFrame, meta: dict, gas_protocol: dict, protocol: dict) -> dict:
    retrieval = eg._parse_utc(meta["held"]["retrieved_utc"])
    cutoff = eg._parse_utc(protocol["cutoff"]["utc"])
    declared = eg._parse_utc(gas_protocol["scope"]["retrieval_utc"])
    if not (retrieval == cutoff == declared):
        raise ValueError(f"held retrieval time {retrieval}, declared cut-off {cutoff} and the gas audit's {declared} differ")
    window = [protocol["inputs"]["combined_window"]["from"], protocol["inputs"]["combined_window"]["to"]]
    state, kept, counts = state_at(frame, cutoff)
    repro = reproduction_check(frame, state, gas_protocol, retrieval, meta["held"]["window"][0])
    scoped, funnel = eg.forced_gas_scope(state, gas_protocol)
    variants, primary_messages, primary_episodes = eg.variant_table(scoped, gas_protocol, retrieval, _window_ns(window[0]))
    primary = variants["primary"]
    statuses = gas_protocol["scope"]["primary_statuses"]
    in_scope = scoped[scoped["eventStatus"].isin(statuses)]
    rows = kept[kept["mrid"].isin(set(in_scope["mrid"]))]
    history = eg.history_check(rows)
    gates = eg.apply_gates(gas_protocol, primary, history, window)
    hist = message_histories(rows)
    held_mrids = set(frame.loc[frame["source"] == "held", "mrid"])
    status = in_scope.set_index("mrid")["eventStatus"]
    all_rows = kept[kept["mrid"].isin(set(scoped["mrid"]))]
    # information only: the primary variant without the messages whose histories are not complete
    complete = set(hist.index[hist["complete"]]) if len(hist) else set()
    spec = eg.variant_specs(gas_protocol)[0]
    kept_scope = scoped[scoped["mrid"].isin(complete)]
    prepared, _ = eg.prepare_messages(kept_scope, spec["unit_key"], spec["statuses"], retrieval)
    episodes = eg.build_episodes(prepared, spec["gap"], int((retrieval - eg.EPOCH) // eg.ONE_NS))
    floor = gas_protocol["gates"]["G1_count"]
    complete_only = {"episodes": int(len(episodes)), "units": int(episodes["unit"].nunique()) if len(episodes) else 0}
    complete_only["g1_floor_holds"] = (complete_only["episodes"] >= floor["min_forced_episodes"]
                                       and complete_only["units"] >= floor["min_units_with_a_forced_episode"])
    fails = [k for k in ("G1_count", "G2_point_in_time", "G3_span") if not gates[k]["passes"]]
    decision = ("gates_pass: the Elia protocol may be run on the gas panel, under its own declared protocol" if gates["all_pass"]
                else "descriptive_only: no gas model is trained")
    revisions = None if hist.empty else {**eg._quantiles(hist["max"].to_numpy(), qs=(0.5, 0.9)), "max": int(hist["max"].max())}
    unit_list = sorted(primary_episodes["unit"].unique()) if len(primary_episodes) else []
    return {
        "state_at_cutoff": counts,
        "reproduction_check": repro,
        "funnel": funnel,
        "status_counts_in_scope": {k: int(v) for k, v in scoped["eventStatus"].value_counts().items()},
        "variants": variants,
        "primary_episodes_by_start_month": eg.episodes_by_month(primary_episodes),
        "primary_capacity": eg.capacity_summary(primary_messages, unit_list),
        "revision_history": history,
        "g2_anatomy_primary_statuses": anatomy(hist, status, held_mrids),
        "g2_completeness_every_status": {k: v for k, v in anatomy(message_histories(all_rows), scoped.set_index("mrid")["eventStatus"],
                                                                 held_mrids).items() if k in ("messages", "complete", "with_gaps", "share_complete")},
        "revisions_per_in_scope_message": revisions,
        "first_revision_delay": first_revision_delay(rows, set(in_scope["mrid"])),
        "information_only": {"label": "information only; the decision uses the strict G2",
                             "primary_without_incomplete_histories": complete_only},
        "gates": gates,
        "failing_gates": fails,
        "decision": decision,
    }


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH, verify: bool = True) -> dict:
    protocol = load_protocol(protocol_path)
    fixed = check_fixed_inputs(protocol)
    gas_protocol = eg.load_protocol()
    frame, meta = load_records(register_dir, verify=verify)
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Re-run of the three gates for a second-source Elia run on Elexon forced gas outages (Great Britain), with "
                  "revision histories and 24 months of events. Research only. No model is trained here."),
        "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "owner_decision": protocol["owner_decision"], "content": protocol},
        "fixed_inputs": fixed,
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"), "module_sha256": module_hash},
        "data": meta,
        "results": run_rerun(frame, meta, gas_protocol, protocol),
    }
    return _clean(report)


# --------------------------------------------------------------------------
# markdown
# --------------------------------------------------------------------------

def render_markdown(report: dict) -> str:
    r, d, p = report["results"], report["data"], report["protocol"]
    g, v = r["gates"], r["variants"]["primary"]
    a, c = r["g2_anatomy_primary_statuses"], r["state_at_cutoff"]
    ok = lambda b: "pass" if b else "FAIL"  # noqa: E731
    pct, num = eg._pct, eg._num
    L = [
        "# Elexon forced gas outages: the gates re-run with revision histories", "",
        f"Run `{report['run_id']}`. Protocol `{p['file']}` (SHA-256 `{p['sha256'][:12]}`, declared {p['declared_utc']}), written before "
        "any in-scope gate number was computed on the combined files. Nothing is committed, so this is a declared protocol, not a "
        "registered pre-registration. " + p["owner_decision"], "",
        f"Held extract {d['held']['source']} ({d['held']['window'][0]} to {d['held']['window'][1]}, retrieved {d['held']['retrieved_utc']}) plus "
        f"the fetched files (status {d['fetched']['status']}); {d['records_loaded']:,} records ("
        + ", ".join(f"{k} {n:,}" for k, n in d["records_by_source"].items())
        + f"). Every file checked against its manifest: {d['held']['integrity']['checked'] + d['fetched']['integrity']['checked']} files, "
        f"{d['held']['integrity']['problems'] + d['fetched']['integrity']['problems']} differ. Each message is seen as of "
        f"{p['content']['cutoff']['utc']}: {c['published_after_cutoff']} records published later were left out and "
        f"{c['messages_dropped_for_having_none']} messages with no earlier record were dropped. "
        f"{c['messages_with_tied_top_revision']} messages have two or more records with the same highest revision number.", "",
        *[f"Amendment {x['number']} ({x['declared_utc']}; the protocol before it had SHA-256 `{x['previous_sha256'][:12]}`): "
          f"{x['reason'].split('. ')[0]}. {x['message_state_amended']}" for x in p["content"].get("amendments", [])], "",
        f"**Decision: {r['decision']}.**" + (f" Failing: {', '.join(r['failing_gates'])}." if r["failing_gates"] else ""), "",
        "## Gates (G2 strict)", "", "| Gate | Result | Detail |", "|---|---|---|",
        f"| G1 count | {ok(g['G1_count']['passes'])} | {g['G1_count']['episodes']} episodes on {g['G1_count']['units']} units; "
        f"floor {g['G1_count']['needed_episodes']} on {g['G1_count']['needed_units']} |",
        f"| G2 point in time | {ok(g['G2_point_in_time']['passes'])} | {a['complete']} of {a['messages']} in-scope messages "
        f"({pct(g['G2_point_in_time']['share_of_messages_with_full_history'])}) carry every revision 1 to n; {a['with_gaps']} do not |",
        f"| G3 span | {ok(g['G3_span']['passes'])} | {g['G3_span']['months']} months; needs {g['G3_span']['needed_months']} |", "",
        "G3's 15-month floor was declared after the 12-month window was known, so that gate is a design choice, not an independent test. "
        "G1 was fixed before the first extract was looked at.", "",
        "## Reproduction of the held extract", "",
        f"The {r['reproduction_check']['held_messages']:,} held messages, seen as of the cut-off, are the held records themselves "
        f"({r['reproduction_check']['held_messages_whose_state_record_differs']} differ) and give the same six variants "
        f"({r['reproduction_check']['held_primary_episodes']} primary episodes on {r['reproduction_check']['held_primary_units']} units "
        "for the held window alone).", "",
        "## G2 anatomy, in-scope messages (Active and Inactive)", "",
        f"- {a['messages']} messages; {a['highest_revision_above_1']} have a highest revision above 1; {a['complete']} are complete; "
        f"{a['with_gaps']} have gaps ({pct(1 - a['share_complete']) if a['share_complete'] is not None else 'n/a'}).",
    ]
    if a["messages"]:
        pat = a["gap_patterns_not_exclusive"]
        L += [f"- Gap patterns (not exclusive): revision 1 missing {pat['revision_1_missing']}; later revisions missing "
              f"{pat['later_revisions_missing']}; duplicate revision numbers {pat['duplicate_revision_numbers']}; exactly one revision "
              f"missing {pat['exactly_one_revision_missing']}.",
              "- By window: " + "; ".join(f"{k} {x['with_gaps']} of {x['messages']}" for k, x in a["by_window"].items()) + ".",
              "- By status: " + "; ".join(f"{k} {x['with_gaps']} of {x['messages']}" for k, x in a["by_status"].items()) + ".",
              "- By highest revision: " + "; ".join(f"{k} {x['with_gaps']} of {x['messages']}" for k, x in a["by_highest_revision"].items()) + "."]
    e = r["g2_completeness_every_status"]
    L += [f"- In-scope messages of every status: {e.get('complete')} of {e.get('messages')} complete ({pct(e.get('share_complete'))}).", ""]
    rv, fd = r["revisions_per_in_scope_message"] or {}, r["first_revision_delay"]
    dh = fd["hours_after_start"] or {}
    io = r["information_only"]["primary_without_incomplete_histories"]
    L += ["## Descriptive", "",
          f"- Revisions per in-scope message (highest number): median {num(rv.get('p50'), 0)}, p90 {num(rv.get('p90'), 0)}, max {rv.get('max', 'n/a')}.",
          f"- Publication delay of revision 1 ({fd['subset']}): n {fd['n']}; median {num(dh.get('p50'))} h relative to the start (negative is before), "
          f"p10 {num(dh.get('p10'))} h, p90 {num(dh.get('p90'))} h; {pct(fd['share_published_after_start'])} published after the start; "
          f"{fd['in_scope_messages_without_revision_1']} in-scope messages lack revision 1.",
          f"- **Information only** ({r['information_only']['label']}): with the messages whose histories are not complete dropped, the primary "
          f"variant has {io['episodes']} episodes on {io['units']} units; the G1 floor would {'still hold' if io['g1_floor_holds'] else 'not hold'}.", "",
          "## Funnel", "", "| Step | Messages |", "|---|---|"]
    L += [f"| {s['step']} | {s['n']:,} |" for s in r["funnel"]]
    L += ["", "Status of the in-scope messages: " + ", ".join(f"{k} {n}" for k, n in r["status_counts_in_scope"].items()) + ".", "",
          "## Episodes under each declared setting", "",
          "| Setting | Messages | Units | Episodes | Open | Median per unit | Max per unit | Units with 3+ |", "|---|---|---|---|---|---|---|---|"]
    for name, x in r["variants"].items():
        y = x["episodes_per_unit"] or {}
        L.append(f"| {name} | {x['messages']} | {x['units']} | {x['episodes']} | {x['open_episodes']} | {num(y.get('median'))} | "
                 f"{y.get('max', 'n/a')} | {y.get('units_with_3_or_more', 'n/a')} |")
    dur = v["closed_episode_duration_hours"] or {}
    L += ["", f"- Primary: closed episode duration (hours) p10 {num(dur.get('p10'))}, median {num(dur.get('p50'))}, p90 {num(dur.get('p90'))}; "
          f"{v['open_episodes']} open episodes cut at the cut-off; {v['episodes_starting_before_window']} start before the window; "
          f"{v['overlapping_messages_before_merge']} messages overlap an earlier one of the same unit.",
          "- Dropped before counting: " + ", ".join(f"{k} {n}" for k, n in v["dropped"].items()) + ".", "",
          "Episodes by start month: " + ", ".join(f"{k} {n}" for k, n in r["primary_episodes_by_start_month"].items()) + ".", "",
          "## Limits", "",
          "- Seen as of the held retrieval time: later revisions of earlier-window messages are left out, so the two windows are comparable.",
          "- The earlier window was fetched on 2026-11-20 and the held window on 2026-11-12; only the revisions published by the cut-off are used.",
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
    (args.out / "elexon_gas_revisions.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "elexon_gas_revisions.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}: {report['results']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
