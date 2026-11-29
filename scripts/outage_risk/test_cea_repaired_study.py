"""Tests for the CEA study on repaired events (synthetic TEST FIXTURES, not CEA data).

    python -m pytest scripts/outage_risk/test_cea_repaired_study.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_audit.outage_register_audit import expected_run  # noqa: E402
from scripts.outage_risk import cea_descriptive as cd  # noqa: E402
from scripts.outage_risk import cea_repair as cr  # noqa: E402
from scripts.outage_risk import cea_repaired_study as rs  # noqa: E402
from scripts.outage_risk import test_cea_repair as fx  # noqa: E402

PROTOCOL = rs.load_protocol()


def test_protocol_fixes_the_inputs_by_hash_and_says_how_cut_rows_are_checked():
    fixed = rs.check_fixed_inputs(PROTOCOL, cr.PROTOCOL_PATH, cd.PROTOCOL_PATH)
    assert set(fixed) == {"repair_protocol", "descriptive_protocol"}
    assert "post hoc" in PROTOCOL["decision"]["label"] and "failed" in PROTOCOL["decision"]["declared_repair_verdict_unchanged"]
    assert "two printed halves" in PROTOCOL["study"]["listed_checks"] and PROTOCOL["not_seen"]
    assert any("no pass mark" in line for line in PROTOCOL["reporting"])


def test_a_changed_protocol_hash_stops_the_study():
    changed = json.loads(json.dumps(PROTOCOL))
    changed["inputs_fixed_by_hash"]["repair_protocol"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="differs from the hash"):
        rs.check_fixed_inputs(changed, cr.PROTOCOL_PATH, cd.PROTOCOL_PATH)


def test_printed_parts_split_a_joined_row_into_its_two_halves():
    plain = {"station": "A", "reason": "R", "page": "3", "page_bottom": ""}
    assert cd.printed_parts(plain) == [plain] and cd.printed_parts({"station": "A", "page": "3"}) == [{"station": "A", "page": "3"}]
    joined = {"station": "MEENAKSHI ENERGY LTD", "reason": "TUBE LEAKAGE", "page": "6", "page_bottom": "7",
              "station_top": "MEENAKSHI ENERGY", "station_bottom": "LTD", "reason_top": "TUBE", "reason_bottom": "LEAKAGE"}
    top, bottom = cd.printed_parts(joined)
    assert (top["station"], top["reason"], top["page"]) == ("MEENAKSHI ENERGY", "TUBE", "6")
    assert (bottom["station"], bottom["reason"], bottom["page"]) == ("LTD", "LEAKAGE", "7")


def test_merge_pairs_can_keep_the_halves_for_the_pdf_check():
    d = fx.frame(fx.row("2026-01-30", 6, "MEENAKSHI ENERGY", reason="TUBE"), fx.row("2026-01-30", 7, "LTD", reason="LEAKAGE"),
                 fx.row("2026-01-30", 9, "OTHER", unit="9"))
    top, _ = cr.find_pairs(d)
    kept, _ = cr.merge_pairs(d, top, keep_halves=True)
    assert kept.loc[0, ["station", "station_top", "station_bottom", "reason_top", "reason_bottom", "page", "page_bottom"]].tolist() == [
        "MEENAKSHI ENERGY LTD", "MEENAKSHI ENERGY", "LTD", "TUBE", "LEAKAGE", "6", "7"]
    assert kept.loc[1, ["station_top", "station_bottom", "page_bottom"]].tolist() == ["", "", ""]
    plain, _ = cr.merge_pairs(d, top)
    assert "page_bottom" not in plain.columns and plain["station"].tolist() == kept["station"].tolist()


def test_absent_check_looks_for_every_text_the_event_was_printed_under(monkeypatch):
    text = "TN LTD 0.00 1 210.00 0.00 12/11/2025 09:00 0.00 LEAKAGE"
    monkeypatch.setattr(cd, "_pdf_text", lambda path: text)
    joined = "MEENAKSHI ENERGY LTD"
    checks = [(1, "absent", (joined, "1", "12/11/2025 09:00")),
              (2, "absent", ((joined, "MEENAKSHI ENERGY", "LTD"), "1", "12/11/2025 09:00")),
              (3, "absent", ((joined, "MEENAKSHI ENERGY", "LTD"), "2", "12/11/2025 09:00"))]
    _, found, _, results = cd._pdf_job((Path("x.pdf"), 1, checks))
    assert found == 1 and dict(results) == {1: "absent", 2: "present", 3: "absent"}


# ---------------------------------------------------------------- end to end with synthetic page text

def _page_text(daily):
    """Per file, the text a PDF would give: every row's token run in page order, pages split by form feed."""
    texts = {}
    for name, rows in daily.groupby("source_file"):
        last = int(rows["page"].astype(int).max())
        pages = [" ".join(" ".join(expected_run(r)[0]) for r in rows[rows["page"] == str(p)].to_dict("records")) for p in range(1, last + 1)]
        texts[name] = "\f".join(pages)
    return texts


def _register(tmp_path, events=None):
    daily = fx._tiny_daily()
    root = fx._write_register(tmp_path, daily, events or fx.reference_events(daily, fx.RULES))
    for name in daily["source_file"].unique():
        (root / "raw" / "cea" / name).write_bytes(b"%PDF placeholder")
    return root, daily


def test_end_to_end_checks_a_cut_row_as_two_halves_and_reports_both_sets(tmp_path, monkeypatch):
    root, daily = _register(tmp_path)
    texts = _page_text(daily)
    monkeypatch.setattr(cd, "_pdf_text", lambda path: texts[Path(path).name])
    report = rs.build_report(root, workers=2)
    r, study = report["results"], report["results"]["study"]
    assert report["origin"] == "DERIVED" and "post hoc" in report["label"]
    assert r["comparison"]["unrepaired"]["events"] == 4 and r["comparison"]["repaired"]["events"] == 2
    assert r["comparison"]["repaired"]["units"] == 2 and r["rebuild"]["reproduces_register"] is True
    assert study["pdf_recall"]["pdfs_where_they_differ"] == 0 and study["pdf_recall"]["net_difference"] == 0
    sample = study["grouping_sample"]
    assert sample["events"] == 2 and sample["events_passing"] == 2
    assert sample["listed_checks"] == {"strict": 10} and sample["absent_checks"] == {"absent": 1}
    assert sample["cut_rows_checked_as_halves"] == 1
    assert r["declared_repair_verdict"]["accepted"] is True and r["post_hoc_residual"]["events_in_excess"] == 0
    text = rs.render_markdown(report)
    assert "NaN" not in text and "Post hoc" in text and "## Unrepaired and repaired side by side" in text
    assert "## Consistency of the rebuilt events" in text and "MEENAKSHI ENERGY LTD" in text
    assert "Cut rows checked as two printed halves: 1." in text and "- After the repair:" in text
    assert "therefore overstated" not in text
    json.dumps(report)


def test_a_cut_row_whose_halves_are_not_on_the_pages_fails_the_sample(tmp_path, monkeypatch):
    root, daily = _register(tmp_path)
    texts = _page_text(daily)
    texts["dgr10-2025-11-14.pdf"] = texts["dgr10-2025-11-14.pdf"].replace(" LTD ", " XXX ")      # page 7 no longer shows "LTD"
    monkeypatch.setattr(cd, "_pdf_text", lambda path: texts[Path(path).name])
    sample = rs.build_report(root, workers=2)["results"]["study"]["grouping_sample"]
    assert sample["events_passing"] == 1 and sample["listed_checks"]["strict"] == 9
    assert any("MEENAKSHI ENERGY LTD" in key for key in sample["failing_event_keys"])


def test_the_study_stops_when_the_builder_does_not_reproduce_the_register(tmp_path):
    daily = fx._tiny_daily()
    events = fx.reference_events(daily, fx.RULES)
    events[0]["cause_group"] = "turbine"
    root = fx._write_register(tmp_path, daily, events)
    with pytest.raises(ValueError, match="does not reproduce the register"):
        rs.build_report(root, workers=2)


def test_module_makes_no_network_calls_and_writes_only_its_report_files():
    source = Path(rs.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx"):
        assert banned not in source
    assert source.count("write_text(") == 2 and source.split("def main", 1)[1].count("write_text(") == 2
