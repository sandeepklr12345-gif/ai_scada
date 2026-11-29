"""CEA daily outage report (India): declared descriptive study, no rates, no model.

    python -m scripts.outage_risk.cea_descriptive --register-dir DIR [--roster CSV]

DIR is the outage register folder (``raw/cea/*.pdf``, ``interim/cea_daily_rows.csv``,
``register/outage_events.csv``, ``mapping/``). Every setting is read from
``config/cea_descriptive_protocol.json``, written before any duration, gap or overlap was
computed; the report records its SHA-256.

What it does, in the order of the protocol:

1. Reproduces the register's event count from the parsed daily rows and checks its derived fields.
2. Grouping diagnostics on all events (normalised names, presence gaps, hand-offs between a
   row that vanished and a row that appeared the next day, same-day duplicates, overlaps),
   a PDF recall check (date-time tokens in the text against parsed start and return times),
   and a stratified sample of 100 events checked day by day against the PDF text.
3. Clock checks: what the files can and cannot say about the assumed IST clock.
4. How events enter the report (listing lag), which decides whether short outages are seen.
5. Durations: Kaplan-Meier with delayed entry (events already running when the window
   opened) and four treatments of rows that left the report without a return time.
6. Cause groups, with reserve shutdown and low schedule kept apart from equipment failures,
   and how much the mapping depends on loose patterns and on reasons cut at a page break.
7. The roster test: rates and any risk model need units that never had an event. Without an
   independent unit list covering the event units, the result stays descriptive.

Read-only on the register folder. Needs poppler's ``pdftotext`` on PATH for steps 2.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from scripts.data_audit.outage_register_audit import (
    index_starts,
    manifest_items,
    match_row,
    norm_tokens,
    verify_files,
)
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "cea_descriptive_protocol.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "outage_risk"
SOURCE_ID = "CEA_NPP_DGR10"
IST_OFFSET = pd.Timedelta(hours=5, minutes=30)
HOUR = pd.Timedelta(hours=1)
DAY = pd.Timedelta(days=1)
CLOCK_FORMAT = "%d/%m/%Y %H:%M"
DT_TOKEN = re.compile(r"\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}")
REGISTER_COLUMNS = (
    "source_id", "station_name", "unit_name", "start_time_source", "end_time_source", "end_kind",
    "outage_class_norm", "outage_class_source", "cause_group", "cause_text_source", "start_utc", "end_utc", "duration_h",
    "first_seen_date", "last_seen_date", "left_truncated", "revision", "mapping_version",
)


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "window", "sample", "survival", "cause", "roster"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


# --------------------------------------------------------------------------
# events from the parsed daily rows
# --------------------------------------------------------------------------

def add_event_key(frame: pd.DataFrame, station: str, unit: str, start: str) -> pd.Series:
    return frame[station] + "|" + frame[unit] + "|" + frame[start]


def build_events(daily: pd.DataFrame, register: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Register events joined to what the daily rows say about each (listing days, printed reasons).

    Returns (events, daily with key, reproduction facts). Events are sorted by key.
    """
    daily = daily.copy()
    daily["key"] = add_event_key(daily, "station", "unit_no", "start")
    daily["rlen"] = daily["reason"].str.len()
    daily = daily.sort_values(["key", "report_date"], kind="stable")
    grouped = daily.groupby("key", sort=False)
    listing = grouped.agg(first_day=("report_date", "min"), last_day=("report_date", "max"),
                          n_days=("report_date", "nunique"), n_reasons=("reason", "nunique"))
    listing["state"] = grouped["state"].first()
    listing["n_states"] = grouped["state"].nunique()
    listing["reason_latest"] = grouped["reason"].last()
    longest_rows = daily.loc[grouped["rlen"].idxmax().to_numpy(), ["key", "reason"]]
    listing["reason_longest"] = longest_rows.set_index("key")["reason"]
    reg = register.copy()
    reg["key"] = add_event_key(reg, "station_name", "unit_name", "start_time_source")
    joined = reg.merge(listing, left_on="key", right_index=True, how="outer", indicator=True)
    facts = {
        "register_events": int(len(reg)),
        "groups_in_daily_rows": int(len(listing)),
        "register_not_in_daily_rows": int((joined["_merge"] == "left_only").sum()),
        "daily_groups_not_in_register": int((joined["_merge"] == "right_only").sum()),
    }
    ev = joined[joined["_merge"] == "both"].drop(columns="_merge").sort_values("key", kind="stable")
    ev = ev.reset_index(drop=True)
    ev["start_clock"] = pd.to_datetime(ev["start_time_source"], format=CLOCK_FORMAT)
    ev["end_clock"] = pd.to_datetime(ev["end_time_source"].replace("", np.nan), format=CLOCK_FORMAT)
    for col in ("first_day", "last_day"):
        ev[col] = pd.to_datetime(ev[col])
    ev["left_truncated"] = ev["left_truncated"].astype(str) == "True"
    ev["unit_id"] = ev["station_name"] + "|" + ev["unit_name"]
    utc = pd.to_datetime(ev["start_utc"], utc=True).dt.tz_localize(None)
    facts["start_utc_not_clock_minus_ist"] = int(((ev["start_clock"] - IST_OFFSET) != utc).sum())
    facts["first_seen_date_differs"] = int((pd.to_datetime(ev["first_seen_date"]) != ev["first_day"]).sum())
    facts["last_seen_date_differs"] = int((pd.to_datetime(ev["last_seen_date"]) != ev["last_day"]).sum())
    both = ev["end_clock"].notna() & ev["end_utc"].ne("")
    dur = ((ev.loc[both, "end_clock"] - ev.loc[both, "start_clock"]) / HOUR).to_numpy()
    facts["duration_h_differs_over_0_01"] = int((np.abs(dur - ev.loc[both, "duration_h"].astype(float).to_numpy()) > 0.01).sum())
    return ev, daily, facts


# --------------------------------------------------------------------------
# grouping diagnostics
# --------------------------------------------------------------------------

def normalise_station(text: pd.Series) -> pd.Series:
    return text.str.upper().str.replace(r"[^A-Z0-9]", "", regex=True)


def hand_off_pairs(ev: pd.DataFrame) -> pd.DataFrame:
    """Pairs (A, B): A not_published, B of the same unit first listed the day after A's last day, later start.

    One partner each: the earliest-starting B per A, then the earliest A per B.
    """
    a = ev.loc[ev["end_kind"] == "not_published", ["unit_id", "key", "start_clock", "last_day"]]
    a = a.assign(first_day=a["last_day"] + DAY).rename(columns={"key": "key_a", "start_clock": "start_a"})
    b = ev[["unit_id", "key", "start_clock", "first_day"]].rename(columns={"key": "key_b", "start_clock": "start_b"})
    pairs = a.merge(b, on=["unit_id", "first_day"])
    pairs = pairs[(pairs["start_b"] > pairs["start_a"]) & (pairs["key_a"] != pairs["key_b"])]
    pairs = pairs.sort_values(["key_a", "start_b"]).drop_duplicates("key_a")
    return pairs.sort_values(["key_b", "start_a"]).drop_duplicates("key_b")[["unit_id", "key_a", "key_b"]]


def merge_hand_offs(ev: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """Events with each hand-off pair joined: A keeps its start and takes B's end; B is removed."""
    if pairs.empty:
        return ev
    by_key = ev.set_index("key")
    cols = ["end_kind", "end_clock", "last_day"]
    merged = ev.set_index("key").copy()
    a_keys, b_keys = pairs["key_a"].to_numpy(), pairs["key_b"].to_numpy()
    for col in cols:
        merged.loc[a_keys, col] = by_key.loc[b_keys, col].to_numpy()
    merged = merged.drop(index=b_keys)
    return merged.reset_index()


def effective_end(ev: pd.DataFrame, window_end: pd.Timestamp) -> pd.Series:
    """Interval end used for overlap: return, else end of last listing day, else window end."""
    end = ev["end_clock"].where(ev["end_kind"] == "published_return")
    end = end.where(ev["end_kind"] != "not_published", ev["last_day"] + DAY)
    end = end.where(ev["end_kind"] != "ongoing_at_window_end", window_end)
    return end.fillna(ev["start_clock"])


def overlap_flags(ev: pd.DataFrame, window_end: pd.Timestamp) -> pd.Series:
    """True for an event that overlaps another event of the same unit."""
    work = pd.DataFrame({"unit_id": ev["unit_id"], "start": ev["start_clock"],
                         "end": effective_end(ev, window_end)}, index=ev.index)
    work = work.sort_values(["unit_id", "start"], kind="stable")
    previous_max = work.groupby("unit_id")["end"].cummax().groupby(work["unit_id"]).shift()
    next_start = work.groupby("unit_id")["start"].shift(-1)
    flag = (work["start"] < previous_max) | (next_start < work["end"])
    return flag.reindex(ev.index).fillna(False).astype(bool)


def grouping_diagnostics(ev: pd.DataFrame, daily: pd.DataFrame, window_end: pd.Timestamp) -> dict:
    norm_key = normalise_station(daily["station"]) + "|" + daily["unit_no"].str.strip().str.upper() + "|" + daily["start"]
    span = (ev["last_day"] - ev["first_day"]).dt.days + 1
    gap_days = (span - ev["n_days"]).clip(lower=0)
    with_gap = gap_days[gap_days > 0]
    per_day = daily.groupby(["report_date", "station", "unit_no"])["start"].nunique()
    dup_units = per_day[per_day > 1]
    dup_keys = daily.merge(dup_units.rename("n").reset_index()[["report_date", "station", "unit_no"]],
                           on=["report_date", "station", "unit_no"])["key"].nunique() if len(dup_units) else 0
    pairs = hand_off_pairs(ev)
    n_not_published = int((ev["end_kind"] == "not_published").sum())
    overlap = overlap_flags(ev, window_end)
    return {
        "events": int(len(ev)),
        "events_under_normalised_key": int(norm_key.nunique()),
        "events_that_merge_under_normalised_key": int(len(ev) - norm_key.nunique()),
        "events_with_presence_gap": int(len(with_gap)),
        "share_with_presence_gap": float(len(with_gap) / len(ev)) if len(ev) else None,
        "presence_gap_days": None if with_gap.empty else {
            "median": float(with_gap.median()), "p90": float(with_gap.quantile(0.9)), "max": int(with_gap.max())},
        "same_day_duplicate_unit_days": int(len(dup_units)),
        "events_in_same_day_duplicates": int(dup_keys),
        "hand_off_pairs": int(len(pairs)),
        "not_published_events": n_not_published,
        "share_of_not_published_with_a_hand_off": float(len(pairs) / n_not_published) if n_not_published else None,
        "events_in_an_overlap": int(overlap.sum()),
        "share_in_an_overlap": float(overlap.mean()) if len(ev) else None,
        "events_with_more_than_one_printed_reason": int((ev["n_reasons"] > 1).sum()),
    }


# --------------------------------------------------------------------------
# clock and observation
# --------------------------------------------------------------------------

def clock_checks(ev: pd.DataFrame, daily: pd.DataFrame) -> dict:
    day_end = pd.to_datetime(daily["report_date"]) + DAY
    start = pd.to_datetime(daily["start"], format=CLOCK_FORMAT)
    ret = pd.to_datetime(daily["return"].replace("", np.nan), format=CLOCK_FORMAT)
    starts = ev["start_clock"]
    returns = ev["end_clock"].dropna()
    pr = ev[ev["end_kind"] == "published_return"]
    lag = (pr["last_day"] - pr["end_clock"].dt.normalize()).dt.days
    lag_counts = Counter(int(np.clip(v, -2, 3)) for v in lag)
    return {
        "assumed_clock": "IST (UTC+05:30); the report does not state a time zone",
        "daily_rows": int(len(daily)),
        "rows_with_start_after_end_of_report_day": int((start > day_end).sum()),
        "rows_with_return_after_end_of_report_day": int((ret > day_end).sum()),
        "events": int(len(ev)),
        "share_start_at_00_00": float(((starts.dt.hour == 0) & (starts.dt.minute == 0)).mean()),
        "share_start_minute_00": float((starts.dt.minute == 0).mean()),
        "uniform_expectation": {"at_00_00": 1 / 1440, "minute_00": 1 / 60},
        "share_return_minute_00": float((returns.dt.minute == 0).mean()) if len(returns) else None,
        "start_hour_shares": [float(x) for x in starts.dt.hour.value_counts(normalize=True).reindex(range(24), fill_value=0).to_numpy()],
        "return_hour_shares": [float(x) for x in returns.dt.hour.value_counts(normalize=True).reindex(range(24), fill_value=0).to_numpy()],
        "share_whose_date_changes_if_clock_were_utc": float((starts.dt.hour * 60 + starts.dt.minute < 330).mean()),
        "last_listing_day_minus_return_date_days": {
            "published_returns": int(len(pr)),
            "counts_clipped_to_minus2_to_3": {str(k): int(lag_counts.get(k, 0)) for k in range(-2, 4)},
            "share_zero": float((lag == 0).mean()) if len(pr) else None,
        },
        "note": ("Durations and counts do not depend on the zone. Only alignment with other series (weather, "
                 "demand, other countries) does. The files cannot identify the zone."),
    }


def observation_checks(ev: pd.DataFrame) -> dict:
    inside = ev[~ev["left_truncated"]]
    lag_days = (inside["first_day"] - inside["start_clock"].dt.normalize()).dt.days
    closed = ev[ev["end_kind"] == "published_return"].copy()
    closed["duration_h"] = (closed["end_clock"] - closed["start_clock"]) / HOUR
    short = closed[(closed["duration_h"] < 24) & ~closed["left_truncated"]]
    short_lag = (short["first_day"] - short["start_clock"].dt.normalize()).dt.days
    counts = Counter(int(np.clip(v, -1, 3)) for v in lag_days)
    short_counts = Counter(int(np.clip(v, -1, 3)) for v in short_lag)
    return {
        "events_starting_inside_window": int(len(inside)),
        "first_listed_days_after_start_date": {str(k): int(counts.get(k, 0)) for k in range(-1, 4)},
        "share_first_listed_on_start_date": float((lag_days == 0).mean()) if len(inside) else None,
        "closed_events_shorter_than_24h": int(len(short)),
        "share_of_closed_events_shorter_than_24h": float(len(short) / max(len(closed), 1)),
        "short_events_first_listed_days_after_start_date": {str(k): int(short_counts.get(k, 0)) for k in range(-1, 4)},
        "note_on_negative_lag": "-1 would mean listed before the stated start date",
    }


def suspect_station_texts(ev: pd.DataFrame) -> Tuple[set, int]:
    """Station texts that are a leading or trailing part of a longer text in the same state (cut at a page break)."""
    suspects = set()
    for state, names in ev.groupby("state")["station_name"].agg(lambda s: sorted(set(s))).items():
        for a in names:
            if any(len(b) > len(a) and (b.startswith(a + " ") or b.endswith(" " + a)) for b in names):
                suspects.add((state, a))
    return suspects, len(suspects)


def merge_fragments(ev: pd.DataFrame) -> pd.DataFrame:
    """One event per (state, unit, start): the fragment with the latest last listing day represents it."""
    cols = ["state", "unit_name", "start_time_source"]
    order = ev.sort_values(cols + ["last_day", "key"], kind="stable")
    return order.drop_duplicates(cols, keep="last").sort_values("key", kind="stable").reset_index(drop=True)


def post_hoc_checks(ev: pd.DataFrame) -> dict:
    """Added after the first look at the durations and after one sample event failed; not in the declared settings."""
    other = ev["outage_class_norm"] == "other"
    not_stated = ev["outage_class_source"].str.startswith("not stated")
    hours = (ev["end_clock"] - ev["start_clock"]) / HOUR
    short = (ev["end_kind"] == "published_return") & (hours < 24)
    unique_keys = ev.drop_duplicates(["state", "unit_name", "start_time_source"])
    suspects, n_suspect_texts = suspect_station_texts(ev)
    suspect_events = pd.Series(list(zip(ev["state"], ev["station_name"]))).isin(suspects)
    return {
        "label": "post hoc: added after the first look at the durations and after one sample event failed, not in the declared settings",
        "class_mix": {
            "class_other_events": int(other.sum()),
            "class_other_not_stated": int((other & not_stated).sum()),
            "class_other_mixed_classes": int((other & ~not_stated).sum()),
            "closed_events_under_24h": int(short.sum()),
            "share_of_those_with_no_class_stated": float((short & not_stated).sum() / max(short.sum(), 1)),
            "share_of_those_forced": float((short & (ev["outage_class_norm"] == "forced")).sum() / max(short.sum(), 1)),
        },
        "station_text": {
            "events": int(len(ev)),
            "state_unit_start_keys": int(len(unique_keys)),
            "events_in_excess_of_those_keys": int(len(ev) - len(unique_keys)),
            "share_in_excess": float((len(ev) - len(unique_keys)) / len(ev)) if len(ev) else None,
            "station_texts_that_are_part_of_a_longer_text_in_the_same_state": n_suspect_texts,
            "events_with_such_a_station_text": int(suspect_events.sum()),
            "keys_spanning_several_states": int((ev["n_states"] > 1).sum()),
        },
    }


# --------------------------------------------------------------------------
# survival
# --------------------------------------------------------------------------

def survival_frame(ev: pd.DataFrame, treatment: str, window_start: pd.Timestamp, window_end: pd.Timestamp,
                   floor_h: float) -> Tuple[pd.DataFrame, dict]:
    """entry, time (hours from start) and event flag per event, for one treatment of not_published rows."""
    shift = {"primary": 1, "lower": 0, "upper": 2, "censored": 0}[treatment]
    kind = ev["end_kind"]
    end = ev["end_clock"].where(kind == "published_return")
    end = end.where(kind != "ongoing_at_window_end", window_end)
    end = end.where(kind != "not_published", ev["last_day"] + shift * DAY)
    event = (kind == "published_return") | ((kind == "not_published") & (treatment != "censored"))
    time = (end - ev["start_clock"]) / HOUR
    entry = ((window_start - ev["start_clock"]) / HOUR).where(ev["left_truncated"], 0.0)
    dropped = {"no_usable_end": int(time.isna().sum())}
    floored = (time < floor_h) & time.notna()
    time = time.clip(lower=floor_h)
    bad = time.notna() & (time <= entry)
    dropped["exit_not_after_entry"] = int(bad.sum())
    dropped["floored_to_minimum"] = int(floored.sum())
    keep = time.notna() & ~bad
    frame = pd.DataFrame({"entry": entry[keep], "time": time[keep], "event": event[keep]})
    return frame, dropped


def kaplan_meier(entry: np.ndarray, time: np.ndarray, event: np.ndarray, grid: Sequence[float], z: float = 1.96) -> dict:
    """Kaplan-Meier with delayed entry. A subject is at risk at t if entry < t <= time."""
    entry = np.asarray(entry, dtype=float)
    time = np.asarray(time, dtype=float)
    event = np.asarray(event, dtype=bool)
    out = {"n": int(len(time)), "events": int(event.sum()), "censored": int((~event).sum())}
    ent_sorted, exit_sorted = np.sort(entry), np.sort(time)

    def at_risk(t):
        return np.searchsorted(ent_sorted, t, "left") - np.searchsorted(exit_sorted, t, "left")

    if not event.any():
        out.update({"median_hours": None, "grid": []})
        return out
    t_ev, d = np.unique(time[event], return_counts=True)
    n_at = at_risk(t_ev)
    surv = np.cumprod(1.0 - d / n_at)
    with np.errstate(divide="ignore", invalid="ignore"):
        green = np.cumsum(d / (n_at * (n_at - d)))
        se = np.sqrt(green) / np.abs(np.log(surv))
        lo = surv ** np.exp(z * se)
        hi = surv ** np.exp(-z * se)
    lo, hi = np.where(surv > 0, lo, np.nan), np.where(surv > 0, hi, np.nan)

    def first_below(values: np.ndarray) -> Optional[float]:
        hit = np.flatnonzero(values <= 0.5)
        return float(t_ev[hit[0]]) if hit.size else None

    out["median_hours"] = {"estimate": first_below(surv), "lo": first_below(np.nan_to_num(lo, nan=0.0)),
                           "hi": first_below(np.nan_to_num(hi, nan=0.0))}
    longest = float(time.max())
    rows = []
    for g in grid:
        i = int(np.searchsorted(t_ev, g, "right")) - 1
        s, a, b = (1.0, 1.0, 1.0) if i < 0 else (float(surv[i]), float(lo[i]), float(hi[i]))
        rows.append({"hours": float(g), "survival": s if g <= longest else None,
                     "lo": a if g <= longest else None, "hi": b if g <= longest else None,
                     "at_risk": int(at_risk(g))})
    out["grid"] = rows
    return out


def km_group(frame: pd.DataFrame, mask: pd.Series, grid: Sequence[float], left_truncated: pd.Series) -> dict:
    sub = frame[mask.reindex(frame.index, fill_value=False)]
    res = kaplan_meier(sub["entry"].to_numpy(), sub["time"].to_numpy(), sub["event"].to_numpy(), grid)
    res["left_truncated"] = int(left_truncated.reindex(sub.index, fill_value=False).sum())
    return res


def survival_tables(ev: pd.DataFrame, protocol: dict, window_start: pd.Timestamp, window_end: pd.Timestamp,
                    overlap: pd.Series, pairs: pd.DataFrame) -> dict:
    spec = protocol["survival"]
    grid, floor_h = spec["grid_hours"], spec["floor_hours"]
    equipment = set(protocol["cause"]["equipment_groups"])
    other_cause = {"unknown", "planned_work"}
    forced = ev["outage_class_norm"] == "forced"

    def masks(frame: pd.DataFrame, group_col: str = "cause_group") -> Dict[str, pd.Series]:
        cls = frame["outage_class_norm"]
        cg = frame[group_col]
        f = cls == "forced"
        out = {"all events": pd.Series(True, index=frame.index)}
        out.update({f"class: {c}": cls == c for c in ("planned", "forced", "other")})
        out["forced, equipment cause"] = f & cg.isin(equipment)
        out["forced, non_equipment cause"] = f & (cg == "non_equipment")
        out["forced, other cause (unknown, planned_work)"] = f & cg.isin(other_cause)
        out.update({f"forced equipment: {g}": f & (cg == g) for g in protocol["cause"]["equipment_groups"]})
        return out

    result: Dict[str, dict] = {"treatments": {}, "dropped": {}}
    frames: Dict[str, pd.DataFrame] = {}
    for treatment in ("primary", "lower", "upper", "censored"):
        frame, dropped = survival_frame(ev, treatment, window_start, window_end, floor_h)
        frames[treatment] = frame
        result["dropped"][treatment] = dropped
        all_masks = masks(ev)
        names = list(all_masks) if treatment == "primary" else ["all events", "forced, equipment cause"]
        result["treatments"][treatment] = {
            name: km_group(frame, all_masks[name], grid, ev["left_truncated"]) for name in names}

    primary = frames["primary"]
    sens: Dict[str, dict] = {}

    def forced_equipment(frame_ev: pd.DataFrame, group_col: str = "cause_group") -> dict:
        frame, _ = survival_frame(frame_ev, "primary", window_start, window_end, floor_h)
        mask = masks(frame_ev, group_col)["forced, equipment cause"]
        return _compact(km_group(frame, mask, grid, frame_ev["left_truncated"]))

    sens["as_primary"] = _compact(km_group(primary, masks(ev)["forced, equipment cause"], grid, ev["left_truncated"]))
    sens["hand_off_pairs_merged"] = forced_equipment(merge_hand_offs(ev, pairs))
    sens["events_in_an_overlap_dropped"] = forced_equipment(ev[~overlap.reindex(ev.index, fill_value=False)])
    sens["left_truncated_dropped"] = forced_equipment(ev[~ev["left_truncated"]])
    sens["cause_from_latest_printed_reason"] = forced_equipment(ev, "cause_latest")
    sens["cause_from_longest_printed_reason"] = forced_equipment(ev, "cause_longest")
    sens["post hoc: fragments merged by state, unit and start"] = forced_equipment(merge_fragments(ev))
    result["sensitivities_forced_equipment"] = sens
    return result


def _compact(res: dict) -> dict:
    keep = {"n": res["n"], "events": res["events"], "censored": res["censored"], "median_hours": res["median_hours"]}
    for row in res.get("grid", []):
        if row["hours"] == 168.0:
            keep["survival_at_7_days"] = row["survival"]
    return keep


# --------------------------------------------------------------------------
# cause groups
# --------------------------------------------------------------------------

def load_cause_rules_with_text(register_dir: Path, version: str) -> List[Tuple[str, str]]:
    path = Path(register_dir) / "mapping" / f"{version}.csv"
    with open(path, encoding="utf-8") as handle:
        return [(r["pattern"], r["cause_group"]) for r in csv.DictReader(handle) if r["source_id"] in (SOURCE_ID, "*")]


def classify_causes(texts: pd.Series, rules: Sequence[Tuple[str, str]], word_start: bool = False) -> pd.Series:
    """First matching rule wins; empty text and no match give 'unknown'. Works on distinct texts."""
    compiled = [(re.compile((r"\b(?:" + p + ")") if word_start else p, re.I), g) for p, g in rules]
    cache: Dict[str, str] = {}
    for text in pd.unique(texts):
        group = "unknown"
        if str(text).strip():
            for pattern, name in compiled:
                if pattern.search(text):
                    group = name
                    break
        cache[text] = group
    return texts.map(cache)


def non_equipment_split(text: pd.Series, patterns: Dict[str, str]) -> pd.Series:
    labelled = [(name, re.compile(p, re.I)) for name, p in patterns.items() if not p.startswith("everything")]
    other = next(name for name, p in patterns.items() if p.startswith("everything"))
    cache: Dict[str, str] = {}
    for t in pd.unique(text):
        cache[t] = next((name for name, pat in labelled if pat.search(t)), other)
    return text.map(cache)


def cause_report(ev: pd.DataFrame, rules: Sequence[Tuple[str, str]], protocol: dict) -> dict:
    cause = protocol["cause"]
    recomputed = classify_causes(ev["cause_text_source"], rules)
    boundary = classify_causes(ev["cause_text_source"], rules, word_start=True)
    changed = ev["cause_group"] != boundary
    moves = Counter(zip(ev.loc[changed, "cause_group"], boundary[changed]))
    table = pd.crosstab(ev["cause_group"], ev["outage_class_norm"])
    non_eq = ev[ev["cause_group"] == "non_equipment"]
    split = non_equipment_split(non_eq["cause_text_source"], cause["non_equipment_split_patterns"])
    forced = ev["outage_class_norm"] == "forced"
    equipment = ev["cause_group"].isin(cause["equipment_groups"])
    return {
        "mapping_reproduces_register": {"events": int(len(ev)), "differ": int((recomputed != ev["cause_group"]).sum())},
        "events_by_cause_group_and_class": {g: {c: int(v) for c, v in row.items()} for g, row in table.iterrows()},
        "forced_events": {
            "all": int(forced.sum()),
            "equipment_cause": int((forced & equipment).sum()),
            "non_equipment_cause": int((forced & (ev["cause_group"] == "non_equipment")).sum()),
            "other_cause_unknown_or_planned_work": int((forced & ev["cause_group"].isin(["unknown", "planned_work"])).sum()),
            "share_equipment_cause": float((forced & equipment).sum() / max(forced.sum(), 1)),
        },
        "non_equipment_split": {k: int(v) for k, v in split.value_counts().items()},
        "leading_word_boundary_variant": {
            "events_whose_group_changes": int(changed.sum()),
            "share": float(changed.mean()) if len(ev) else None,
            "largest_changes": [{"from": a, "to": b, "n": int(n)} for (a, b), n in moves.most_common(8)],
        },
        "page_break_variants": {
            "events_with_more_than_one_printed_reason": int((ev["n_reasons"] > 1).sum()),
            "group_changes_if_latest_reason_only": int((ev["cause_latest"] != ev["cause_group"]).sum()),
            "group_changes_if_longest_reason": int((ev["cause_longest"] != ev["cause_group"]).sum()),
        },
    }


# --------------------------------------------------------------------------
# roster
# --------------------------------------------------------------------------

def unit_key(station: pd.Series, unit: pd.Series) -> pd.Series:
    return normalise_station(station) + "|" + unit.astype(str).str.strip().str.upper()


def roster_test(ev: pd.DataFrame, roster_path: Optional[Path], min_coverage: float) -> dict:
    units = set(unit_key(ev["station_name"], ev["unit_name"]))
    base = {"units_with_an_event": len(units), "min_coverage": min_coverage}
    if roster_path is None:
        return {**base, "roster_available": False, "passes": False,
                "note": ("No independent unit list was supplied. Units seen in the outage rows are not independent: "
                         "they are the units that had an event, so they cannot supply units at risk with none.")}
    roster = pd.read_csv(roster_path, dtype=str, keep_default_na=False)
    covered = units & set(unit_key(roster["station"], roster["unit_no"]))
    coverage = len(covered) / len(units) if units else 0.0
    return {**base, "roster_available": True, "roster_rows": int(len(roster)), "roster_sha256": sha256_file(roster_path),
            "events_units_covered": len(covered), "coverage": coverage, "passes": coverage >= min_coverage}


# --------------------------------------------------------------------------
# PDF checks: recall and the sample
# --------------------------------------------------------------------------

def loose_present(tokens: Sequence[str], starts: Dict[Tuple[str, str], List[int]], station: str, unit: str,
                  start: str) -> bool:
    """Is a row of this station, unit and start time in the page text? (cell order: ... station, planned, unit, major, minor, start)"""
    st = station.split()
    for i in starts.get(tuple(start.split()), []):
        if i >= len(st) + 4 and tokens[i - 3] == unit and list(tokens[i - 4 - len(st): i - 4]) == st:
            return True
    return False


def draw_sample(ev: pd.DataFrame, flags: Dict[str, pd.Series], per_stratum: int, seed: int) -> pd.DataFrame:
    """Up to per_stratum events per stratum, never twice, seeded. ev must be sorted deterministically."""
    rng = np.random.default_rng(seed)
    chosen: List[Tuple[str, int]] = []
    taken = set()
    for name, mask in flags.items():
        pool = [i for i in ev.index[mask.reindex(ev.index, fill_value=False)] if i not in taken]
        pick = pool if len(pool) <= per_stratum else list(rng.choice(pool, size=per_stratum, replace=False))
        for i in sorted(pick):
            chosen.append((name, int(i)))
            taken.add(int(i))
    return pd.DataFrame(chosen, columns=["stratum", "index"])


def sample_flags(ev: pd.DataFrame, pairs: pd.DataFrame) -> Dict[str, pd.Series]:
    dur = (ev["end_clock"] - ev["start_clock"]) / HOUR
    closed = ev["end_kind"] == "published_return"
    in_pair = ev["key"].isin(set(pairs["key_a"]) | set(pairs["key_b"]))
    gap = ((ev["last_day"] - ev["first_day"]).dt.days + 1) > ev["n_days"]
    return {
        "published_return, duration under 24 h": closed & (dur < 24),
        "published_return, 24 h to under 168 h": closed & (dur >= 24) & (dur < 168),
        "published_return, 168 h or more": closed & (dur >= 168),
        "not_published": ev["end_kind"] == "not_published",
        "ongoing_at_window_end": ev["end_kind"] == "ongoing_at_window_end",
        "left_truncated": ev["left_truncated"],
        "reason printed differently on different days": ev["n_reasons"] > 1,
        "member of a hand-off pair": in_pair,
        "listed on one report day only": ev["n_days"] == 1,
        "has a presence gap": gap,
    }


def printed_parts(row: dict) -> List[dict]:
    """A row joined from a page-break cut (it carries ``page_bottom``) is checked as the two halves as printed."""
    if not row.get("page_bottom"):
        return [row]
    top = {**row, "station": row["station_top"], "reason": row["reason_top"]}
    bottom = {**row, "station": row["station_bottom"], "reason": row["reason_bottom"], "page": row["page_bottom"]}
    return [top, bottom]


def build_checks(sample: pd.DataFrame, ev: pd.DataFrame, daily: pd.DataFrame, report_days: set, seed: int) -> Tuple[list, dict]:
    """Checks keyed by PDF file: (check_id, kind, payload). kinds: listed (row dict), absent (station or stations, unit, start)."""
    rng = np.random.default_rng(seed + 1)
    keys = set(ev.loc[sample["index"], "key"])
    rows_by_key = {k: g.to_dict("records") for k, g in daily[daily["key"].isin(keys)].groupby("key", sort=False)}
    by_file: Dict[str, list] = defaultdict(list)
    meta: Dict[int, dict] = {}
    cid = 0
    for stratum, idx in zip(sample["stratum"], sample["index"]):
        e = ev.loc[idx]
        rows = sorted(rows_by_key[e["key"]], key=lambda r: r["report_date"])
        picks = [rows[0], rows[-1]] if len(rows) > 1 else [rows[0]]
        interior = rows[1:-1]
        if interior:
            picks += [interior[i] for i in sorted(rng.choice(len(interior), size=min(3, len(interior)), replace=False))]
        meta_key = e["key"]
        meta[idx] = {"stratum": stratum, "key": meta_key, "checks": [], "cut_rows": 0}
        for row in picks:
            parts = printed_parts(row)
            meta[idx]["cut_rows"] += len(parts) > 1
            for part in parts:
                by_file[row["source_file"]].append((cid, "listed", part))
                meta[idx]["checks"].append((cid, "listed", row["report_date"]))
                cid += 1
        texts = {r["station"] for r in rows} | {t for r in rows for t in (r.get("station_top", ""), r.get("station_bottom", "")) if t}
        station = e["station_name"] if len(texts) <= 1 else tuple(sorted(texts))
        for kind, day in (("before", e["first_day"] - DAY), ("after", e["last_day"] + DAY)):
            day_s = day.strftime("%Y-%m-%d")
            if day_s in report_days:
                payload = (station, e["unit_name"], e["start_time_source"])
                by_file[f"dgr10-{day_s}.pdf"].append((cid, "absent", payload))
                meta[idx]["checks"].append((cid, f"absent_{kind}", day_s))
                cid += 1
    return by_file, meta


def _pdf_text(path: Path) -> str:
    out = subprocess.run(["pdftotext", "-raw", str(path), "-"], capture_output=True, check=True)
    return out.stdout.decode("utf-8", errors="replace")


def _pdf_job(args) -> Tuple[str, int, int, List[Tuple[int, str]]]:
    path, expected_dt, checks = args
    text = _pdf_text(path)
    found = len(DT_TOKEN.findall(text))
    results: List[Tuple[int, str]] = []
    if checks:
        pages = [norm_tokens(p) for p in text.split("\f")]
        starts = [index_starts(p) for p in pages]
        for cid, kind, payload in checks:
            if kind == "listed":
                page = int(payload["page"]) - 1
                status = "no_anchor" if page >= len(pages) else match_row(pages[page], starts[page], payload)
            else:
                station, unit, start = payload
                names = [station] if isinstance(station, str) else list(station)
                present = any(loose_present(t, s, name, unit, start) for name in names for t, s in zip(pages, starts))
                status = "present" if present else "absent"
            results.append((cid, status))
    return path.name, found, expected_dt, results


def pdf_stage(register_dir: Path, daily: pd.DataFrame, by_file: dict, workers: int) -> Tuple[dict, Dict[int, str]]:
    expected = (daily.groupby("source_file").size() + (daily["return"] != "").groupby(daily["source_file"]).sum())
    files = sorted(p.name for p in (Path(register_dir) / "raw" / "cea").glob("dgr10-*.pdf"))
    jobs = [(Path(register_dir) / "raw" / "cea" / f, int(expected.get(f, 0)), by_file.get(f, [])) for f in files]
    statuses: Dict[int, str] = {}
    mismatched = []
    total_found = total_expected = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for name, found, exp, results in pool.map(_pdf_job, jobs):
            total_found += found
            total_expected += exp
            if found != exp:
                mismatched.append({"file": name, "tokens_in_text": found, "parsed_start_plus_return": exp})
            statuses.update(results)
    recall = {
        "pdfs": len(jobs), "date_time_tokens_in_text": total_found, "parsed_start_plus_return_times": total_expected,
        "pdfs_where_they_differ": len(mismatched),
        "net_difference": total_found - total_expected,
        "first_differences": sorted(mismatched, key=lambda m: -abs(m["tokens_in_text"] - m["parsed_start_plus_return"]))[:15],
    }
    return recall, statuses


def sample_report(sample: pd.DataFrame, ev: pd.DataFrame, meta: dict, statuses: Dict[int, str]) -> dict:
    listed = Counter()
    absent = Counter()
    rows, failing = [], []
    for stratum, idx in zip(sample["stratum"], sample["index"]):
        m = meta[idx]
        e = ev.loc[idx]
        ok = True
        for cid, kind, _day in m["checks"]:
            status = statuses.get(cid, "not_run")
            if kind == "listed":
                listed[status] += 1
                ok &= status == "strict"
            else:
                absent[status] += 1
                ok &= status == "absent"
        rows.append({"event_key": e["key"], "stratum": stratum, "first_listing_file": f"dgr10-{e['first_day']:%Y-%m-%d}.pdf",
                     "last_listing_file": f"dgr10-{e['last_day']:%Y-%m-%d}.pdf", "listing_days": int(e["n_days"]),
                     "end_kind": e["end_kind"], "all_checks_pass": bool(ok)})
        if not ok:
            failing.append(rows[-1]["event_key"])
    return {
        "events": len(rows), "events_passing": int(sum(r["all_checks_pass"] for r in rows)),
        "listed_checks": dict(listed), "absent_checks": dict(absent),
        "cut_rows_checked_as_halves": int(sum(meta[i].get("cut_rows", 0) for i in sample["index"])),
        "strata": {s: int(c) for s, c in Counter(sample["stratum"]).items()},
        "failing_event_keys": failing[:20], "sample": rows,
    }


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def load_inputs(register_dir: Path, verify: bool) -> Tuple[pd.DataFrame, pd.DataFrame, dict]:
    register_dir = Path(register_dir)
    items = manifest_items(register_dir)
    checked = items["cea_pdfs"] + items.get("register_csv", [])
    integrity = verify_files(checked) if verify else {"checked": 0, "problems": [], "skipped": True}
    if integrity["problems"]:
        raise ValueError(f"{len(integrity['problems'])} file(s) differ from their recorded hash: {integrity['problems'][:3]}")
    daily_path = register_dir / "interim" / "cea_daily_rows.csv"
    daily = pd.read_csv(daily_path, dtype=str, keep_default_na=False)
    register = pd.read_csv(register_dir / "register" / "outage_events.csv", dtype=str, keep_default_na=False,
                           usecols=list(REGISTER_COLUMNS))
    register = register[register["source_id"] == SOURCE_ID].drop(columns="source_id")
    meta = {"integrity": {"checked": integrity["checked"], "problems": len(integrity["problems"]),
                          "skipped": bool(integrity.get("skipped", False))},
            "daily_rows": int(len(daily)), "daily_rows_csv_sha256": sha256_file(daily_path),
            "register_csv_covers_register_checked": bool(items.get("register_csv"))}
    return daily, register, meta


def run_study(register_dir: Path, protocol: dict, roster: Optional[Path], workers: int, run_pdf: bool = True,
              verify: bool = True, frames: Optional[Tuple[pd.DataFrame, pd.DataFrame, dict]] = None,
              recall_daily: Optional[pd.DataFrame] = None) -> dict:
    """The whole study. ``frames`` = (daily rows, register events, input facts) replaces the files on disk
    (used to run the same study on repaired rows); the PDF checks always read the register folder.
    ``recall_daily`` = the rows the PDF date-time token count is compared with (the rows as parsed, when
    ``frames`` holds repaired rows, which drop the second print of a cut row)."""
    daily, register, meta = load_inputs(register_dir, verify=verify) if frames is None else frames
    ev, daily, reproduction = build_events(daily, register)
    window = protocol["window"]
    window_start = pd.Timestamp(window["first_report_day"])
    window_end = pd.Timestamp(window["last_report_day"]) + DAY
    versions = set(ev["mapping_version"])
    if len(versions) != 1:
        raise ValueError(f"register carries several mapping versions: {sorted(versions)}")
    rules = load_cause_rules_with_text(register_dir, versions.pop())
    ev["cause_latest"] = classify_causes(ev["reason_latest"], rules)
    ev["cause_longest"] = classify_causes(ev["reason_longest"], rules)
    overlap = overlap_flags(ev, window_end)
    pairs = hand_off_pairs(ev)
    result: dict = {"reproduction": reproduction, "inputs": meta}
    result["grouping"] = grouping_diagnostics(ev, daily, window_end)
    report_days = set(daily["report_date"].unique())
    if run_pdf:
        spec = protocol["sample"]
        flags = sample_flags(ev, pairs)
        ordered = {name: flags[name] for name in spec["strata_in_order"]}
        sample = draw_sample(ev, ordered, spec["n_per_stratum"], spec["seed"])
        by_file, sample_meta = build_checks(sample, ev, daily, report_days, spec["seed"])
        recall, statuses = pdf_stage(register_dir, daily if recall_daily is None else recall_daily, by_file, workers)
        result["pdf_recall"] = recall
        result["grouping_sample"] = sample_report(sample, ev, sample_meta, statuses)
    result["post_hoc"] = post_hoc_checks(ev)
    result["clock"] = clock_checks(ev, daily)
    result["observation"] = observation_checks(ev)
    result["survival"] = survival_tables(ev, protocol, window_start, window_end, overlap, pairs)
    result["causes"] = cause_report(ev, rules, protocol)
    result["events_by_class_and_end_kind"] = {c: {k: int(v) for k, v in row.items()}
                                              for c, row in pd.crosstab(ev["outage_class_norm"], ev["end_kind"]).iterrows()}
    station_counts = ev["station_name"].value_counts()
    result["concentration"] = {
        "units": int(ev["unit_id"].nunique()), "stations": int(ev["station_name"].nunique()),
        "share_of_events_top_3_stations": float(station_counts.head(3).sum() / len(ev)),
        "share_of_events_top_10_stations": float(station_counts.head(10).sum() / len(ev)),
        "top_3_stations": [{"station": s, "events": int(n)} for s, n in station_counts.head(3).items()],
    }
    result["roster"] = roster_test(ev, roster, protocol["roster"]["min_coverage"])
    result["decision"] = ("roster_test_passes: rates may be considered in a separate declared step"
                          if result["roster"]["passes"] else "descriptive_only: no rates, no AUC")
    return result


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH, roster: Optional[Path] = None,
                 workers: int = 8, run_pdf: bool = True, verify: bool = True) -> dict:
    protocol = load_protocol(protocol_path)
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Descriptive study of the CEA daily outage report for Indian thermal units, 2025-11-11 to 2026-11-10. "
                  "Research only. No rates, no model."),
        "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "results": run_study(register_dir, protocol, roster, workers, run_pdf, verify),
    }
    return _clean(report)


def _pct(x: Optional[float], digits: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{digits}f}%"


def _num(x, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x:,.{digits}f}"


def _median(m: Optional[dict]) -> str:
    if not m or m.get("estimate") is None:
        return "not reached"
    return f"{_num(m['estimate'])} ({_num(m['lo'])} to {_num(m['hi'])})"


def _km_row(name: str, res: dict) -> str:
    grid = {row["hours"]: row for row in res.get("grid", [])}

    def s(h):
        row = grid.get(h)
        return "n/a" if not row or row["survival"] is None else f"{row['survival']:.2f}"

    return (f"| {name} | {res['n']} | {res['events']} | {res['censored']} | {_median(res.get('median_hours'))} | "
            f"{s(24.0)} | {s(168.0)} | {s(720.0)} | {s(2160.0)} |")


def render_markdown(report: dict) -> str:
    r = report["results"]
    g, c, o = r["grouping"], r["clock"], r["observation"]
    L = [
        "# CEA daily outage report: descriptive study", "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` "
        f"(SHA-256 `{report['protocol']['sha256'][:12]}`, declared {report['protocol']['declared_utc']}), written before "
        "any duration, gap or overlap was computed. Nothing is committed, so this is a declared protocol, not a "
        "registered pre-registration.", "",
        f"**Decision: {r['decision']}.**", "",
        "## Reproduction of the register", "",
        f"{r['reproduction']['register_events']} register events, {r['reproduction']['groups_in_daily_rows']} groups in the "
        f"parsed daily rows; {r['reproduction']['register_not_in_daily_rows']} register events and "
        f"{r['reproduction']['daily_groups_not_in_register']} groups unmatched. Derived fields that differ: start_utc "
        f"{r['reproduction']['start_utc_not_clock_minus_ist']}, first or last seen date "
        f"{r['reproduction']['first_seen_date_differs']} / {r['reproduction']['last_seen_date_differs']}, "
        f"duration {r['reproduction']['duration_h_differs_over_0_01']}.", "",
        "## Grouping", "",
        f"- Events that would merge if station names were normalised: {g['events_that_merge_under_normalised_key']}.",
        f"- Events with a presence gap (listed, absent, listed again): {g['events_with_presence_gap']} "
        f"({_pct(g['share_with_presence_gap'])}); gap length median {_num((g['presence_gap_days'] or {}).get('median'))} days.",
        f"- Same station and unit listed with two start times on one day: {g['same_day_duplicate_unit_days']} unit-days, "
        f"{g['events_in_same_day_duplicates']} events.",
        f"- Hand-off pairs (a row without a return vanishes and a new start appears the next day): {g['hand_off_pairs']}, "
        f"{_pct(g['share_of_not_published_with_a_hand_off'])} of the {g['not_published_events']} rows without a return.",
        f"- Events that overlap another event of the same unit: {g['events_in_an_overlap']} ({_pct(g['share_in_an_overlap'])}).",
        f"- Events whose reason text changed between days: {g['events_with_more_than_one_printed_reason']}.", ""]
    if "pdf_recall" in r:
        pr, sm = r["pdf_recall"], r["grouping_sample"]
        L += [f"PDF recall: {pr['date_time_tokens_in_text']:,} date-time tokens in the text against "
              f"{pr['parsed_start_plus_return_times']:,} parsed start and return times; {pr['pdfs_where_they_differ']} of "
              f"{pr['pdfs']} PDFs differ (net {pr['net_difference']:+d}).", "",
              f"Stratified sample: {sm['events_passing']} of {sm['events']} events pass every check. Listed-row checks "
              f"{sm['listed_checks']}; day-before and day-after checks {sm['absent_checks']}. "
              f"Failing events: {len(sm['failing_event_keys'])}."
              + (f" Cut rows checked as two printed halves: {sm['cut_rows_checked_as_halves']}." if sm.get("cut_rows_checked_as_halves") else ""), ""]
    ch = c["last_listing_day_minus_return_date_days"]
    L += ["## Clock", "",
          f"- Rows with a start later than the end of their own report day: {c['rows_with_start_after_end_of_report_day']}; "
          f"with a return later than that: {c['rows_with_return_after_end_of_report_day']} (of {c['daily_rows']:,} rows).",
          f"- Starts at exactly 00:00: {_pct(c['share_start_at_00_00'], 2)} (even spread would give "
          f"{_pct(c['uniform_expectation']['at_00_00'], 2)}); starts at minute 00: {_pct(c['share_start_minute_00'])} "
          f"(even spread {_pct(c['uniform_expectation']['minute_00'])}).",
          f"- If the clock were UTC, the start date would differ for {_pct(c['share_whose_date_changes_if_clock_were_utc'])} of events.",
          f"- Published returns whose last listing day is the return date: {_pct(ch['share_zero'])} "
          f"(days between, clipped: {ch['counts_clipped_to_minus2_to_3']}).",
          f"- {c['note']}", "",
          "## How events enter the report", "",
          f"- First listed on the start date: {_pct(o['share_first_listed_on_start_date'])} of "
          f"{o['events_starting_inside_window']} events starting inside the window; days after start: "
          f"{o['first_listed_days_after_start_date']}.",
          f"- Closed events shorter than 24 h: {o['closed_events_shorter_than_24h']} "
          f"({_pct(o['share_of_closed_events_shorter_than_24h'])} of closed events); their listing lag in days: "
          f"{o['short_events_first_listed_days_after_start_date']}.", "",
          "## Durations (Kaplan-Meier with delayed entry, hours from start)", "",
          "Primary treatment: a row that left the report with no return time is an event at the end of its last "
          "listing day. Median with 95% interval; survival at 24 h, 7 d, 30 d, 90 d.", "",
          "| Group | n | Events | Censored | Median h | S(24 h) | S(7 d) | S(30 d) | S(90 d) |",
          "|---|---|---|---|---|---|---|---|---|"]
    L += [_km_row(name, res) for name, res in r["survival"]["treatments"]["primary"].items()]
    L += ["", "Other treatments of rows without a return time (median h and S(7 d)):", "",
          "| Treatment | Group | n | Median h | S(7 d) |", "|---|---|---|---|---|"]
    for treatment in ("lower", "upper", "censored"):
        for name, res in r["survival"]["treatments"][treatment].items():
            grid = {row["hours"]: row for row in res.get("grid", [])}
            s7 = grid.get(168.0, {}).get("survival")
            L.append(f"| {treatment} | {name} | {res['n']} | {_median(res.get('median_hours'))} | "
                     f"{'n/a' if s7 is None else f'{s7:.2f}'} |")
    L += ["", "Sensitivities for forced events with an equipment cause:", "",
          "| Variant | n | Events | Median h | S(7 d) |", "|---|---|---|---|---|"]
    for name, res in r["survival"]["sensitivities_forced_equipment"].items():
        s7 = res.get("survival_at_7_days")
        L.append(f"| {name} | {res['n']} | {res['events']} | {_median(res.get('median_hours'))} | "
                 f"{'n/a' if s7 is None else f'{s7:.2f}'} |")
    ph = r["post_hoc"]
    cm, stx = ph["class_mix"], ph["station_text"]
    L += ["", f"Post hoc ({ph['label'].split(': ', 1)[1]}):", "",
          f"- Class `other` is {cm['class_other_not_stated']} events with no class stated (every MW column was 0.00 on the only day "
          f"they were listed) and {cm['class_other_mixed_classes']} with mixed classes. Of the {cm['closed_events_under_24h']} closed "
          f"events shorter than 24 h, {_pct(cm['share_of_those_with_no_class_stated'])} have no class stated and "
          f"{_pct(cm['share_of_those_forced'])} are classed forced. An event with no class was only ever listed with zero MW, so "
          "whether it was forced or planned is unknown, and the forced curves leave these events out.",
          f"- Station names are cut at page breaks: {stx['station_texts_that_are_part_of_a_longer_text_in_the_same_state']} station "
          f"texts are a leading or trailing part of a longer text in the same state ({stx['events_with_such_a_station_text']} events), "
          f"and {stx['events_in_excess_of_those_keys']} events ({_pct(stx['share_in_excess'])}) share their state, unit and start "
          f"time with another event under a different station text. {stx['keys_spanning_several_states']} event keys span "
          "several states. Event and unit counts are therefore overstated, and station-level figures are not reliable.", ""]
    d = r["survival"]["dropped"]["primary"]
    L += ["", f"Dropped or floored in the primary run: {d}.", "",
          "## Cause groups", ""]
    cz = r["causes"]
    fe = cz["forced_events"]
    L += [f"- Forced events: {fe['all']}; equipment cause {fe['equipment_cause']} ({_pct(fe['share_equipment_cause'])}), "
          f"non-equipment cause {fe['non_equipment_cause']}, other cause {fe['other_cause_unknown_or_planned_work']}.",
          f"- Non-equipment split (all classes): {cz['non_equipment_split']}.",
          f"- Mapping applied again to the stored texts differs from the register for "
          f"{cz['mapping_reproduces_register']['differ']} of {cz['mapping_reproduces_register']['events']} events.",
          f"- With a leading word boundary on every pattern, {cz['leading_word_boundary_variant']['events_whose_group_changes']} "
          f"events ({_pct(cz['leading_word_boundary_variant']['share'])}) change group; largest: "
          f"{cz['leading_word_boundary_variant']['largest_changes'][:4]}.",
          f"- Reasons cut at a page break or reworded: {cz['page_break_variants']['events_with_more_than_one_printed_reason']} events; "
          f"group changes if the latest printing alone is used: {cz['page_break_variants']['group_changes_if_latest_reason_only']}, "
          f"if the longest: {cz['page_break_variants']['group_changes_if_longest_reason']}.", "",
          "| Cause group | planned | forced | other |", "|---|---|---|---|"]
    for grp, row in cz["events_by_cause_group_and_class"].items():
        L.append(f"| {grp} | {row.get('planned', 0)} | {row.get('forced', 0)} | {row.get('other', 0)} |")
    ro, cc = r["roster"], r["concentration"]
    L += ["", "## Roster test", "",
          f"{ro['units_with_an_event']} units have an event. " + (
              f"Roster coverage {_pct(ro.get('coverage'))} against {_pct(ro['min_coverage'], 0)} needed." if ro["roster_available"]
              else ro["note"]), "",
          f"Concentration: {cc['units']} units at {cc['stations']} stations; the top 3 stations hold "
          f"{_pct(cc['share_of_events_top_3_stations'])} of events, the top 10 {_pct(cc['share_of_events_top_10_stations'])}.", "",
          "## Limits", "",
          "- The report lists units that are out; units that never had an event are absent, so no event rate per unit-year "
          "exists in these files.",
          "- Time zone is assumed. Durations and survival do not depend on it.",
          "- Events shorter than the report's own cadence may be missed or seen late (see the listing lag above).",
          "- Cause groups come from keyword rules on free text and are a coarse guide, not a diagnosis.",
          "- India only. Nothing here concerns the 600 MW unit.", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", required=True, type=Path)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--roster", type=Path, default=None, help="CSV with columns station, unit_no")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--skip-pdf", action="store_true", help="skip the PDF recall check and the sample")
    parser.add_argument("--allow-hash-mismatch", action="store_true", help="skip the manifest hash check")
    args = parser.parse_args(argv)
    if not args.skip_pdf and shutil.which("pdftotext") is None:
        parser.error("pdftotext (poppler) is required; use --skip-pdf to omit the PDF checks")
    report = build_report(args.register_dir, args.protocol, args.roster, args.workers, run_pdf=not args.skip_pdf,
                          verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cea_descriptive.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "cea_descriptive.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}: {report['results']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
