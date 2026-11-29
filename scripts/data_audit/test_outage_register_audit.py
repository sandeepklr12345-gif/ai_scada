"""Tests for the outage-register audit (synthetic TEST FIXTURES, not CEA data)."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_audit.outage_register_audit import (  # noqa: E402
    expected_run,
    index_starts,
    match_row,
    norm_tokens,
    register_checks,
    swap_major_minor,
    verify_files,
    wilson,
)


def row(**over):
    base = dict(state="Haryana", station="INDIRA GANDHI STPP", unit_no="2", planned_mw="500.00",
                forced_major_mw="0.00", forced_minor_mw="0.00", others_mw="0.00",
                start="31/10/2025 23:00", **{"return": ""}, reason="ANNUAL MAINTENANCE")
    base.update(over)
    return base


# stream order observed in poppler raw text: state station planned unit major minor start others [return] reason
PAGE = ("Northern Haryana INDIRA GANDHI STPP 500.00 2 0.00 0.00 31/10/2025 23:00 0.00 ANNUAL MAINTENANCE "
        "Haryana PANIPAT TPS 0.00 7 0.00 0.00 20/10/2025 11:18 0.00 11/11/2025 11:36 RESERVE SHUT DOWN / STANDBY UNIT")


def classify(r, page=PAGE):
    tokens = norm_tokens(page)
    return match_row(tokens, index_starts(tokens), r)


def test_expected_run_orders_cells_like_the_stream_and_anchors_on_start():
    run, k = expected_run(row(**{"return": "11/11/2025 11:36"}))
    assert run[:8] == ["Haryana", "INDIRA", "GANDHI", "STPP", "500.00", "2", "0.00", "0.00"]
    assert run[k] == "31/10/2025" and run[k + 1] == "23:00"
    assert run[-4:] == ["11/11/2025", "11:36", "ANNUAL", "MAINTENANCE"]


def test_strict_match_with_and_without_return_time():
    assert classify(row()) == "strict"
    second = row(station="PANIPAT TPS", unit_no="7", planned_mw="0.00", start="20/10/2025 11:18",
                 reason="RESERVE SHUT DOWN / STANDBY UNIT", **{"return": "11/11/2025 11:36"})
    assert classify(second) == "strict"


@pytest.mark.parametrize("change", [
    dict(planned_mw="0.00"),                 # MW in the wrong column
    dict(unit_no="3"),                       # wrong unit
    dict(reason="ANNUAL MAINTENANCES"),      # altered text
    dict(**{"return": "01/11/2025 10:00"}),  # invented return time
])
def test_a_wrong_cell_is_not_strict(change):
    assert classify(row(**change)) != "strict"


def test_no_anchor_when_start_time_is_absent_from_the_page():
    assert classify(row(start="01/01/2020 00:00")) == "no_anchor"


def test_window_match_when_cells_are_interleaved_but_all_present():
    page = "Haryana INDIRA 500.00 GANDHI STPP 2 0.00 0.00 31/10/2025 23:00 ANNUAL 0.00 MAINTENANCE"
    assert classify(row(), page) == "window"


def test_swapped_values_between_neighbouring_rows_are_caught():
    # row B's unit number and MW swapped in the parse: tokens exist nearby but not in one run
    swapped = row(station="PANIPAT TPS", unit_no="2", planned_mw="500.00", start="20/10/2025 11:18",
                  reason="RESERVE SHUT DOWN / STANDBY UNIT", **{"return": "11/11/2025 11:36"})
    # not "strict"; the weaker window tier may still accept it because the values sit nearby,
    # which is why the strict rate is the number to quote
    assert classify(swapped) != "strict"


def test_comma_thousands_are_normalised():
    assert norm_tokens("Total 1,200.00 and 12") == ["Total", "1200.00", "and", "12"]


def test_wilson_interval():
    lo, hi = wilson(0, 300)
    assert lo == 0.0 and 0.011 < hi < 0.013          # zero in 300 -> upper bound about 1.3%
    lo, hi = wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert all(v != v for v in wilson(0, 0))


def test_verify_files_flags_missing_wrong_hash_and_wrong_size(tmp_path):
    good, bad = tmp_path / "g.bin", tmp_path / "b.bin"
    good.write_bytes(b"abc")
    bad.write_bytes(b"abd")
    sha = hashlib.sha256(b"abc").hexdigest()
    res = verify_files([("g", good, sha, 3), ("b", bad, sha, 3), ("s", good, sha, 4),
                        ("m", tmp_path / "none", sha, None)])
    assert res["checked"] == 4
    assert {p["file"]: p["problem"] for p in res["problems"]} == {
        "b": "sha256 differs", "s": "size differs", "m": "missing"}


def test_register_checks_recompute_counts_from_the_table():
    n = 3
    events = pd.DataFrame({
        "source_id": ["CEA_NPP_DGR10"] * n + ["ELEXON_REMIT"] * 2 + ["ELIA_ODS202"],
        "station_name": ["A", "A", "B", "x", "y", "z"],
        "unit_name": ["1", "2", "1", "u1", "u2", "g1"],
        "outage_class_source": ["not stated (all MW columns 0.00)", "Planned Maintenance", "Planned Maintenance"] + ["Planned"] * 3,
        "end_kind": ["not_published", "ongoing_at_window_end", "published_return"] + [""] * 3,
        "left_truncated": [True, False, False, "", "", ""],
        "event_status_source": [""] * 3 + ["Active", "Dismissed", ""],
        "cause_group": ["unknown", "boiler", "boiler", "unknown", "x", "unknown"],
    })
    got = {r["check"]: r["actual"] for r in register_checks(events)}
    assert got["events_CEA_NPP_DGR10"] == 3 and got["stations_CEA"] == 2 and got["units_CEA"] == 3
    assert got["cea_not_stated_class"] == 1 and got["cea_not_published_end"] == 1
    assert got["cea_ongoing_at_window_end"] == 1 and got["cea_left_truncated"] == 1
    assert got["elexon_active"] == 1 and got["elexon_dismissed"] == 1 and got["elexon_inactive"] == 0
    assert got["unknown_cause_share_CEA_NPP_DGR10"] == pytest.approx(0.333, abs=0.001)


def test_negative_control_copy_swaps_only_the_two_forced_columns_and_is_detected():
    original = row(forced_major_mw="210.00", forced_minor_mw="0.00")
    wrong = swap_major_minor(original)
    assert wrong["forced_major_mw"] == "0.00" and wrong["forced_minor_mw"] == "210.00"
    assert {k: v for k, v in wrong.items() if not k.startswith("forced")} ==            {k: v for k, v in original.items() if not k.startswith("forced")}
    page = PAGE.replace("2 0.00 0.00 31/10/2025", "2 210.00 0.00 31/10/2025")
    assert classify(original, page) == "strict" and classify(wrong, page) != "strict"
