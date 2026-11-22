"""Tests for the all-cut-rows PDF check (synthetic TEST FIXTURES, not CEA data).

    python -m pytest scripts/outage_risk/test_cea_cut_row_check.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk import cea_cut_row_check as cc  # noqa: E402
from scripts.outage_risk import cea_descriptive as cd  # noqa: E402
from scripts.outage_risk import cea_repair as cr  # noqa: E402
from scripts.outage_risk import test_cea_repair as fx  # noqa: E402
from scripts.outage_risk import test_cea_repaired_study as base  # noqa: E402

PROTOCOL = cc.load_protocol()


def test_protocol_is_post_hoc_fixes_the_repair_protocol_and_checks_all_rows():
    assert PROTOCOL["label"] == "post hoc" and "no sampling" in PROTOCOL["check"]["rows"]
    assert "page p+1" in PROTOCOL["check"]["test"] and PROTOCOL["not_seen"]
    assert cc.check_fixed_inputs(PROTOCOL, cr.PROTOCOL_PATH)["repair_protocol"]["file"] == "config/cea_repair_protocol.json"
    changed = json.loads(json.dumps(PROTOCOL))
    changed["inputs_fixed_by_hash"]["repair_protocol"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="differs from the hash"):
        cc.check_fixed_inputs(changed, cr.PROTOCOL_PATH)


def test_half_checks_give_each_pair_a_top_and_a_bottom_id_on_its_own_page():
    d = fx.frame(fx.row("2026-01-30", 6, "MEENAKSHI ENERGY", reason="TUBE"), fx.row("2026-01-30", 7, "LTD", reason="LEAKAGE"),
                 fx.row("2026-01-31", 3, "A", unit="2"), fx.row("2026-01-31", 4, "B", unit="2"))
    top, _ = cr.find_pairs(d)
    by_file = cc.half_checks(d, top)
    assert sorted(by_file) == ["dgr10-2026-01-30.pdf", "dgr10-2026-01-31.pdf"]
    ids = {cid: (row["station"], row["page"]) for checks in by_file.values() for cid, kind, row in checks}
    assert ids == {0: ("MEENAKSHI ENERGY", "6"), 1: ("LTD", "7"), 2: ("A", "3"), 3: ("B", "4")}


def test_every_cut_row_passes_when_both_halves_are_on_their_pages(tmp_path, monkeypatch):
    root, daily = base._register(tmp_path)
    texts = base._page_text(daily)
    monkeypatch.setattr(cd, "_pdf_text", lambda path: texts[Path(path).name])
    report = cc.build_report(root, workers=2)
    r = report["results"]
    assert (r["pairs"], r["pairs_passing"], r["pdf_files_read"]) == (1, 1, 1)
    assert r["top_half_status"] == {"strict": 1} and r["bottom_half_status"] == {"strict": 1}
    assert r["bottom_page_is_next_page"] is True and r["by_state"] == {"TN": {"pairs": 1, "passing": 1}} and r["failing_pairs"] == []
    assert report["origin"] == "DERIVED" and report["label"] == "post hoc"
    text = cc.render_markdown(report)
    assert "NaN" not in text and "1 of 1 pairs pass (100.0%)" in text and "Failing pairs" not in text
    json.dumps(report)


def test_a_half_missing_from_its_page_fails_the_pair_and_is_listed(tmp_path, monkeypatch):
    root, daily = base._register(tmp_path)
    texts = base._page_text(daily)
    texts["dgr10-2025-11-14.pdf"] = texts["dgr10-2025-11-14.pdf"].replace(" LTD ", " XXX ")
    monkeypatch.setattr(cd, "_pdf_text", lambda path: texts[Path(path).name])
    report = cc.build_report(root, workers=2)
    r = report["results"]
    assert r["pairs"] == 1 and r["pairs_passing"] == 0 and r["top_half_status"] == {"strict": 1}
    assert "strict" not in r["bottom_half_status"]
    fail = r["failing_pairs"][0]
    assert (fail["station_top"], fail["station_bottom"], fail["page_top"], fail["page_bottom"]) == ("MEENAKSHI ENERGY", "LTD", "6", "7")
    assert fail["top_status"] == "strict" and fail["bottom_status"] != "strict"
    text = cc.render_markdown(report)
    assert "Failing pairs (1 listed)" in text and "0 of 1 pairs pass (0.0%)" in text


def test_a_file_without_pairs_is_not_read(tmp_path, monkeypatch):
    root, daily = base._register(tmp_path)
    texts = base._page_text(daily)
    read = []
    monkeypatch.setattr(cd, "_pdf_text", lambda path: read.append(Path(path).name) or texts[Path(path).name])
    cc.build_report(root, workers=1)
    assert read == ["dgr10-2025-11-14.pdf"]


def test_module_makes_no_network_calls_and_writes_only_its_report_files():
    source = Path(cc.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx"):
        assert banned not in source
    assert source.count("write_text(") == 2 and source.split("def main", 1)[1].count("write_text(") == 2
