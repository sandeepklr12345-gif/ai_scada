"""Tests for the CEA page-break repair (synthetic TEST FIXTURES, not CEA data).

    python -m pytest scripts/outage_risk/test_cea_repair.py -q
"""

from __future__ import annotations

import csv
import json
import random
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk import cea_descriptive as cd  # noqa: E402
from scripts.outage_risk import cea_repair as cr  # noqa: E402

PROTOCOL = cr.load_protocol()
DAILY_FIELDS = ["report_date", "source_file", "source_sha256", "page", "region", "state", "station", "unit_no", "planned_mw",
                "forced_major_mw", "forced_minor_mw", "others_mw", "start", "return", "reason"]
RULES = [("RSD|RESERVE SHUT", "non_equipment"), ("ANNUAL|OVERHAUL", "planned_work"), ("TUBE L|BOILER", "boiler"),
         ("GEN|EARTH FAULT", "generator_electrical")]


def row(day, page, station, unit="1", start="12/11/2025 09:00", ret="", state="S", reason="TUBE LEAKAGE",
        planned="0.00", major="210.00", minor="0.00", others="0.00"):
    return {"report_date": day, "source_file": f"dgr10-{day}.pdf", "source_sha256": "0" * 64, "page": str(page), "region": "R",
            "state": state, "station": station, "unit_no": unit, "planned_mw": planned, "forced_major_mw": major,
            "forced_minor_mw": minor, "others_mw": others, "start": start, "return": ret, "reason": reason}


def frame(*rows) -> pd.DataFrame:
    return pd.DataFrame(list(rows), columns=DAILY_FIELDS)


# ---------------------------------------------------------------- protocol

def test_protocol_is_declared_with_thresholds_and_the_stop_rule():
    acc = PROTOCOL["validation"]["accept_if"]
    assert acc == {"ground_truth_agreement_at_least": 0.98, "plausibility_at_least": 0.90,
                   "events_sharing_state_unit_start_after_repair_at_most": 29}
    assert "stop_if" in PROTOCOL["rebuild"] and "do not tune" in PROTOCOL["validation"]["if_not_accepted"]
    assert any(line.startswith("Not seen: how many pairs") for line in PROTOCOL["seen_before_declaring"])
    assert set(cr.PAIR_KEYS) >= {"state", "unit_no", "start", "return", "planned_mw", "others_mw"}


# ---------------------------------------------------------------- pairs and merge

def test_find_pairs_needs_consecutive_pages_and_every_other_cell_equal():
    d = frame(
        row("2026-01-30", 6, "MEENAKSHI ENERGY"), row("2026-01-30", 7, "LTD"),                    # pair
        row("2026-01-30", 7, "A", unit="2"), row("2026-01-30", 7, "B", unit="2"),                   # same page: no
        row("2026-01-30", 8, "C", unit="3"), row("2026-01-30", 10, "D", unit="3"),                  # pages not consecutive: no
        row("2026-01-30", 11, "E", unit="4"), row("2026-01-30", 12, "F", unit="4", major="200.00"),  # MW differs: no
        row("2026-01-30", 12, "G", unit="5"), row("2026-01-30", 13, "H", unit="5", start="13/11/2025 09:00"),  # start differs: no
        row("2026-01-30", 13, "I", unit="6"), row("2026-01-30", 14, "J", unit="6", state="T"),     # state differs: no
        row("2026-01-30", 14, "K", unit="7"), row("2026-01-30", 15, "L", unit="7", ret="14/11/2025 10:00"),  # return differs: no
        row("2026-01-30", 15, "M", unit="8"), row("2026-01-31", 16, "N", unit="8"),                # other file: no
    )
    top, stats = cr.find_pairs(d)
    assert top.tolist() == [0] and stats == {"candidate_pairs": 1, "candidates_sharing_a_row": 0}


def test_a_row_with_two_possible_partners_pairs_with_neither():
    d = frame(row("2026-01-30", 6, "A"), row("2026-01-30", 7, "B"), row("2026-01-30", 8, "C"),
              row("2026-01-30", 9, "X", unit="2"), row("2026-01-30", 10, "Y", unit="2"))
    top, stats = cr.find_pairs(d)
    assert top.tolist() == [3] and stats == {"candidate_pairs": 3, "candidates_sharing_a_row": 2}


def test_join_text_keeps_equal_halves_once_and_the_non_empty_half():
    top = pd.Series(["MEENAKSHI ENERGY", "SAME", "ONLY TOP", "", ""])
    bottom = pd.Series(["LTD", "SAME", "", "ONLY BOTTOM", ""])
    assert cr.join_text(top, bottom).tolist() == ["MEENAKSHI ENERGY LTD", "SAME", "ONLY TOP", "ONLY BOTTOM", ""]


def test_merge_pairs_joins_station_and_reason_and_leaves_other_rows_alone():
    d = frame(row("2026-01-30", 6, "MEENAKSHI  ENERGY ", reason="TUBE"), row("2026-01-30", 7, " LTD", reason="LEAKAGE"),
              row("2026-01-30", 7, "RAGHUNATHPUR", unit="2", start="14/04/2026 17:51"),
              row("2026-01-30", 8, "RAGHUNATHPUR", unit="2", start="14/04/2026 17:51"),
              row("2026-01-30", 9, "OTHER", unit="9"))
    top, _ = cr.find_pairs(d)
    assert top.tolist() == [0, 2]
    repaired, pairs = cr.merge_pairs(d, top)
    assert len(repaired) == 3 and repaired["station"].tolist() == ["MEENAKSHI ENERGY LTD", "RAGHUNATHPUR", "OTHER"]
    assert repaired.loc[0, "reason"] == "TUBE LEAKAGE" and repaired.loc[0, "page"] == "6"
    assert repaired.loc[2].equals(d.loc[4])
    stats = cr.pair_statistics(pairs, len(d), {"candidate_pairs": 2, "candidates_sharing_a_row": 0})
    assert (stats["pairs"], stats["identical_halves"], stats["station_differs"], stats["reason_differs"]) == (2, 1, 1, 1)
    assert stats["rows_in_pairs"] == 4 and stats["share_of_rows_in_pairs"] == pytest.approx(0.8)
    table = cr.repair_map(pairs)
    assert table.to_dict("records") == [{"state": "S", "text_top_half": "MEENAKSHI ENERGY", "text_bottom_half": "LTD",
                                         "repaired_text": "MEENAKSHI ENERGY LTD", "pairs": 1}]


# ---------------------------------------------------------------- validation

def test_validation_compares_joined_names_with_listings_that_were_not_cut():
    d = frame(
        row("2026-01-29", 5, "RAGHUNATHPUR TPP", unit="2", start="14/04/2026 17:51"),          # reference for pair 1
        row("2026-01-30", 7, "RAGHUNATHPUR", unit="2", start="14/04/2026 17:51"),
        row("2026-01-30", 8, "TPP", unit="2", start="14/04/2026 17:51"),                         # pair 1: agrees
        row("2026-01-29", 3, "WEST CO LTD", unit="1", start="10/11/2025 08:00"),                # reference for pair 2
        row("2026-01-30", 3, "WEST CO", unit="1", start="10/11/2025 08:00"),
        row("2026-01-30", 4, "PLANT LTD", unit="1", start="10/11/2025 08:00"),                  # pair 2: disagrees
        row("2026-01-29", 2, "KNOWN STATION", unit="4", start="01/11/2025 00:00"),
        row("2026-01-30", 9, "NEW STATION", unit="5", start="11/11/2025 00:00"),
        row("2026-01-30", 10, "NEW STATION", unit="5", start="11/11/2025 00:00"),               # identical halves, no reference
        row("2026-01-30", 11, "KNOWN", unit="6", start="12/11/2025 00:00"),
        row("2026-01-30", 12, "STATION", unit="6", start="12/11/2025 00:00"),                   # joined "KNOWN STATION", no reference
    )
    d = d.reset_index(drop=True)
    top, _ = cr.find_pairs(d)
    assert top.tolist() == [1, 4, 7, 9]
    _, pairs = cr.merge_pairs(d, top)
    v = cr.validate(d, top, pairs)
    assert v["pairs_with_a_reference"] == 2 and v["merged_name_equals_reference"] == 1
    assert v["ground_truth_agreement"] == pytest.approx(0.5) and v["top_half_alone_equals_reference"] == 0
    assert v["pairs_without_a_reference"] == 2 and v["plausible_among_those"] == 1 and v["plausibility"] == pytest.approx(0.5)
    assert v["disagreements_first_10"][0]["station"] == "WEST CO PLANT LTD" and v["disagreements_first_10"][0]["reference"] == "WEST CO LTD"


def test_residual_separates_rows_listed_together_from_names_that_follow_each_other():
    rows = [
        # two stations of one company listed on the same days with one start: two rows of the report
        *[row(d, 1, s, state="UP", start="07/02/2026 22:14") for d in ("2026-02-07", "2026-02-08") for s in ("KHAMBARKHERA TPS", "KUNDARKI TPS", "MAQSOODPUR TPS")],
        # one name followed by another on later days
        *[row(d, 1, "THAMMINAPATNAM TPS", state="AP", unit="2", start="07/07/2025 22:40") for d in ("2026-01-27", "2026-01-28")],
        *[row(d, 1, "MEENAKSHI ENERGY LTD", state="AP", unit="2", start="07/07/2025 22:40") for d in ("2026-01-29", "2026-01-30")],
        # punctuation only
        row("2025-12-01", 1, "METTUR TPS - II", state="TN", start="01/12/2025 01:42"),
        row("2025-12-02", 1, "METTUR TPS-II", state="TN", start="01/12/2025 01:42"),
        # one text a leading part of the other
        row("2025-11-11", 1, "NORTH CHENNAI TPS", state="TN", unit="2", start="11/11/2025 03:43"),
        row("2025-11-12", 1, "NORTH CHENNAI TPS STAGE 1", state="TN", unit="2", start="11/11/2025 03:43"),
        # a key with one text is not counted
        row("2025-11-12", 1, "ALONE", state="TN", unit="3", start="11/11/2025 03:43"),
    ]
    res = cr.residual_after_repair(frame(*rows))
    kinds = {k: (v["keys"], v["events_in_excess"]) for k, v in res["by_kind"].items()}
    assert kinds == {"listed_on_the_same_day": (1, 2), "different_names_never_on_the_same_day": (1, 1),
                     "spelling_or_punctuation": (1, 1), "part_of_a_longer_text": (1, 1)}
    assert res["keys_with_several_station_texts"] == 4 and res["events_in_excess"] == 5
    assert res["events_in_excess_listed_on_the_same_day_under_another_name"] == 2 and res["events_in_excess_otherwise"] == 3
    assert res["by_kind"]["listed_on_the_same_day"]["examples"][0]["station_texts"] == ["KHAMBARKHERA TPS", "KUNDARKI TPS", "MAQSOODPUR TPS"]
    assert cr.residual_after_repair(frame(row("2025-11-12", 1, "ALONE")))["by_kind"] == {}


def test_acceptance_needs_every_check_and_a_known_agreement():
    good_validation = {"ground_truth_agreement": 0.99, "plausibility": 0.95}
    good_rebuild = {"reproduces_register": True}
    assert cr.acceptance(good_validation, good_rebuild, 10, PROTOCOL)["accepted"] is True
    assert cr.acceptance({**good_validation, "ground_truth_agreement": 0.97}, good_rebuild, 10, PROTOCOL)["accepted"] is False
    assert cr.acceptance({**good_validation, "ground_truth_agreement": None}, good_rebuild, 10, PROTOCOL)["accepted"] is False
    assert cr.acceptance({**good_validation, "plausibility": 0.8}, good_rebuild, 10, PROTOCOL)["accepted"] is False
    assert cr.acceptance(good_validation, {"reproduces_register": False}, 10, PROTOCOL)["accepted"] is False
    assert cr.acceptance(good_validation, good_rebuild, 30, PROTOCOL)["accepted"] is False
    assert cr.acceptance(good_validation, good_rebuild, None, PROTOCOL)["accepted"] is False


# ---------------------------------------------------------------- rebuild against a literal port of the builder

def reference_events(daily: pd.DataFrame, rules) -> list:
    """scripts/build_register.py cea_events (register folder), unchanged except for its input and compiled rules."""
    ist = timezone(timedelta(hours=5, minutes=30))
    compiled = [("CEA_NPP_DGR10", re.compile(p, re.I), g) for p, g in rules]

    def cause_group(text):
        if not text.strip():
            return "unknown"
        for sid, pat, group in compiled:
            if sid in ("CEA_NPP_DGR10", "*") and pat.search(text):
                return group
        return "unknown"

    def iso(dt):
        return "" if dt is None or pd.isna(dt) else dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def hours(a, b):
        if a is None or b is None or pd.isna(a) or pd.isna(b):
            return ""
        return f"{(b - a).total_seconds() / 3600:.2f}"

    d = daily
    first_day, last_day = d.report_date.min(), d.report_date.max()
    cls_cols = [("planned_mw", "Planned Maintenance"), ("forced_major_mw", "Forced Maintenance (Major)"),
                ("forced_minor_mw", "Forced Maintenance (Minor)"), ("others_mw", "Others Maintenance")]
    out = []
    for (station, unit, start), g in d.groupby(["station", "unit_no", "start"], sort=True):
        g = g.sort_values("report_date")
        last = g.iloc[-1]
        reason = last.reason
        for r in g.reason:
            if r != reason and r.startswith(reason) or (not reason and r):
                reason = r
        nonzero = []
        for r_ in g.iloc[::-1].itertuples():
            nonzero = [(name, float(getattr(r_, c))) for c, name in cls_cols if float(getattr(r_, c)) > 0]
            if nonzero:
                break
        cls = " + ".join(n for n, _ in nonzero) if nonzero else "not stated (all MW columns 0.00)"
        mw = f"{sum(v for _, v in nonzero):.2f}" if nonzero else ""
        t0 = datetime.strptime(start, "%d/%m/%Y %H:%M").replace(tzinfo=ist)
        returns = [r for r in g["return"] if r]
        if returns:
            end_src, end_kind = returns[-1], "published_return"
            t1 = datetime.strptime(end_src, "%d/%m/%Y %H:%M").replace(tzinfo=ist)
        elif last.report_date == last_day:
            end_src, end_kind, t1 = "", "ongoing_at_window_end", None
        else:
            end_src, end_kind, t1 = "", "not_published", None
        if t1 is not None and t1 < t0:
            end_kind, t1 = "published_return_before_start", None
        norm = ("planned" if cls == "Planned Maintenance" else
                "forced" if cls.startswith("Forced") and "+" not in cls else "other")
        out.append({"source_id": "CEA_NPP_DGR10", "source_file": last.source_file, "source_sha256": last.source_sha256,
                    "snapshot_date": last.report_date, "station_name": station, "unit_name": unit,
                    "outage_class_source": cls, "start_time_source": start, "end_time_source": end_src, "end_kind": end_kind,
                    "unavailable_mw": mw, "cause_text_source": reason, "revision": str(g.reason.nunique()),
                    "first_seen_date": g.report_date.iloc[0], "last_seen_date": last.report_date,
                    "start_utc": iso(t0), "end_utc": iso(t1), "duration_h": hours(t0, t1), "outage_class_norm": norm,
                    "cause_group": cause_group(reason), "mapping_version": "cause_groups_v1",
                    "left_truncated": str(g.report_date.iloc[0] == first_day and t0.date().isoformat() < first_day)})
    return out


def random_daily(seed: int) -> pd.DataFrame:
    rng = random.Random(seed)
    days = [f"2025-11-{d:02d}" for d in range(12, 21)]
    starts = ["10/11/2025 08:30", "12/11/2025 00:00", "14/11/2025 17:45"]
    returns = ["", "", "13/11/2025 06:00", "16/11/2025 23:30", "11/11/2025 01:00", "20/11/2025 12:00"]
    reasons = ["", "TUBE", "TUBE LEAKAGE", "TUBE LEAKAGE IN ECONOMISER", "RSD", "ANNUAL OVERHAUL", "GEN EARTH FAULT", "OTHER"]
    rows = []
    for station in ("ALPHA TPS", "BETA TPP", "GAMMA"):
        for unit in ("1", "2"):
            for start in rng.sample(starts, rng.randint(1, 3)):
                for day in days:
                    if rng.random() < 0.55:
                        mw = ["0.00"] * 4
                        for i in rng.sample(range(4), rng.randint(0, 2)):
                            mw[i] = rng.choice(["60.00", "210.00", "500.00", "1000.50"])
                        rows.append(row(day, rng.randint(1, 3), station, unit=unit, start=start, ret=rng.choice(returns),
                                        state=rng.choice(["S", "T"]), reason=rng.choice(reasons), planned=mw[0], major=mw[1],
                                        minor=mw[2], others=mw[3]))
    return frame(*rows).sort_values("report_date", kind="stable").reset_index(drop=True)


@pytest.mark.parametrize("seed", range(40))
def test_rebuild_reproduces_a_literal_port_of_the_builder_on_random_rows(seed):
    daily = random_daily(seed)
    reference = pd.DataFrame(reference_events(daily, RULES))[list(cr.COMPARED)]
    rebuilt = cr.rebuild_events(daily, RULES, "cause_groups_v1")
    check = cr.check_against_register(rebuilt, reference)
    assert check["reproduces_register"], check
    assert check["rebuilt_events"] == len(reference) > 0


def test_rebuild_end_kinds_class_and_reason_rules_on_a_known_example():
    d = frame(
        row("2025-11-12", 1, "A", reason="TUBE"), row("2025-11-13", 1, "A", reason="TUBE LEAKAGE"),
        row("2025-11-14", 1, "A", reason="TUBE", major="0.00", ret="14/11/2025 12:00"),           # day of return: MW all zero
        row("2025-11-12", 1, "B", unit="2", start="10/11/2025 00:00", major="0.00", others="30.00", reason=""),
        row("2025-11-14", 1, "C", unit="3", start="13/11/2025 10:00", ret="13/11/2025 09:00", planned="500.00", major="0.00"),
    )
    ev = cr.rebuild_events(d, RULES, "cause_groups_v1").set_index("station_name")
    a, b, c = ev.loc["A"], ev.loc["B"], ev.loc["C"]
    assert (a["end_kind"], a["end_utc"], a["outage_class_source"], a["unavailable_mw"], a["outage_class_norm"]) == (
        "published_return", "2025-11-14T06:30:00Z", "Forced Maintenance (Major)", "210.00", "forced")
    assert a["cause_text_source"] == "TUBE LEAKAGE" and a["revision"] == "2" and a["cause_group"] == "boiler"
    assert a["left_truncated"] == "False" and a["first_seen_date"] == "2025-11-12" and a["duration_h"] == "51.00"
    assert (b["end_kind"], b["outage_class_source"], b["outage_class_norm"], b["cause_group"], b["left_truncated"]) == (
        "not_published", "Others Maintenance", "other", "unknown", "True")
    assert (c["end_kind"], c["end_utc"], c["duration_h"], c["outage_class_norm"]) == ("published_return_before_start", "", "", "planned")
    assert c["end_time_source"] == "13/11/2025 09:00"


# ---------------------------------------------------------------- end to end on a tiny register

def _write_register(root: Path, daily: pd.DataFrame, events: list) -> Path:
    (root / "raw" / "cea").mkdir(parents=True)
    (root / "raw" / "elexon").mkdir(parents=True)
    (root / "interim").mkdir()
    (root / "register").mkdir()
    (root / "mapping").mkdir()
    (root / "raw" / "cea" / "manifest.json").write_text("{}", encoding="utf-8")
    (root / "raw" / "elexon" / "manifest.json").write_text(json.dumps({"files": {}}), encoding="utf-8")
    with open(root / "mapping" / "cause_groups_v1.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source_id", "pattern", "cause_group"])
        w.writerows([["CEA_NPP_DGR10", p, g] for p, g in RULES])
    daily.to_csv(root / "interim" / "cea_daily_rows.csv", index=False, lineterminator="\n")
    pd.DataFrame(events).to_csv(root / "register" / "outage_events.csv", index=False, lineterminator="\n")
    return root


def _tiny_daily() -> pd.DataFrame:
    days = [f"2025-11-{d:02d}" for d in range(12, 17)]
    rows = []
    for day in days:
        ret = "16/11/2025 08:00" if day == "2025-11-16" else ""
        if day == "2025-11-14":                                   # the row straddles a page break
            rows += [row(day, 6, "MEENAKSHI ENERGY", state="TN", reason="TUBE", ret=ret),
                     row(day, 7, "LTD", state="TN", reason="LEAKAGE", ret=ret)]
        else:
            rows.append(row(day, 6, "MEENAKSHI ENERGY LTD", state="TN", reason="TUBE LEAKAGE", ret=ret))
        if day <= "2025-11-15":                                    # a second unit that is never cut
            rows.append(row(day, 8, "BETA TPP", unit="2", start="11/11/2025 00:00", state="TN", reason="RSD",
                            ret="15/11/2025 00:00" if day == "2025-11-15" else ""))
    return frame(*rows)


def test_end_to_end_repairs_a_split_name_and_recounts(tmp_path):
    daily = _tiny_daily()
    root = _write_register(tmp_path, daily, reference_events(daily, RULES))
    protocol_path = tmp_path / "repair_protocol.json"
    protocol_path.write_text(json.dumps(PROTOCOL), encoding="utf-8")
    report, table = cr.build_report(root, protocol_path)
    r = report["results"]
    assert r["pairs"]["pairs"] == 1 and r["pairs"]["station_differs"] == 1 and r["pairs"]["reason_differs"] == 1
    assert r["validation"]["pairs_with_a_reference"] == 1 and r["validation"]["ground_truth_agreement"] == 1.0
    assert r["rebuild"]["reproduces_register"] is True and r["rebuild"]["events_where_a_field_differs"] == {}
    assert r["before"]["events"] == 4 and r["after"]["events"] == 2
    assert r["before"]["events_in_excess_of_state_unit_start_keys"] == 2 and r["after"]["events_in_excess_of_state_unit_start_keys"] == 0
    assert r["after"]["events_with_more_than_one_printed_reason"] == 0
    assert r["acceptance"]["accepted"] is True and "accepted" in r["acceptance"]["decision"]
    assert r["post_hoc_residual"]["events_in_excess"] == 0 and r["post_hoc_residual"]["by_kind"] == {}
    assert table.to_dict("records")[0]["repaired_text"] == "MEENAKSHI ENERGY LTD" and r["map_rows"] == 1
    assert report["protocol"]["sha256"] == cr.sha256_file(protocol_path) and report["origin"] == "DERIVED"
    text = cr.render_markdown(report)
    assert "NaN" not in text and "## Recount" in text and "MEENAKSHI ENERGY LTD" in text
    json.dumps(report)


def test_a_rebuild_that_does_not_reproduce_the_register_stops_the_recount(tmp_path):
    daily = _tiny_daily()
    events = reference_events(daily, RULES)
    events[0]["cause_group"] = "turbine"                       # the stored register disagrees with the builder's rules
    root = _write_register(tmp_path, daily, events)
    report, _ = cr.build_report(root, cr.PROTOCOL_PATH)
    r = report["results"]
    assert r["rebuild"]["reproduces_register"] is False and r["rebuild"]["events_where_a_field_differs"] == {"cause_group": 1}
    assert r["after"] is None and "stop_if" in r["after_not_reported"]
    assert r["acceptance"]["accepted"] is False and "failed" in r["acceptance"]["decision"]
    assert "Not reported" in cr.render_markdown(report)


def test_module_makes_no_network_calls_and_writes_only_its_report_files():
    source = Path(cr.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx"):
        assert banned not in source
    main_body = source.split("def main", 1)[1]
    assert source.count("write_text(") == 2 and main_body.count("write_text(") == 2
    assert source.count(".to_csv(") == 1 and main_body.count(".to_csv(") == 1
