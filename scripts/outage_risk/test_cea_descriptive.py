"""Tests for the CEA descriptive study (synthetic TEST FIXTURES, not CEA data).

    python -m pytest scripts/outage_risk/test_cea_descriptive.py -q
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk import cea_descriptive as cd  # noqa: E402

PROTOCOL = cd.load_protocol()
T = pd.Timestamp
WINDOW_START, WINDOW_END = T("2025-11-11"), T("2025-12-01")


# ---------------------------------------------------------------- protocol

def test_protocol_is_declared_with_the_stop_condition_and_ten_strata():
    assert PROTOCOL["roster"]["min_coverage"] == 0.90
    assert "no rates and no AUC" in PROTOCOL["roster"]["if_absent"]
    assert PROTOCOL["sample"]["n_per_stratum"] == 10 and len(PROTOCOL["sample"]["strata_in_order"]) == 10
    assert any("Not seen: durations" in line for line in PROTOCOL["seen_before_declaring"])
    assert set(PROTOCOL["survival"]["not_published_treatments"]) == {"primary", "lower", "upper", "censored"}


def _event(key, unit="S|1", start="2025-11-12 00:00", end=None, kind="published_return", first="2025-11-12",
           last="2025-11-13", lt=False, cls="forced", cause="boiler", n_days=2, n_reasons=1):
    return {"key": key, "unit_id": unit, "station_name": unit.split("|")[0], "unit_name": unit.split("|")[1], "state": "X",
            "start_time_source": start, "start_clock": T(start), "end_clock": T(end) if end else pd.NaT, "end_kind": kind,
            "first_day": T(first), "last_day": T(last), "left_truncated": lt, "outage_class_norm": cls,
            "outage_class_source": "Forced Maintenance (Major)", "cause_group": cause, "cause_text_source": "TUBE LEAKAGE",
            "n_days": n_days, "n_reasons": n_reasons, "n_states": 1}


def events(*rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows))


def test_sample_strata_in_code_match_the_protocol():
    ev = events(_event("a", end="2025-11-13 00:00"))
    flags = cd.sample_flags(ev, pd.DataFrame({"key_a": [], "key_b": []}))
    assert set(flags) == set(PROTOCOL["sample"]["strata_in_order"])


# ---------------------------------------------------------------- Kaplan-Meier

SIX_MP_EVENTS = [6, 6, 6, 7, 10, 13, 16, 22, 23]
SIX_MP_CENSORED = [6, 9, 10, 11, 17, 19, 20, 25, 32, 32, 34, 35]


def test_kaplan_meier_matches_the_textbook_6mp_example():
    time = np.array(SIX_MP_EVENTS + SIX_MP_CENSORED, dtype=float)
    event = np.array([True] * 9 + [False] * 12)
    res = cd.kaplan_meier(np.zeros(21), time, event, [6, 7, 10, 13, 16, 22, 23])
    got = [row["survival"] for row in res["grid"]]
    assert got == pytest.approx([0.857, 0.807, 0.753, 0.690, 0.628, 0.538, 0.448], abs=0.001)
    assert res["median_hours"]["estimate"] == 23.0 and res["events"] == 9 and res["censored"] == 12
    assert res["grid"][0]["at_risk"] == 21 and res["grid"][2]["at_risk"] == 15


def _reference_km(entry, time, event, t):
    s = 1.0
    for u in sorted(set(time[event])):
        if u > t:
            break
        n = int(((entry < u) & (time >= u)).sum())
        d = int((event & (time == u)).sum())
        s *= 1 - d / n
    return s


def test_kaplan_meier_with_delayed_entry_matches_a_direct_product_limit():
    rng = np.random.default_rng(3)
    entry = np.round(rng.uniform(0, 5, 300), 1) * (rng.random(300) < 0.4)
    time = entry + np.round(rng.exponential(4, 300) + 0.1, 1)
    event = rng.random(300) < 0.8
    res = cd.kaplan_meier(entry, time, event, [1, 3, 6, 10])
    for row in res["grid"]:
        assert row["survival"] == pytest.approx(_reference_km(entry, time, event, row["hours"]), abs=1e-12)
        assert row["lo"] <= row["survival"] <= row["hi"]


def test_kaplan_meier_edge_cases():
    none = cd.kaplan_meier(np.zeros(3), np.array([1.0, 2.0, 3.0]), np.array([False] * 3), [1])
    assert none["median_hours"] is None and none["grid"] == []
    beyond = cd.kaplan_meier(np.zeros(3), np.array([1.0, 2.0, 3.0]), np.array([True, False, False]), [10])
    assert beyond["grid"][0]["survival"] is None                                # past the longest follow-up
    all_fail = cd.kaplan_meier(np.zeros(2), np.array([1.0, 1.0]), np.array([True, True]), [1])
    assert all_fail["grid"][0]["survival"] == 0.0 and all_fail["median_hours"]["estimate"] == 1.0


# ---------------------------------------------------------------- survival inputs

def test_survival_frame_applies_each_treatment_and_counts_drops():
    ev = events(
        _event("A", end="2025-11-13 00:00", start="2025-11-12 00:00"),
        _event("B", kind="not_published", last="2025-11-14", start="2025-11-12 00:00"),
        _event("C", kind="ongoing_at_window_end", start="2025-11-20 00:00", last="2025-11-30"),
        _event("D", end="2025-11-13 00:00", start="2025-11-01 00:00", lt=True),
        _event("E", kind="published_return_before_start", start="2025-11-12 00:00"),
        _event("F", kind="not_published", start="2025-11-14 06:00", last="2025-11-14"),
    )
    floor = PROTOCOL["survival"]["floor_hours"]
    prim, dropped = cd.survival_frame(ev, "primary", WINDOW_START, WINDOW_END, floor)
    assert dropped == {"no_usable_end": 1, "exit_not_after_entry": 0, "floored_to_minimum": 0}
    assert prim.loc[0, ["entry", "time", "event"]].tolist() == [0.0, 24.0, True]
    assert prim.loc[1, "time"] == 72.0 and prim.loc[1, "event"]                  # end of last listing day
    assert prim.loc[2, "time"] == 264.0 and not prim.loc[2, "event"]            # censored at the window end
    assert prim.loc[3, "entry"] == 240.0 and prim.loc[3, "time"] == 288.0       # left truncated
    assert 4 not in prim.index and prim.loc[5, "time"] == 18.0
    lower, d_lower = cd.survival_frame(ev, "lower", WINDOW_START, WINDOW_END, floor)
    assert lower.loc[1, "time"] == 48.0 and lower.loc[5, "time"] == floor and d_lower["floored_to_minimum"] == 1
    upper, _ = cd.survival_frame(ev, "upper", WINDOW_START, WINDOW_END, floor)
    assert upper.loc[1, "time"] == 96.0
    cens, _ = cd.survival_frame(ev, "censored", WINDOW_START, WINDOW_END, floor)
    assert cens.loc[1, "time"] == 48.0 and not cens.loc[1, "event"]
    with pytest.raises(KeyError):
        cd.survival_frame(ev, "other", WINDOW_START, WINDOW_END, floor)


def test_survival_frame_drops_rows_that_would_exit_before_entry():
    ev = events(_event("A", kind="not_published", start="2025-11-01 00:00", last="2025-11-11", lt=True))
    frame, dropped = cd.survival_frame(ev, "lower", WINDOW_START, WINDOW_END, 0.01)
    assert frame.empty and dropped["exit_not_after_entry"] == 1


# ---------------------------------------------------------------- grouping

def test_hand_off_pairs_and_merge():
    ev = events(
        _event("A", kind="not_published", start="2025-11-12 09:00", first="2025-11-12", last="2025-11-14", n_days=3),
        _event("B", start="2025-11-15 03:00", end="2025-11-16 04:00", first="2025-11-15", last="2025-11-16"),
        _event("C", unit="S|2", start="2025-11-12 09:00", kind="not_published", first="2025-11-12", last="2025-11-14"),
        _event("D", unit="S|2", start="2025-11-12 08:00", first="2025-11-15", last="2025-11-15", end="2025-11-15 10:00"),
        _event("E", unit="S|3", kind="not_published", start="2025-11-12 09:00", first="2025-11-12", last="2025-11-14"),
        _event("F", unit="S|3", start="2025-11-20 09:00", first="2025-11-16", last="2025-11-17", end="2025-11-17 01:00"),
    )
    pairs = cd.hand_off_pairs(ev)
    assert pairs[["key_a", "key_b"]].values.tolist() == [["A", "B"]]       # D starts before C; F is two days later
    merged = cd.merge_hand_offs(ev, pairs)
    assert "B" not in set(merged["key"]) and len(merged) == len(ev) - 1
    a = merged[merged["key"] == "A"].iloc[0]
    assert a["end_kind"] == "published_return" and a["end_clock"] == T("2025-11-16 04:00") and a["last_day"] == T("2025-11-16")
    assert a["start_clock"] == T("2025-11-12 09:00")
    assert cd.merge_hand_offs(ev, pairs.iloc[0:0]) is ev


def test_overlap_flags_mark_both_events_of_a_pair_only():
    ev = events(
        _event("A", start="2025-11-12 00:00", end="2025-11-15 00:00"),
        _event("B", start="2025-11-14 00:00", end="2025-11-16 00:00"),
        _event("C", start="2025-11-20 00:00", end="2025-11-21 00:00"),
        _event("D", unit="S|2", start="2025-11-13 00:00", end="2025-11-14 00:00"),
        _event("E", unit="S|3", start="2025-11-13 00:00", kind="not_published", last="2025-11-14"),
        _event("F", unit="S|3", start="2025-11-15 12:00", kind="ongoing_at_window_end", last="2025-11-30"),
        _event("G", unit="S|4", start="2025-11-13 00:00", kind="not_published", last="2025-11-14"),
        _event("H", unit="S|4", start="2025-11-14 12:00", end="2025-11-14 18:00"),
    )
    flag = cd.overlap_flags(ev, WINDOW_END)
    # E ends at the end of 14 Nov and F starts after it; H starts inside G's last listing day
    assert flag.tolist() == [True, True, False, False, False, False, True, True]
    assert flag.dtype == bool
    assert cd.effective_end(ev, WINDOW_END).iloc[5] == WINDOW_END


def test_suspect_station_texts_and_fragment_merge():
    rows = []
    for key, station, last in [("1", "MEENAKSHI ENERGY LTD", "2025-11-14"), ("2", "LTD", "2025-11-15"),
                               ("3", "OTHER POWER", "2025-11-15")]:
        row = _event(key, start="2025-11-12 00:00", end="2025-11-13 00:00", last=last)
        row.update(station_name=station, unit_name="1", state="AP")
        rows.append(row)
    ev = events(*rows)
    suspects, n = cd.suspect_station_texts(ev)
    assert suspects == {("AP", "LTD")} and n == 1
    merged = cd.merge_fragments(ev)
    assert len(merged) == 1 and merged.iloc[0]["key"] == "3"                # latest last listing day represents the event


# ---------------------------------------------------------------- causes, roster, sample

def test_cause_classification_first_rule_wins_and_boundary_variant_differs():
    rules = [("RSD|RESERVE SHUT", "non_equipment"), ("ASH|MILL", "auxiliaries"), ("GEN", "generator_electrical")]
    texts = pd.Series(["RESERVE SHUT DOWN", "WASH OUT", "MILL TRIP", "", "REGENERATIVE LEAK", "COAL ASH"])
    plain = cd.classify_causes(texts, rules).tolist()
    assert plain == ["non_equipment", "auxiliaries", "auxiliaries", "unknown", "generator_electrical", "auxiliaries"]
    bounded = cd.classify_causes(texts, rules, word_start=True).tolist()
    assert bounded == ["non_equipment", "unknown", "auxiliaries", "unknown", "unknown", "auxiliaries"]


def test_non_equipment_split_uses_declared_patterns():
    patterns = PROTOCOL["cause"]["non_equipment_split_patterns"]
    text = pd.Series(["RSD", "COAL SHORTAGE", "GRID FAILURE", "SCRAPPED", "LOW SCHEDULE"])
    assert cd.non_equipment_split(text, patterns).tolist() == [
        "reserve_or_low_schedule", "fuel_or_water_supply", "grid_or_commercial", "other_non_equipment", "reserve_or_low_schedule"]


def test_roster_test_needs_an_independent_list_with_enough_coverage(tmp_path):
    ev = events(*[dict(_event(str(i)), station_name=f"ST {i}", unit_name="1") for i in range(10)])
    none = cd.roster_test(ev, None, 0.9)
    assert not none["roster_available"] and not none["passes"] and none["units_with_an_event"] == 10
    path = tmp_path / "roster.csv"
    pd.DataFrame({"station": [f"st-{i}" for i in range(9)] + ["x"], "unit_no": ["1"] * 10}).to_csv(path, index=False)
    ok = cd.roster_test(ev, path, 0.9)
    assert ok["roster_available"] and ok["coverage"] == 0.9 and ok["passes"]       # punctuation and case are normalised
    pd.DataFrame({"station": [f"st-{i}" for i in range(5)], "unit_no": ["1"] * 5}).to_csv(path, index=False)
    assert not cd.roster_test(ev, path, 0.9)["passes"]


def test_draw_sample_is_seeded_capped_and_never_repeats():
    ev = pd.DataFrame({"x": range(100)})
    flags = {"first": pd.Series(ev.index < 60, index=ev.index), "second": pd.Series(ev.index < 12, index=ev.index),
             "third": pd.Series(False, index=ev.index)}
    a = cd.draw_sample(ev, flags, 10, 7)
    b = cd.draw_sample(ev, flags, 10, 7)
    assert a.equals(b) and not a.equals(cd.draw_sample(ev, flags, 10, 8))
    assert a["index"].is_unique and a["stratum"].value_counts().to_dict() == {"first": 10, "second": 10}
    small = cd.draw_sample(ev, {"s": pd.Series(ev.index < 3, index=ev.index)}, 10, 7)
    assert sorted(small["index"]) == [0, 1, 2]


# ---------------------------------------------------------------- PDF text

PAGE = "Haryana PANIPAT TPS 0.00 6 210.00 0.00 20/10/2025 00:33 0.00 RESERVE SHUT DOWN / STANDBY UNIT"
ROW = {"state": "Haryana", "station": "PANIPAT TPS", "planned_mw": "0.00", "unit_no": "6", "forced_major_mw": "210.00",
       "forced_minor_mw": "0.00", "start": "20/10/2025 00:33", "others_mw": "0.00", "return": "", "page": "1",
       "reason": "RESERVE SHUT DOWN / STANDBY UNIT"}


def test_pdf_job_confirms_a_row_and_finds_a_row_that_should_be_absent(monkeypatch):
    monkeypatch.setattr(cd, "_pdf_text", lambda path: PAGE)
    checks = [(0, "listed", ROW), (1, "absent", ("PANIPAT TPS", "6", "20/10/2025 00:33")),
              (2, "absent", ("OTHER TPS", "6", "20/10/2025 00:33")), (3, "absent", ("PANIPAT TPS", "7", "20/10/2025 00:33")),
              (4, "listed", {**ROW, "page": "4"}), (5, "listed", {**ROW, "forced_major_mw": "999.00"})]
    name, found, expected, results = cd._pdf_job((Path("dgr10-x.pdf"), 1, checks))
    assert (name, found, expected) == ("dgr10-x.pdf", 1, 1)
    assert dict(results) == {0: "strict", 1: "present", 2: "absent", 3: "absent", 4: "no_anchor", 5: "fail"}


def test_loose_present_compares_unit_and_station_words():
    tokens = PAGE.split()
    starts = cd.index_starts(tokens)
    assert cd.loose_present(tokens, starts, "PANIPAT TPS", "6", "20/10/2025 00:33")
    assert not cd.loose_present(tokens, starts, "TPS", "6", "20/10/2025 00:34")
    assert not cd.loose_present(tokens, starts, "PANIPAT TPS", "5", "20/10/2025 00:33")


# ---------------------------------------------------------------- end to end on a tiny register

DAILY_FIELDS = ["report_date", "source_file", "source_sha256", "page", "region", "state", "station", "unit_no", "planned_mw",
                "forced_major_mw", "forced_minor_mw", "others_mw", "start", "return", "reason"]
REGISTER_FIELDS = list(cd.REGISTER_COLUMNS)


def _day_range(first, last):
    return [d.strftime("%Y-%m-%d") for d in pd.date_range(first, last)]


def _write_tiny_register(root: Path) -> Path:
    (root / "raw" / "cea").mkdir(parents=True)
    (root / "raw" / "elexon").mkdir(parents=True)
    (root / "interim").mkdir()
    (root / "register").mkdir()
    (root / "mapping").mkdir()
    (root / "raw" / "cea" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "raw" / "elexon" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "raw" / "elexon" / "manifest.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    with open(root / "mapping" / "cause_groups_v1.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "pattern", "cause_group"])
        w.writerows([["CEA_NPP_DGR10", "RSD|RESERVE SHUT", "non_equipment"], ["CEA_NPP_DGR10", "ANNUAL|OVERHAUL", "planned_work"],
                     ["CEA_NPP_DGR10", "TUBE L|BOILER", "boiler"], ["CEA_NPP_DGR10", "GEN|EARTH FAULT", "generator_electrical"]])
    # (station, unit, start, first listing day, last listing day, return, MW class column, MW, reason, left_truncated)
    spec = [
        ("ALPHA TPS", "1", "01/11/2025 10:00", "2025-11-11", "2025-11-13", "13/11/2025 08:00", "forced_major_mw", 210, "TUBE LEAKAGE", True),
        ("ALPHA TPS", "2", "12/11/2025 09:00", "2025-11-12", "2025-11-14", "", "forced_major_mw", 210, "RSD", False),
        ("ALPHA TPS", "2", "15/11/2025 03:00", "2025-11-15", "2025-11-16", "16/11/2025 04:00", "forced_minor_mw", 210, "GENERATOR EARTH FAULT", False),
        ("BETA TPP", "1", "20/11/2025 00:00", "2025-11-20", "2025-11-20", "20/11/2025 05:00", None, 0, "", False),
        ("BETA TPP", "1", "25/11/2025 06:00", "2025-11-25", "2025-11-30", "", "planned_mw", 500, "ANNUAL MAINTENANCE", False),
    ]
    daily, register = [], []
    for station, unit, start, first, last, ret, col, mw, reason, lt in spec:
        for day in _day_range(first, last):
            row = dict.fromkeys(DAILY_FIELDS, "0.00")
            row.update(report_date=day, source_file=f"dgr10-{day}.pdf", source_sha256="0" * 64, page="1", region="R", state="S",
                       station=station, unit_no=unit, start=start, reason=reason)
            row["return"] = ret if (ret and day == last) else ""
            if col and not (ret and day == last):
                row[col] = f"{mw:.2f}"
            daily.append(row)
        t0 = pd.to_datetime(start, format=cd.CLOCK_FORMAT)
        t1 = pd.to_datetime(ret, format=cd.CLOCK_FORMAT) if ret else None
        kind = "published_return" if ret else ("ongoing_at_window_end" if last == "2025-11-30" else "not_published")
        cls_src = {"forced_major_mw": "Forced Maintenance (Major)", "forced_minor_mw": "Forced Maintenance (Minor)",
                   "planned_mw": "Planned Maintenance", None: "not stated (all MW columns 0.00)"}[col]
        norm = "planned" if col == "planned_mw" else "forced" if col else "other"
        group = {"TUBE LEAKAGE": "boiler", "RSD": "non_equipment", "GENERATOR EARTH FAULT": "generator_electrical",
                 "ANNUAL MAINTENANCE": "planned_work", "": "unknown"}[reason]
        register.append({"source_id": "CEA_NPP_DGR10", "station_name": station, "unit_name": unit, "start_time_source": start,
                         "end_time_source": ret, "end_kind": kind, "outage_class_norm": norm, "outage_class_source": cls_src,
                         "cause_group": group, "cause_text_source": reason,
                         "start_utc": (t0 - cd.IST_OFFSET).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "end_utc": "" if t1 is None else (t1 - cd.IST_OFFSET).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "duration_h": "" if t1 is None else f"{(t1 - t0).total_seconds() / 3600:.2f}",
                         "first_seen_date": first, "last_seen_date": last, "left_truncated": str(lt), "revision": "1",
                         "mapping_version": "cause_groups_v1"})
    for name, rows, fields in (("interim/cea_daily_rows.csv", daily, DAILY_FIELDS), ("register/outage_events.csv", register, REGISTER_FIELDS)):
        with open(root / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    return root


def test_end_to_end_on_a_tiny_register_reproduces_events_and_stays_descriptive(tmp_path):
    root = _write_tiny_register(tmp_path)
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps(PROTOCOL), encoding="utf-8")
    report = cd.build_report(root, protocol_path, run_pdf=False)
    r = report["results"]
    assert report["origin"] == "DERIVED" and report["protocol"]["sha256"] == hashlib.sha256(protocol_path.read_bytes()).hexdigest()
    assert r["reproduction"]["register_events"] == 5 == r["reproduction"]["groups_in_daily_rows"]
    assert r["reproduction"]["start_utc_not_clock_minus_ist"] == 0 and r["reproduction"]["duration_h_differs_over_0_01"] == 0
    assert r["grouping"]["hand_off_pairs"] == 1 and r["grouping"]["events_in_an_overlap"] == 0
    assert r["causes"]["mapping_reproduces_register"]["differ"] == 0
    assert r["causes"]["forced_events"]["non_equipment_cause"] == 1 and r["post_hoc"]["class_mix"]["class_other_not_stated"] == 1
    assert r["survival"]["treatments"]["primary"]["all events"]["n"] == 5
    assert r["clock"]["rows_with_start_after_end_of_report_day"] == 0
    assert r["roster"]["passes"] is False and r["decision"] == "descriptive_only: no rates, no AUC"
    text = cd.render_markdown(report)
    assert "NaN" not in text and "Roster test" in text and "pdf_recall" not in text
    json.dumps(report)


def test_modules_make_no_network_calls_and_write_only_their_report_files():
    source = Path(cd.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx"):
        assert banned not in source
    assert source.count("write_text(") == 2 and source.split("def main", 1)[1].count("write_text(") == 2
