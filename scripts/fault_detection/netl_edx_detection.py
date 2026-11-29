"""Detection study on the NETL EDX boiler-feed-pump data, run exactly as declared in config/netl_edx_protocol.json.

    python -m scripts.fault_detection.netl_edx_detection --folder DIR [--protocol FILE] [--out DIR]

DIR is the folder the dataset was unzipped into. Every setting is read from the protocol file, whose
SHA-256 goes into the report. Two small detectors are fitted on the training file only:

* A: each tag is predicted from the other 20 (all 21 regressions at once, from the inverse of the
  ridge-regularised training correlation matrix); the score of a minute is the mean squared
  standardised residual.
* B: the score is the mean squared standardised value (level only).

A minute is flagged above mean + a x std of the training score; flags are latched into alarms; an incident is
detected when an alarm starts in the lead window before it. The alarm set is also shifted around the
timeline at random to show what chance would give. The incident file's provider alarms are never read.
The result is always a count out of four incidents, never a rate or an interval.

Vectorised: one pass over each file, a 21 x 21 inverse, prefix sums for the chance shifts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

if __package__ in (None, ""):  # allow running the file directly
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.data_audit.netl_edx_audit import TIME_COLUMN, in_flat_run, sha256_of, tag_columns  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROTOCOL = PROJECT_ROOT / "config" / "netl_edx_protocol.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "fault_detection"

# Numbers the protocol gives only in words (a test checks the words still say this).
LATE_HOURS = 24            # "an alarm start in (event time, event time + 24 hours]"
QUORUM = 3                 # "at least 3 of the 4 incidents are detected"
CHANCE_P = 0.05            # "the chance-context p is 0.05 or less"
DRIFT_SHARE = 0.10         # "more than 10% of scored test minutes are flagged"
FLAT_TOGETHER = 0.25       # "at least a quarter of the tags are in a flat run"
TOP_TAGS = 3
MAX_ALARMS_LISTED = 10
MINUTES_30_DAYS = 30 * 1440


# --------------------------------------------------------------------------- inputs
def load_protocol(path: Path) -> Tuple[Dict[str, object], str]:
    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()


def verify_inputs(protocol: Dict[str, object], folder: Path, root: Path) -> Dict[str, Dict[str, object]]:
    """Stop unless every input matches the size and SHA-256 written in the protocol."""
    out: Dict[str, Dict[str, object]] = {}
    for key in ("train", "test", "tags"):
        spec = protocol["inputs"][key]
        path = folder / spec["file"]
        size, digest = path.stat().st_size, sha256_of(path)
        if size != spec["bytes"] or digest != spec["sha256"]:
            raise ValueError(f"{spec['file']} differs from the protocol (size or SHA-256)")
        out[spec["file"]] = {"bytes": size, "sha256": digest}
    for key in ("incidents", "audit"):
        spec = protocol["inputs"][key]
        digest = sha256_of(root / spec["file"])
        if digest != spec["sha256"]:
            raise ValueError(f"{spec['file']} differs from the protocol (SHA-256)")
        out[spec["file"]] = {"sha256": digest}
    return out


def scored_rows(frame: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, int, np.ndarray]:
    """(times in seconds, tag matrix, blank rows dropped, keep mask). Stops on partly missing rows."""
    tags = frame[tag_columns(frame)]
    missing = tags.isna().to_numpy()
    blank = missing.all(axis=1)
    if (missing.any(axis=1) & ~blank).any():
        raise ValueError("some rows have some but not all tags missing")
    keep = ~blank
    times = frame[TIME_COLUMN].to_numpy("datetime64[s]").astype(np.int64)[keep]
    if (np.diff(times) < 0).any():  # every window lookup below is a binary search
        raise ValueError("timestamps are not in time order")
    return times, tags.to_numpy(float)[keep], int(blank.sum()), keep


# --------------------------------------------------------------------------- detectors
def fit_detectors(x: np.ndarray, ridge: float) -> Dict[str, np.ndarray]:
    """Standardise with training statistics and fit detector A in closed form."""
    mu, sd = x.mean(axis=0), x.std(axis=0)
    if (sd == 0).any():
        raise ValueError("a tag is constant in the training rows")
    z = (x - mu) / sd
    corr = z.T @ z / len(z)
    precision = np.linalg.inv(corr + ridge * np.eye(corr.shape[0]))
    diag = np.diag(precision)
    resid_sd = ((z @ precision) / diag).std(axis=0)
    return {"mu": mu, "sd": sd, "precision": precision, "diag": diag, "resid_sd": resid_sd}


def standardised_residuals(model: Dict[str, np.ndarray], x: np.ndarray) -> np.ndarray:
    """Detector A, per tag: (P z)_j / P_jj divided by that residual's training standard deviation."""
    z = (x - model["mu"]) / model["sd"]
    return (z @ model["precision"]) / model["diag"] / model["resid_sd"]


def scores(model: Dict[str, np.ndarray], x: np.ndarray) -> Dict[str, np.ndarray]:
    z = (x - model["mu"]) / model["sd"]
    return {"A": (standardised_residuals(model, x) ** 2).mean(axis=1), "B": (z ** 2).mean(axis=1)}


def threshold(train_score: np.ndarray, a: float) -> float:
    return float(train_score.mean() + a * train_score.std())


# --------------------------------------------------------------------------- alarms
def latch_alarms(flag_times: np.ndarray, latch_seconds: int) -> np.ndarray:
    """Indices (into flag_times) of the flags that start an alarm: the first flag, then the first flag at or after start + latch."""
    starts: List[int] = []
    i, n = 0, flag_times.size
    while i < n:
        starts.append(i)
        i = int(np.searchsorted(flag_times, flag_times[i] + latch_seconds, side="left"))
    return np.asarray(starts, dtype=np.int64)


def alarms_for(times: np.ndarray, score: np.ndarray, thr: float, latch_hours: float) -> Tuple[np.ndarray, np.ndarray]:
    """(row positions of the alarm starts, flagged rows)."""
    flagged = np.flatnonzero(score > thr)
    starts = latch_alarms(times[flagged], int(latch_hours * 3600))
    return flagged[starts], flagged


def match_incident(alarm_times: np.ndarray, event: int, lead_hours: float) -> Dict[str, object]:
    """Detected = an alarm start in [event - lead, event]; late = one in (event, event + LATE_HOURS]."""
    lo = int(np.searchsorted(alarm_times, event - lead_hours * 3600, side="left"))
    hi = int(np.searchsorted(alarm_times, event, side="right"))
    late_hi = int(np.searchsorted(alarm_times, event + LATE_HOURS * 3600, side="right"))
    return {
        "detected": hi > lo,
        "alarm_starts_in_lead_window": hi - lo,
        "hours_from_last_alarm_start_to_event": float((event - alarm_times[hi - 1]) / 3600) if hi > 0 else None,
        "late_alarm": late_hi > hi,
    }


def unconfirmed_count(alarm_times: np.ndarray, events: List[int], lead_hours: float) -> int:
    """Alarms whose start is in no [event - lead, event + LATE_HOURS] window."""
    covered = np.zeros(alarm_times.size, bool)
    for event in events:
        lo = np.searchsorted(alarm_times, event - lead_hours * 3600, side="left")
        hi = np.searchsorted(alarm_times, event + LATE_HOURS * 3600, side="right")
        covered[lo:hi] = True
    return int((~covered).sum())


# --------------------------------------------------------------------------- chance context
def chance_hits(alarm_pos: np.ndarray, n: int, windows: List[Tuple[int, int]], shifts: np.ndarray) -> np.ndarray:
    """Incidents hit when every alarm position is moved by `shift` around a circle of n minutes.

    A window (lo, hi) of minute positions is hit by the shifted alarms when an alarm lies in
    [lo - shift, hi - shift] (circular). One prefix sum of the alarm indicator answers every shift at once.
    """
    prefix = np.concatenate([[0], np.cumsum(np.bincount(alarm_pos, minlength=n)[:n])])
    hits = np.zeros(shifts.size, np.int64)
    for lo, hi in windows:
        length = hi - lo + 1
        if length <= 0:
            continue
        start = (lo - shifts) % n
        end = start + length
        wrapped = end > n
        count = np.where(wrapped, (prefix[n] - prefix[start]) + prefix[np.minimum(end - n, n)], prefix[np.minimum(end, n)] - prefix[start])
        hits += (count > 0)
    return hits


def chance_p(observed: int, shifted: np.ndarray) -> float:
    return float((1 + int((shifted >= observed).sum())) / (1 + shifted.size))


def decide(hits: int, p: float, flagged_share: float) -> Dict[str, object]:
    """The protocol's decision rule for the primary cell."""
    drift = flagged_share > DRIFT_SHARE
    shown = hits >= QUORUM and p <= CHANCE_P and not drift
    if shown:
        verdict = "detection shown on this data (four incidents)"
    elif drift:
        verdict = ("no demonstrated detection on this data: more than 10% of scored test minutes are flagged, so the detector is alarming "
                   "on drift and a hit count is not meaningful")
    else:
        verdict = "no demonstrated detection on this data"
    return {"detection_shown": shown, "drift_check_failed": drift, "verdict": verdict,
            "hits": hits, "needs_at_least": QUORUM, "chance_p": p, "needs_p_at_most": CHANCE_P,
            "flagged_share": flagged_share, "drift_share_limit": DRIFT_SHARE}


# --------------------------------------------------------------------------- the study
def has_data_on_event_day(times: np.ndarray, event: int) -> bool:
    day = event - event % 86400
    return bool(((times >= day) & (times < day + 86400)).any())


def run_study(train: pd.DataFrame, test: pd.DataFrame, incidents: List[Dict[str, str]], protocol: Dict[str, object]) -> Dict[str, object]:
    """Everything the protocol asks for, from two frames and the incident list. Pure: no files, no clock."""
    names = tag_columns(train)
    t_train, x_train, blank_train, _ = scored_rows(train)
    t_test, x_test, blank_test, keep_test = scored_rows(test)
    model = fit_detectors(x_train, protocol["detectors"]["A_cross_tag_residual"]["ridge"])
    s_train, s_test = scores(model, x_train), scores(model, x_test)
    flat_minute = (in_flat_run(test)[keep_test].sum(axis=1) / len(names)) >= FLAT_TOGETHER

    events = [int(np.datetime64(i["event_time"], "s").astype(np.int64)) for i in incidents]
    with_data = [has_data_on_event_day(t_test, e) for e in events]
    lat = protocol["alarm_rule"]["latching_hours"]
    primary_lead = protocol["matching"]["lead_hours_primary"]
    n = int(t_test.size)
    chance = protocol["chance_context"]
    shifts = np.random.default_rng(chance["seed"]).integers(0, n, size=chance["draws"])
    grid = protocol["sensitivity_grid"]
    scored_days30 = n / MINUTES_30_DAYS

    cells: List[Dict[str, object]] = []
    top_tags: List[Dict[str, object]] = []
    for det in grid["detectors"]:
        for a in grid["a"]:
            thr = threshold(s_train[det], a)
            a_idx, flagged = alarms_for(t_test, s_test[det], thr, lat)
            a_times = t_test[a_idx]
            tr_idx, tr_flagged = alarms_for(t_train, s_train[det], thr, lat)
            base = {
                "train_in_sample": {"flagged_minutes": int(tr_flagged.size), "flagged_share": float(tr_flagged.size / t_train.size),
                                    "alarms": int(tr_idx.size), "alarms_per_30_days": float(tr_idx.size / (t_train.size / MINUTES_30_DAYS))},
                "test": {"flagged_minutes": int(flagged.size), "flagged_share": float(flagged.size / n), "alarms": int(a_idx.size),
                         "alarms_per_30_days": float(a_idx.size / scored_days30),
                         "share_of_flagged_minutes_with_a_quarter_of_tags_flat": float(flat_minute[flagged].mean()) if flagged.size else None},
            }
            for lead in grid["lead_hours"]:
                per = [match_incident(a_times, e, lead) for e in events]
                windows = [(int(np.searchsorted(t_test, e - lead * 3600, side="left")), int(np.searchsorted(t_test, e, side="right")) - 1) for e in events]
                observed = int(sum(p["detected"] for p in per))
                shifted = chance_hits(a_idx, n, windows, shifts)
                p_value = chance_p(observed, shifted)
                cell = {
                    "detector": det, "a": a, "lead_hours": lead, "threshold": thr, **base,
                    "incidents": [{"observation_id": i["observation_id"], "event_time": i["event_time"], "data_on_event_day": d, **m}
                                  for i, d, m in zip(incidents, with_data, per)],
                    "hits_of_4": observed,
                    "hits_of_incidents_with_data": int(sum(p["detected"] for p, d in zip(per, with_data) if d)),
                    "incidents_with_data": int(sum(with_data)),
                    "late_alarms": int(sum(p["late_alarm"] for p in per)),
                    "unconfirmed_alarms": unconfirmed_count(a_times, events, lead),
                    "chance": {"draws": int(shifts.size), "p": p_value, "mean_hits_when_shifted": float(shifted.mean()),
                               "share_of_draws_with_all_4_hits": float((shifted == len(events)).mean())},
                }
                cells.append(cell)
                if det == "A" and a == protocol["threshold"]["a_primary"] and lead == primary_lead:
                    sq = standardised_residuals(model, x_test) ** 2 if a_idx.size else None
                    for i, e in zip(incidents, events):
                        lo = int(np.searchsorted(a_times, e - lead * 3600, side="left"))
                        hi = int(np.searchsorted(a_times, e, side="right"))
                        listed = a_idx[max(lo, hi - MAX_ALARMS_LISTED):hi]
                        top_tags.append({
                            "observation_id": i["observation_id"], "alarms_in_window": hi - lo, "listed_last": int(listed.size),
                            "alarms": [{"time": str(np.datetime64(int(t_test[r]), "s")).replace("T", " "),
                                        "top_tags": [{"tag": names[j], "squared_residual": float(sq[r, j])}
                                                     for j in np.argsort(-sq[r])[:TOP_TAGS]]} for r in listed],
                        })
    primary = next(c for c in cells if c["detector"] == "A" and c["a"] == protocol["threshold"]["a_primary"] and c["lead_hours"] == primary_lead)
    return {
        "data": {"tags": names, "train_minutes_scored": int(t_train.size), "test_minutes_scored": n,
                 "blank_rows_dropped": {"train": blank_train, "test": blank_test}},
        "thresholds": {det: {f"{a:g}": threshold(s_train[det], a) for a in grid["a"]} for det in grid["detectors"]},
        "cells": cells,
        "primary": {"detector": "A", "a": primary["a"], "lead_hours": primary_lead},
        "decision": decide(primary["hits_of_4"], primary["chance"]["p"], primary["test"]["flagged_share"]),
        "primary_alarm_tags": top_tags,
    }


# --------------------------------------------------------------------------- report
def render_markdown(report: Dict[str, object]) -> str:
    d, prim = report["decision"], report["primary"]
    cell = next(c for c in report["cells"] if (c["detector"], c["a"], c["lead_hours"]) == (prim["detector"], prim["a"], prim["lead_hours"]))
    lines = [
        "# NETL EDX detection study", "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` (sha256 `{report['protocol']['sha256'][:16]}...`), declared {report['protocol']['declared_utc']}. "
        "The inputs matched the protocol's sizes and hashes. The data are normalised and the incidents are four, so every result below is a count out of four, not a rate.", "",
        f"**Decision: {d['verdict']}.**", "",
        f"- Primary cell (detector {prim['detector']}, a = {prim['a']:g}, lead {prim['lead_hours']} h): {cell['hits_of_4']} of 4 incidents detected "
        f"({cell['hits_of_incidents_with_data']} of the {cell['incidents_with_data']} with data on their event day); chance probability {cell['chance']['p']:.4f} "
        f"(needs {d['needs_p_at_most']} or less and at least {d['needs_at_least']} hits); {100 * d['flagged_share']:.1f}% of scored test minutes flagged "
        f"(limit {100 * d['drift_share_limit']:.0f}%).",
        f"- That cell raised {cell['test']['alarms']:,} alarms in the test period ({cell['test']['alarms_per_30_days']:.1f} per 30 days of scored time); "
        f"{cell['unconfirmed_alarms']:,} are unconfirmed (in no incident window), {cell['late_alarms']} incident(s) have a late alarm. "
        f"In training the same rule raised {cell['train_in_sample']['alarms']:,} alarms ({cell['train_in_sample']['alarms_per_30_days']:.1f} per 30 days), in sample.",
        f"- Scored minutes: {report['data']['train_minutes_scored']:,} training and {report['data']['test_minutes_scored']:,} test; blank rows dropped: "
        f"{report['data']['blank_rows_dropped']['train']:,} and {report['data']['blank_rows_dropped']['test']:,}.", "",
        "## Primary cell, by incident", "",
        "| incident | event time | data that day | detected | alarm starts in the lead window | hours from last alarm start to event | late alarm |",
        "|---|---|---|---|---|---|---|",
    ]
    for i in cell["incidents"]:
        h = "none" if i["hours_from_last_alarm_start_to_event"] is None else f"{i['hours_from_last_alarm_start_to_event']:.1f}"
        lines.append(f"| {i['observation_id']} | {i['event_time'].replace('T', ' ')} | {'yes' if i['data_on_event_day'] else 'no (blank day)'} | "
                     f"{'yes' if i['detected'] else 'no'} | {i['alarm_starts_in_lead_window']} | {h} | {'yes' if i['late_alarm'] else 'no'} |")
    lines += ["", "## All 18 cells (none selected)", "",
              "| detector | a | lead (h) | flagged test minutes | alarms | per 30 days | unconfirmed | hits of 4 | hits of those with data | late | chance p | flagged minutes with a quarter of tags flat |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in report["cells"]:
        fl = c["test"]["share_of_flagged_minutes_with_a_quarter_of_tags_flat"]
        lines.append(f"| {c['detector']} | {c['a']:g} | {c['lead_hours']} | {100 * c['test']['flagged_share']:.1f}% | {c['test']['alarms']:,} | "
                     f"{c['test']['alarms_per_30_days']:.1f} | {c['unconfirmed_alarms']:,} | {c['hits_of_4']} | {c['hits_of_incidents_with_data']} of {c['incidents_with_data']} | "
                     f"{c['late_alarms']} | {c['chance']['p']:.4f} | {'n/a' if fl is None else f'{100 * fl:.0f}%'} |")
    lines += ["", "## Tags with the largest squared residual at the alarms that fall in the primary lead windows (detector A)", ""]
    for t in report["primary_alarm_tags"]:
        lines.append(f"- Incident {t['observation_id']}: {t['alarms_in_window']} alarm start(s) in the window" +
                     (f"; the last {t['listed_last']}:" if t["alarms_in_window"] else "."))
        for a in t["alarms"]:
            lines.append(f"    - {a['time']}: " + ", ".join(f"{x['tag']} ({x['squared_residual']:.1f})" for x in a["top_tags"]))
    lines += ["", "Unconfirmed means in no incident window, not false: the plant documented four incidents only. "
              "The provider's own alarms were not read. No claim is made between detectors A and B.", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, default=DEFAULT_PROTOCOL)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT, help="folder holding config/ and reports/ named in the protocol")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    protocol, protocol_sha = load_protocol(args.protocol)
    verified = verify_inputs(protocol, args.folder, args.root)
    plant = args.folder / "plant_data"
    train = pd.read_csv(plant / "train_data_round.csv", parse_dates=[TIME_COLUMN])
    test = pd.read_csv(plant / "test_data_round.csv", parse_dates=[TIME_COLUMN])
    incidents = json.loads((args.root / protocol["inputs"]["incidents"]["file"]).read_text(encoding="utf-8"))["incidents"]
    report = run_study(train, test, incidents, protocol)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report = {"run_id": f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", "created_utc": created.isoformat(),
              "protocol": {"file": "config/netl_edx_protocol.json", "sha256": protocol_sha, "declared_utc": protocol["declared_utc"]},
              "inputs_verified": verified, **report}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "netl_edx_detection.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.out / "netl_edx_detection.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}: {report['decision']['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
