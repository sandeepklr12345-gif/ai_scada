"""CEA daily outage report: repair of station and reason texts cut at a page break.

    python -m scripts.outage_risk.cea_repair --register-dir DIR [--out DIR]

DIR is the outage register folder. Every rule and threshold is read from
``config/cea_repair_protocol.json``, written before the repair was applied; the report records its
SHA-256. Read-only on the register folder.

A table row that straddles a page break is printed on both pages: station and reason cells are cut
by lines (first lines on page p, the rest on page p+1), every other cell is printed in full twice.
In the parsed rows the two halves are adjacent. The repair:

1. finds the pairs (adjacent rows, consecutive pages, equal in every other cell) and joins the halves;
2. validates the joined names against listings of the same state, unit and start that were not cut;
3. rebuilds the events with a re-implementation of the register builder and checks that, on the
   unrepaired rows, it reproduces every compared field of every register event;
4. runs the descriptive study on the repaired rows and on the original rows and reports both.

If any acceptance check fails the report says so and the unrepaired results stay the ones to use.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from scripts.outage_risk import cea_descriptive as cd
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "cea_repair_protocol.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "outage_risk"
PAIR_KEYS = ("source_file", "state", "unit_no", "start", "return",
             "planned_mw", "forced_major_mw", "forced_minor_mw", "others_mw")
MW_CLASSES = (("planned_mw", "Planned Maintenance"), ("forced_major_mw", "Forced Maintenance (Major)"),
              ("forced_minor_mw", "Forced Maintenance (Minor)"), ("others_mw", "Others Maintenance"))
NO_CLASS = "not stated (all MW columns 0.00)"
EVENT_KEY = ["station", "unit_no", "start"]
UNIT_START = ["state", "unit_no", "start"]
COMPARED = ("station_name", "unit_name", "start_time_source", "end_time_source", "end_kind", "start_utc", "end_utc",
            "duration_h", "outage_class_source", "outage_class_norm", "unavailable_mw", "cause_text_source",
            "cause_group", "mapping_version", "first_seen_date", "last_seen_date", "snapshot_date", "left_truncated",
            "revision", "source_file", "source_sha256")
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "pair_rule", "merge_rule", "validation", "rebuild", "recount", "outputs"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


# --------------------------------------------------------------------------
# pairs and the merge
# --------------------------------------------------------------------------

def squash(text: pd.Series) -> pd.Series:
    """Runs of white space collapse to one space; leading and trailing white space goes."""
    return text.str.split().str.join(" ")


def join_text(top: pd.Series, bottom: pd.Series) -> pd.Series:
    """top + space + bottom; once if equal; the other if one is empty."""
    joined = (top + " " + bottom).where(top != bottom, top)
    return joined.where(bottom != "", top).where(top != "", bottom)


def find_pairs(daily: pd.DataFrame) -> Tuple[np.ndarray, dict]:
    """Positions of the top halves. Candidate: rows i and i+1 of one file, consecutive pages, equal in every
    other cell. A candidate that shares a row with another candidate is dropped (a row has one partner)."""
    n = len(daily)
    if n < 2:
        return np.empty(0, dtype=int), {"candidate_pairs": 0, "candidates_sharing_a_row": 0}
    same = np.ones(n - 1, dtype=bool)
    for col in PAIR_KEYS:
        values = daily[col].to_numpy()
        same &= values[1:] == values[:-1]
    page = daily["page"].astype(int).to_numpy()
    same &= page[1:] == page[:-1] + 1
    cand = np.flatnonzero(same)
    clash = np.zeros(len(cand), dtype=bool)
    touching = cand[1:] == cand[:-1] + 1
    clash[1:] |= touching
    clash[:-1] |= touching
    return cand[~clash], {"candidate_pairs": int(len(cand)), "candidates_sharing_a_row": int(clash.sum())}


def merge_pairs(daily: pd.DataFrame, top: np.ndarray, keep_halves: bool = False) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """(repaired rows, one record per pair). The merged row keeps the top half's page and every other cell.

    ``keep_halves`` adds station_top, station_bottom, reason_top, reason_bottom and page_bottom (empty on rows
    that were never cut) so a merged row can be checked against the PDF as the two halves as printed.
    """
    daily = daily.reset_index(drop=True)
    cols = ["report_date", "page", "state", "unit_no", "start"]
    pairs = daily.iloc[top][cols].reset_index(drop=True)
    for name in ("station", "reason"):
        t = squash(daily[name].iloc[top].reset_index(drop=True))
        b = squash(daily[name].iloc[top + 1].reset_index(drop=True))
        pairs[f"top_{name}"], pairs[f"bottom_{name}"], pairs[name] = t, b, join_text(t, b)
    repaired = daily.copy()
    for name in ("station", "reason"):
        repaired.loc[top, name] = pairs[name].to_numpy()
    if keep_halves:
        for name in ("station", "reason"):
            for half in ("top", "bottom"):
                repaired[f"{name}_{half}"] = ""
                repaired.loc[top, f"{name}_{half}"] = pairs[f"{half}_{name}"].to_numpy()
        repaired["page_bottom"] = ""
        repaired.loc[top, "page_bottom"] = daily["page"].iloc[top + 1].to_numpy()
    repaired = repaired.drop(index=top + 1).reset_index(drop=True)
    return repaired, pairs


def pair_statistics(pairs: pd.DataFrame, daily_rows: int, stats: dict) -> dict:
    same_station = pairs["top_station"] == pairs["bottom_station"]
    same_reason = pairs["top_reason"] == pairs["bottom_reason"]

    def contained(a: pd.Series, b: pd.Series) -> int:
        return int(sum((x in y or y in x) and x != y for x, y in zip(a, b)))

    return {
        **stats,
        "daily_rows": int(daily_rows),
        "pairs": int(len(pairs)),
        "rows_in_pairs": int(2 * len(pairs)),
        "identical_halves": int((same_station & same_reason).sum()),
        "station_differs": int((~same_station).sum()),
        "reason_differs": int((~same_reason).sum()),
        "both_differ": int((~same_station & ~same_reason).sum()),
        "share_of_rows_in_pairs": float(2 * len(pairs) / daily_rows) if daily_rows else None,
        "diagnostic_not_gating": {
            "label": "post hoc: how the two halves relate where they differ",
            "station_texts_where_one_half_contains_the_other": contained(pairs["top_station"][~same_station], pairs["bottom_station"][~same_station]),
            "reason_texts_where_one_half_contains_the_other": contained(pairs["top_reason"][~same_reason], pairs["bottom_reason"][~same_reason]),
        },
        "pairs_per_state": {k: int(v) for k, v in pairs["state"].value_counts().head(10).items()},
    }


# --------------------------------------------------------------------------
# validation against listings that were not cut
# --------------------------------------------------------------------------

def validate(daily: pd.DataFrame, top: np.ndarray, pairs: pd.DataFrame) -> dict:
    """Merged name against the most common station text of unpaired listings of the same state, unit and start."""
    positions = np.concatenate([top, top + 1])
    unpaired = daily.drop(index=daily.index[positions])
    counts = unpaired.groupby(UNIT_START + ["station"], sort=False).size().rename("n").reset_index()
    counts["length"] = counts["station"].str.len()
    counts = counts.sort_values(UNIT_START + ["n", "length", "station"], ascending=[True] * 3 + [False, False, True])
    best = counts.groupby(UNIT_START, sort=False)["n"].transform("max")
    ties = counts[counts["n"] == best].groupby(UNIT_START).size()
    reference = counts.drop_duplicates(UNIT_START)[UNIT_START + ["station"]].rename(columns={"station": "reference"})
    joined = pairs.merge(reference, on=UNIT_START, how="left")
    has = joined["reference"].notna()
    agree = has & (joined["station"] == joined["reference"])
    top_alone = has & (joined["top_station"] == joined["reference"])
    names = set(zip(unpaired["state"], unpaired["station"]))
    rest = joined[~has]
    plausible = [(s, n) in names for s, n in zip(rest["state"], rest["station"])]
    wrong = joined.loc[has & ~agree, UNIT_START + ["top_station", "bottom_station", "station", "reference"]]
    return {
        "unpaired_rows": int(len(unpaired)),
        "keys_with_a_tie_for_the_reference": int((ties > 1).sum()),
        "tie_break": "longer text, then alphabetical (not in the declaration)",
        "pairs_with_a_reference": int(has.sum()),
        "merged_name_equals_reference": int(agree.sum()),
        "ground_truth_agreement": float(agree.sum() / has.sum()) if has.sum() else None,
        "top_half_alone_equals_reference": int(top_alone.sum()),
        "pairs_without_a_reference": int((~has).sum()),
        "plausible_among_those": int(sum(plausible)),
        "plausibility": float(sum(plausible) / len(plausible)) if plausible else None,
        "disagreements_first_10": wrong.head(10).to_dict("records"),
    }


# --------------------------------------------------------------------------
# rebuild of the events
# --------------------------------------------------------------------------

def _reason_choice(last: str, printed: Sequence[str]) -> str:
    """Latest printed reason, unless an earlier printing extends it (cut at a page break) or it is empty."""
    reason = last
    for text in printed:
        if text != reason and text.startswith(reason) or (not reason and text):
            reason = text
    return reason


def rebuild_events(daily: pd.DataFrame, rules: Sequence[Tuple[str, str]], mapping_version: str) -> pd.DataFrame:
    """The register builder's CEA rules on the given daily rows, one row per (station, unit_no, start).

    Column names are the register's. The builder is scripts/build_register.py in the register folder;
    ``check_against_register`` is the proof that this version agrees with it.
    """
    d = daily.reset_index(drop=True)
    first_day, last_day = d["report_date"].min(), d["report_date"].max()
    d = d.sort_values(EVENT_KEY + ["report_date"], kind="stable")
    mw_cols = [c for c, _ in MW_CLASSES]
    mw = d[mw_cols].astype(float)
    d = d.assign(_nz=mw.gt(0).any(axis=1))
    grouped = d.groupby(EVENT_KEY, sort=True)
    ev = grouped.agg(first_seen_date=("report_date", "first"), last_seen_date=("report_date", "last"),
                     source_file=("source_file", "last"), source_sha256=("source_sha256", "last"),
                     reason_last=("reason", "last"), revision=("reason", "nunique"))
    printed = grouped["reason"].agg(list)
    ev["cause_text_source"] = [_reason_choice(last, seq) if n > 1 else last
                               for last, seq, n in zip(ev["reason_last"], printed, ev["revision"])]
    latest = d[d["_nz"]].groupby(EVENT_KEY, sort=True).tail(1).set_index(EVENT_KEY)
    values = latest[mw_cols].astype(float)
    flags = values.gt(0).to_numpy()
    names = [name for _, name in MW_CLASSES]
    cls = pd.Series([" + ".join(n for n, f in zip(names, row) if f) for row in flags], index=latest.index)
    mw_sum = pd.Series([f"{v:.2f}" for v in values.where(values.gt(0), 0.0).sum(axis=1)], index=latest.index)
    ev["outage_class_source"] = cls.reindex(ev.index).fillna(NO_CLASS)
    ev["unavailable_mw"] = mw_sum.reindex(ev.index).fillna("")
    ev = ev.reset_index()
    ev["station_name"], ev["unit_name"], ev["start_time_source"] = ev["station"], ev["unit_no"], ev["start"]
    returns = d[d["return"] != ""].groupby(EVENT_KEY, sort=True)["return"].last()
    ev["end_time_source"] = returns.reindex(pd.MultiIndex.from_frame(ev[EVENT_KEY])).fillna("").to_numpy()
    t0 = pd.to_datetime(ev["start_time_source"], format=cd.CLOCK_FORMAT)
    t1 = pd.to_datetime(ev["end_time_source"].replace("", np.nan), format=cd.CLOCK_FORMAT)
    has_return = ev["end_time_source"] != ""
    kind = np.where(has_return, "published_return", np.where(ev["last_seen_date"] == last_day, "ongoing_at_window_end", "not_published"))
    before_start = has_return & (t1 < t0)
    ev["end_kind"] = np.where(before_start, "published_return_before_start", kind)
    t1 = t1.where(~before_start)
    ev["start_utc"] = (t0 - cd.IST_OFFSET).dt.strftime(UTC_FORMAT)
    ev["end_utc"] = (t1 - cd.IST_OFFSET).dt.strftime(UTC_FORMAT).fillna("")
    seconds = ((t1 - t0).dt.total_seconds() / 3600).to_numpy()
    ev["duration_h"] = ["" if np.isnan(v) else f"{v:.2f}" for v in seconds]
    planned = ev["outage_class_source"] == "Planned Maintenance"
    forced = ev["outage_class_source"].str.startswith("Forced") & ~ev["outage_class_source"].str.contains("+", regex=False)
    ev["outage_class_norm"] = np.where(planned, "planned", np.where(forced, "forced", "other"))
    ev["cause_group"] = cd.classify_causes(ev["cause_text_source"], rules)
    ev["mapping_version"] = mapping_version
    ev["snapshot_date"] = ev["last_seen_date"]
    ev["left_truncated"] = np.where((ev["first_seen_date"] == first_day) & (t0.dt.strftime("%Y-%m-%d") < first_day), "True", "False")
    ev["revision"] = ev["revision"].astype(str)
    return ev[list(COMPARED)].copy()


def check_against_register(rebuilt: pd.DataFrame, register: pd.DataFrame) -> dict:
    """Field-by-field comparison of rebuilt events with the register's CEA events, matched on station, unit, start."""
    def key(frame: pd.DataFrame) -> pd.Series:
        return frame["station_name"] + "|" + frame["unit_name"] + "|" + frame["start_time_source"]

    a = rebuilt.assign(_key=key(rebuilt)).set_index("_key")
    b = register.assign(_key=key(register)).set_index("_key")
    shared = a.index.intersection(b.index)
    differ = {f: int((a.loc[shared, f] != b.loc[shared, f]).sum()) for f in COMPARED}
    return {
        "rebuilt_events": int(len(a)), "register_events": int(len(b)), "matched_events": int(len(shared)),
        "only_in_rebuilt": int(len(a.index.difference(b.index))), "only_in_register": int(len(b.index.difference(a.index))),
        "fields_compared": list(COMPARED), "events_where_a_field_differs": {f: n for f, n in differ.items() if n},
        "reproduces_register": bool(len(a) == len(b) == len(shared) and not any(differ.values())),
    }


# --------------------------------------------------------------------------
# what is left after the repair (post hoc)
# --------------------------------------------------------------------------

def _plain(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def _residual_kind(texts: Sequence[str], days: Sequence[frozenset]) -> str:
    if any(days[i] & days[j] for i in range(len(texts)) for j in range(i + 1, len(texts))):
        return "listed_on_the_same_day"
    if len({_plain(t) for t in texts}) < len(texts):
        return "spelling_or_punctuation"
    if any(a != b and (b.startswith(a + " ") or b.endswith(" " + a)) for a in texts for b in texts):
        return "part_of_a_longer_text"
    return "different_names_never_on_the_same_day"


def residual_after_repair(rows: pd.DataFrame, examples: int = 4) -> dict:
    """Post hoc. Keys (state, unit, start) that still carry several station texts, and why.

    A page-break cut touches one listing day, so two texts that are listed on the same day are two rows
    of the report, not one row cut in two.
    """
    several = rows.groupby(UNIT_START)["station"].transform("nunique") > 1
    per = (rows[several].groupby(UNIT_START + ["station"], sort=True)["report_date"]
           .agg(lambda s: frozenset(s)).reset_index(name="days"))
    kinds: Dict[str, dict] = {}
    for key, sub in per.groupby(UNIT_START, sort=True):
        texts, days = sub["station"].tolist(), sub["days"].tolist()
        slot = kinds.setdefault(_residual_kind(texts, days), {"keys": 0, "events_in_excess": 0, "examples": []})
        slot["keys"] += 1
        slot["events_in_excess"] += len(texts) - 1
        if len(slot["examples"]) < examples:
            slot["examples"].append({"state": key[0], "unit_no": key[1], "start": key[2], "station_texts": texts})
    total = sum(v["events_in_excess"] for v in kinds.values())
    same_day = kinds.get("listed_on_the_same_day", {}).get("events_in_excess", 0)
    return {
        "label": ("post hoc: not part of the declared checks. The declared count treats every event that shares state, unit "
                  "and start with another station text as a leftover cut."),
        "keys_with_several_station_texts": int(sum(v["keys"] for v in kinds.values())),
        "events_in_excess": int(total),
        "events_in_excess_listed_on_the_same_day_under_another_name": int(same_day),
        "events_in_excess_otherwise": int(total - same_day),
        "by_kind": dict(sorted(kinds.items())),
    }


# --------------------------------------------------------------------------
# recount
# --------------------------------------------------------------------------

def headline(result: dict) -> dict:
    """The numbers the protocol lists for the recount, from one run of the descriptive study."""
    primary = result["survival"]["treatments"]["primary"]

    def km(name: str) -> dict:
        res = primary[name]
        median = res.get("median_hours") or {}
        s7 = next((r["survival"] for r in res.get("grid", []) if r["hours"] == 168.0), None)
        return {"n": res["n"], "events": res["events"], "median_hours": median.get("estimate"),
                "median_lo": median.get("lo"), "median_hi": median.get("hi"), "survival_at_7_days": s7}

    text = result["post_hoc"]["station_text"]
    grouping, conc = result["grouping"], result["concentration"]
    return {
        "events": grouping["events"], "units": conc["units"], "stations": conc["stations"],
        "state_unit_start_keys": text["state_unit_start_keys"],
        "events_in_excess_of_state_unit_start_keys": text["events_in_excess_of_those_keys"],
        "station_texts_part_of_a_longer_text_in_the_same_state": text["station_texts_that_are_part_of_a_longer_text_in_the_same_state"],
        "events_with_such_a_station_text": text["events_with_such_a_station_text"],
        "hand_off_pairs": grouping["hand_off_pairs"], "events_in_an_overlap": grouping["events_in_an_overlap"],
        "events_with_more_than_one_printed_reason": grouping["events_with_more_than_one_printed_reason"],
        "events_with_a_presence_gap": grouping["events_with_presence_gap"],
        "events_that_merge_under_normalised_names": grouping["events_that_merge_under_normalised_key"],
        "all_events": km("all events"), "forced_equipment": km("forced, equipment cause"),
        "share_of_events_top_3_stations": conc["share_of_events_top_3_stations"], "top_3_stations": conc["top_3_stations"],
    }


def acceptance(validation: dict, rebuild: dict, excess_after: Optional[int], protocol: dict) -> dict:
    spec = protocol["validation"]["accept_if"]
    agreement, plausibility = validation["ground_truth_agreement"], validation["plausibility"]
    checks = {
        "ground_truth_agreement": {"value": agreement, "needs_at_least": spec["ground_truth_agreement_at_least"],
                                   "passes": agreement is not None and agreement >= spec["ground_truth_agreement_at_least"]},
        "plausibility": {"value": plausibility, "needs_at_least": spec["plausibility_at_least"],
                         "passes": plausibility is None or plausibility >= spec["plausibility_at_least"]},
        "rebuild_reproduces_register": {"value": rebuild["reproduces_register"], "passes": bool(rebuild["reproduces_register"])},
        "events_sharing_state_unit_start": {"value": excess_after, "needs_at_most": spec["events_sharing_state_unit_start_after_repair_at_most"],
                                            "passes": excess_after is not None and excess_after <= spec["events_sharing_state_unit_start_after_repair_at_most"]},
    }
    accepted = all(c["passes"] for c in checks.values())
    return {"checks": checks, "accepted": accepted,
            "decision": ("repair accepted: the repaired counts replace the unrepaired ones"
                         if accepted else "repair failed: keep the unrepaired results; any change to the rule is post hoc")}


def repair_map(pairs: pd.DataFrame) -> pd.DataFrame:
    """Station texts only: how each cut name was joined, with the number of pairs."""
    changed = pairs[pairs["top_station"] != pairs["bottom_station"]]
    out = (changed.groupby(["state", "top_station", "bottom_station", "station"], sort=True).size().rename("pairs").reset_index()
           .rename(columns={"top_station": "text_top_half", "bottom_station": "text_bottom_half", "station": "repaired_text"}))
    return out


# --------------------------------------------------------------------------
# run and report
# --------------------------------------------------------------------------

def study_register(rebuilt: pd.DataFrame) -> pd.DataFrame:
    """Rebuilt events in the column set the descriptive study reads from the register file."""
    return rebuilt[[c for c in cd.REGISTER_COLUMNS if c != "source_id"]].copy()


def prepare(register_dir: Path, verify: bool = True) -> dict:
    """Load, find and join the pairs, and test the builder re-implementation against the register.

    ``rebuilt`` (events from the repaired rows) is built only when the re-implementation reproduces every
    register event on the unrepaired rows (protocol: rebuild.stop_if); otherwise it is None.
    """
    register_dir = Path(register_dir)
    daily, register, meta = cd.load_inputs(register_dir, verify=verify)
    daily = daily.reset_index(drop=True)
    top, stats = find_pairs(daily)
    repaired, pairs = merge_pairs(daily, top, keep_halves=True)
    versions = set(register["mapping_version"])
    if len(versions) != 1:
        raise ValueError(f"register carries several mapping versions: {sorted(versions)}")
    version = versions.pop()
    rules = cd.load_cause_rules_with_text(register_dir, version)
    full = pd.read_csv(register_dir / "register" / "outage_events.csv", dtype=str, keep_default_na=False,
                       usecols=["source_id", *COMPARED])
    full = full[full["source_id"] == cd.SOURCE_ID].drop(columns="source_id")
    rebuild = check_against_register(rebuild_events(daily, rules, version), full)
    rebuilt = rebuild_events(repaired, rules, version) if rebuild["reproduces_register"] else None
    return {"daily": daily, "register": register, "meta": meta, "top": top, "stats": stats, "repaired": repaired,
            "pairs": pairs, "rebuild": rebuild, "rebuilt": rebuilt}


def run_repair(register_dir: Path, protocol: dict, descriptive_protocol: dict, verify: bool = True) -> Tuple[dict, pd.DataFrame]:
    register_dir = Path(register_dir)
    prep = prepare(register_dir, verify)
    daily, register, meta, top = prep["daily"], prep["register"], prep["meta"], prep["top"]
    repaired, pairs = prep["repaired"], prep["pairs"]
    result: dict = {"inputs": meta, "pairs": pair_statistics(pairs, len(daily), prep["stats"])}
    result["validation"] = validate(daily, top, pairs)
    result["rebuild"] = prep["rebuild"]
    before = cd.run_study(register_dir, descriptive_protocol, None, 1, run_pdf=False, verify=verify, frames=(daily, register, meta))
    result["before"] = headline(before)
    excess_after: Optional[int] = None
    if prep["rebuilt"] is not None:
        after_meta = {**meta, "daily_rows": int(len(repaired))}
        after = cd.run_study(register_dir, descriptive_protocol, None, 1, run_pdf=False, verify=verify,
                             frames=(repaired, study_register(prep["rebuilt"]), after_meta))
        result["after"] = headline(after)
        excess_after = result["after"]["events_in_excess_of_state_unit_start_keys"]
    else:
        result["after"] = None
        result["after_not_reported"] = "the rebuild did not reproduce the register (protocol: stop_if)"
    result["acceptance"] = acceptance(result["validation"], result["rebuild"], excess_after, protocol)
    result["post_hoc_residual"] = residual_after_repair(repaired)
    result["not_repaired"] = protocol["not_repaired"]
    result["map_rows"] = int(len(repair_map(pairs)))
    return result, repair_map(pairs)


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH,
                 descriptive_protocol_path: Path = cd.PROTOCOL_PATH, verify: bool = True) -> Tuple[dict, pd.DataFrame]:
    protocol = load_protocol(protocol_path)
    descriptive = cd.load_protocol(descriptive_protocol_path)
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    results, table = run_repair(register_dir, protocol, descriptive, verify)
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Repair of CEA station and reason texts cut at page breaks, 2025-11-11 to 2026-11-10, with validation and "
                  "a recount. Research only."),
        "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "descriptive_protocol": {"file": Path(descriptive_protocol_path).name,
                                 "sha256": sha256_file(Path(descriptive_protocol_path))},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "results": results,
    }
    return _clean(report), table


def _pct(x: Optional[float], digits: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{digits}f}%"


def _num(x, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x:,.{digits}f}"


def _km(row: dict) -> str:
    return (f"{_num(row['median_hours'])} ({_num(row['median_lo'])} to {_num(row['median_hi'])}); "
            f"S(7 d) {_num(row['survival_at_7_days'], 3)}")


def recount_lines(b: dict, a: dict) -> List[str]:
    """Markdown table of the headline numbers, unrepaired beside repaired, and the top stations after the repair."""
    def row(label: str, key: str) -> str:
        return f"| {label} | {b[key]:,} | {a[key]:,} |"

    return ["| | Unrepaired | Repaired |", "|---|---|---|",
            row("Events", "events"), row("Units (station and unit number)", "units"), row("Stations", "stations"),
            row("Events in excess of state, unit and start keys", "events_in_excess_of_state_unit_start_keys"),
            row("Station texts that are part of a longer text in the same state", "station_texts_part_of_a_longer_text_in_the_same_state"),
            row("Events with such a station text", "events_with_such_a_station_text"),
            row("Hand-off pairs", "hand_off_pairs"), row("Events in an overlap", "events_in_an_overlap"),
            row("Events with a presence gap", "events_with_a_presence_gap"),
            row("Events with more than one printed reason", "events_with_more_than_one_printed_reason"),
            row("Events that merge under normalised names", "events_that_merge_under_normalised_names"),
            f"| All events, median h | {_km(b['all_events'])} | {_km(a['all_events'])} |",
            f"| Forced equipment, median h | {_km(b['forced_equipment'])} | {_km(a['forced_equipment'])} |",
            f"| Share of events at the top 3 stations | {_pct(b['share_of_events_top_3_stations'])} | {_pct(a['share_of_events_top_3_stations'])} |",
            "", "Top 3 stations after the repair: " + ", ".join(f"{s['station']} ({s['events']})" for s in a["top_3_stations"]) + "."]


def render_markdown(report: dict) -> str:
    r = report["results"]
    p, v, rb, acc = r["pairs"], r["validation"], r["rebuild"], r["acceptance"]
    L = [
        "# CEA daily outage report: repair of station names cut at page breaks", "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` (SHA-256 `{report['protocol']['sha256'][:12]}`, "
        f"declared {report['protocol']['declared_utc']}), written before the repair was applied to all rows. Nothing is "
        "committed, so this is a declared protocol, not a registered pre-registration.", "",
        f"**{acc['decision']}.**", "",
        "## What was cut", "",
        f"- Candidate pairs: {p['candidate_pairs']}; dropped because a row had two partners: {p['candidates_sharing_a_row']}; "
        f"pairs merged: {p['pairs']} ({p['rows_in_pairs']} of {p['daily_rows']} daily rows, {_pct(p['share_of_rows_in_pairs'])}).",
        f"- Halves with identical station and reason (the same row printed twice): {p['identical_halves']}; "
        f"station text differs: {p['station_differs']}; reason text differs: {p['reason_differs']}; both: {p['both_differ']}.",
        f"- Post hoc, where the halves differ: one half contains the other for {p['diagnostic_not_gating']['station_texts_where_one_half_contains_the_other']} "
        f"station texts and {p['diagnostic_not_gating']['reason_texts_where_one_half_contains_the_other']} reason texts "
        "(joining would repeat words there).", "",
        "## Validation", "",
        f"- Against listings of the same state, unit and start that were not cut: {v['pairs_with_a_reference']} pairs have one; "
        f"the joined name equals it for {v['merged_name_equals_reference']} ({_pct(v['ground_truth_agreement'])}); "
        f"the top half alone would equal it for {v['top_half_alone_equals_reference']}.",
        f"- Pairs with no such listing: {v['pairs_without_a_reference']}; the joined name is a station text of the same state "
        f"for {v['plausible_among_those']} ({_pct(v['plausibility'])}).",
        f"- References that were a tie between texts: {v['keys_with_a_tie_for_the_reference']} (tie-break: {v['tie_break']}).", ""]
    if v["disagreements_first_10"]:
        L += ["Disagreements (first 10):", "", "| State | Unit | Start | Top half | Bottom half | Joined | Reference |", "|---|---|---|---|---|---|---|"]
        L += [f"| {d['state']} | {d['unit_no']} | {d['start']} | {d['top_station']} | {d['bottom_station']} | {d['station']} | {d['reference']} |"
              for d in v["disagreements_first_10"]]
        L.append("")
    L += ["## Rebuild of the events", "",
          f"The re-implementation of the register builder applied to the unrepaired rows gives {rb['rebuilt_events']} events "
          f"against {rb['register_events']} in the register ({rb['matched_events']} matched on station, unit and start; only in rebuilt "
          f"{rb['only_in_rebuilt']}, only in register {rb['only_in_register']}). Events where a compared field differs: "
          f"{rb['events_where_a_field_differs'] or 'none'}. Reproduces the register: **{rb['reproduces_register']}**.", "",
          "## Acceptance", "", "| Check | Value | Rule | Passes |", "|---|---|---|---|"]
    for name, c in acc["checks"].items():
        rule = (f">= {c['needs_at_least']}" if "needs_at_least" in c else f"<= {c['needs_at_most']}" if "needs_at_most" in c else "true")
        value = _pct(c["value"]) if isinstance(c["value"], float) else c["value"]
        L.append(f"| {name} | {value} | {rule} | {c['passes']} |")
    L.append("")
    h = r["post_hoc_residual"]
    L += ["## Post hoc: what still shares a state, unit and start", "", h["label"], "",
          f"- {h['keys_with_several_station_texts']} keys carry several station texts: {h['events_in_excess']} events in excess; "
          f"{h['events_in_excess_listed_on_the_same_day_under_another_name']} of them are listed on the same day under another "
          f"name (two rows of the report, not one row cut in two) and {h['events_in_excess_otherwise']} are not.", "",
          "| Kind | Keys | Events in excess | Example |", "|---|---|---|---|"]
    for kind, v in h["by_kind"].items():
        ex = v["examples"][0] if v["examples"] else {}
        L.append(f"| {kind.replace('_', ' ')} | {v['keys']} | {v['events_in_excess']} | "
                 f"{ex.get('state', '')} unit {ex.get('unit_no', '')}: {' / '.join(ex.get('station_texts', []))} |")
    L.append("")
    b, a = r["before"], r.get("after")
    if a is None:
        L += ["## Recount", "", f"Not reported: {r['after_not_reported']}.", ""]
    else:
        L += ["## Recount (same descriptive study, same declared settings; the PDF sample is not redrawn)", ""]
        L += recount_lines(b, a) + [""]
    L += ["## Not repaired", ""] + [f"- {item}" for item in r["not_repaired"]]
    L += ["", f"The map of joined names (station text only) has {r['map_rows']} rows: `cea_station_repair_map.csv`.", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", required=True, type=Path)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--descriptive-protocol", type=Path, default=cd.PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--allow-hash-mismatch", action="store_true", help="skip the manifest hash check")
    args = parser.parse_args(argv)
    report, table = build_report(args.register_dir, args.protocol, args.descriptive_protocol, verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cea_station_repair.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "cea_station_repair.md").write_text(render_markdown(report), encoding="utf-8")
    table.to_csv(args.out / "cea_station_repair_map.csv", index=False, encoding="utf-8", lineterminator="\n")
    print(f"wrote {args.out}: {report['results']['acceptance']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
