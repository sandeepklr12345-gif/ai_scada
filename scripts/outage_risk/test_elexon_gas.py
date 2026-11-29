"""Tests for the Elexon gas audit (synthetic TEST FIXTURES, not Elexon data).

    python -m pytest scripts/outage_risk/test_elexon_gas.py -q
"""

from __future__ import annotations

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

from scripts.outage_risk import elexon_gas as eg  # noqa: E402

PROTOCOL = eg.load_protocol()
RETRIEVAL = pd.Timestamp("2026-11-12T06:10:33Z")
H = 3_600_000_000_000


def msg(mrid: str, asset: str = "T_A-1", start: str = "2026-01-01T00:00:00Z", end: str = "2026-01-02T00:00:00Z",
        status: str = "Active", utype: str = "Unplanned", fuel: str = "Fossil Gas", etype: str = "Production unavailability",
        rev: int = 1, publish: str = "2026-01-01T01:00:00Z", reason: str = "", cause: str = "Plant Fault",
        normal: float = 400.0, lost: float = 400.0, unit: str = "A-1") -> dict:
    return {"mrid": mrid, "revisionNumber": rev, "publishTime": publish, "eventType": etype, "unavailabilityType": utype,
            "assetId": asset, "affectedUnit": unit, "fuelType": fuel, "normalCapacity": normal, "unavailableCapacity": lost,
            "eventStatus": status, "eventStartTime": start, "eventEndTime": end, "cause": cause, "relatedInformation": reason}


def frame(*rows: dict) -> pd.DataFrame:
    df = pd.DataFrame(list(rows), columns=list(eg.COLUMNS))
    for c in eg.TIME_COLUMNS:
        df[c] = pd.to_datetime(df[c], utc=True, errors="coerce")
    return df


# ---------------------------------------------------------------- protocol

def test_protocol_declares_floor_and_gates_before_any_count():
    g = PROTOCOL["gates"]
    assert g["G1_count"]["min_forced_episodes"] == 200 and g["G1_count"]["min_units_with_a_forced_episode"] == 15
    assert "Passes only if every in-scope message" in g["G2_point_in_time"]["rule"]
    assert g["G3_span"]["min_months_of_event_data"] == 15
    assert any("forced gas episodes or units" in line for line in PROTOCOL["seen_before_declaring"])
    assert PROTOCOL["scope"]["dropped_statuses"] == ["Dismissed"]


# ---------------------------------------------------------------- scope and messages

def test_scope_funnel_counts_each_step():
    msgs = frame(msg("a"), msg("b", utype="Planned"), msg("c", fuel="Nuclear"), msg("d", etype="Other"),
                 msg("e", status="Dismissed"))
    scoped, funnel = eg.forced_gas_scope(msgs, PROTOCOL)
    assert [s["n"] for s in funnel] == [5, 4, 3, 2]
    assert sorted(scoped["mrid"]) == ["a", "e"]


def test_prepare_drops_unusable_rows_and_cuts_open_ends():
    rows = [msg("ok"), msg("dism", status="Dismissed"), msg("back", start="2026-01-05T00:00:00Z", end="2026-01-04T00:00:00Z"),
            msg("noend", end=None), msg("nounit", asset=None),
            msg("open", start="2026-11-10T00:00:00Z", end="2026-12-01T00:00:00Z")]
    prepared, dropped = eg.prepare_messages(frame(*rows), "assetId", ["Active", "Inactive"], RETRIEVAL)
    assert sorted(prepared["mrid"]) == ["ok", "open"]
    assert dropped["status_not_in_list"] == 1 and dropped["end_before_start"] == 1
    assert dropped["no_start_or_end_time"] == 1 and dropped["no_unit_key"] == 1
    open_row = prepared[prepared["mrid"] == "open"].iloc[0]
    assert bool(open_row["open"]) and open_row["end_ns"] == int((RETRIEVAL - eg.EPOCH) // eg.ONE_NS)
    assert not bool(prepared[prepared["mrid"] == "ok"].iloc[0]["open"])


def test_unit_key_falls_back_to_asset_when_affected_unit_missing():
    msgs = frame(msg("a", asset="T_X-1", unit="X-1"), msg("b", asset="T_Y-1", unit=None))
    prepared, _ = eg.prepare_messages(msgs, "affectedUnit", ["Active"], RETRIEVAL)
    assert sorted(prepared["unit"]) == ["T_Y-1", "X-1"]
    with pytest.raises(ValueError):
        eg.prepare_messages(msgs, "nonsense", ["Active"], RETRIEVAL)


# ---------------------------------------------------------------- episodes

def _episodes(rows, gap):
    prepared, _ = eg.prepare_messages(frame(*rows), "assetId", ["Active", "Inactive"], RETRIEVAL)
    return eg.build_episodes(prepared, gap, int((RETRIEVAL - eg.EPOCH) // eg.ONE_NS)), prepared


def test_gap_of_24_hours_merges_and_25_does_not():
    a = msg("a", start="2026-01-01T00:00:00Z", end="2026-01-01T10:00:00Z")
    near = msg("b", start="2026-01-02T10:00:00Z", end="2026-01-02T12:00:00Z")      # 24 h after a ends
    far = msg("c", start="2026-01-02T11:00:00Z", end="2026-01-02T12:00:00Z")       # 25 h after a ends
    assert len(_episodes([a, near], 24)[0]) == 1
    assert len(_episodes([a, far], 24)[0]) == 2
    assert len(_episodes([a, far], 48)[0]) == 1


def test_episodes_are_per_unit_and_open_is_flagged():
    rows = [msg("a", asset="T_A-1"), msg("b", asset="T_B-1", unit="B-1"),
            msg("c", asset="T_B-1", unit="B-1", start="2026-11-11T00:00:00Z", end="2026-12-31T00:00:00Z")]
    episodes, _ = _episodes(rows, 24)
    assert sorted(episodes["unit"]) == ["T_A-1", "T_B-1", "T_B-1"]
    assert int(episodes["open"].sum()) == 1
    empty, _ = _episodes([], 24)
    assert empty.empty


def test_overlapping_messages_counted_once_each():
    rows = [msg("a", start="2026-01-01T00:00:00Z", end="2026-01-03T00:00:00Z"),
            msg("b", start="2026-01-02T00:00:00Z", end="2026-01-04T00:00:00Z"),
            msg("c", start="2026-01-10T00:00:00Z", end="2026-01-11T00:00:00Z")]
    _, prepared = _episodes(rows, 24)
    assert eg.overlapping_messages(prepared) == 1
    assert eg.overlapping_messages(prepared.iloc[0:0]) == 0


def test_summary_counts_units_and_episode_spread():
    rows = [msg(f"a{i}", asset="T_A-1", start=f"2026-02-{i + 1:02d}T00:00:00Z", end=f"2026-02-{i + 1:02d}T03:00:00Z")
            for i in range(5)]
    rows += [msg("b", asset="T_B-1", unit="B-1")]
    episodes, prepared = _episodes(rows, 12)
    s = eg.summarise(prepared, episodes, {}, 0)
    assert s["units"] == 2 and s["episodes"] == 6 and s["episodes_per_unit"]["max"] == 5
    assert s["episodes_per_unit"]["units_with_3_or_more"] == 1


# ---------------------------------------------------------------- gates

def test_history_check_requires_every_revision_present():
    only_latest = frame(msg("a", rev=3), msg("b", rev=1))
    h = eg.history_check(only_latest)
    assert h["messages"] == 2 and h["complete"] == 1 and h["messages_with_revision_above_1"] == 1
    full = frame(msg("a", rev=1), msg("a", rev=2), msg("a", rev=3))
    assert eg.history_check(full)["complete"] == 1
    gap = frame(msg("a", rev=1), msg("a", rev=3))
    assert eg.history_check(gap)["complete"] == 0
    assert eg.history_check(frame())["share_complete"] is None


def _gate(episodes, units, complete, total, window):
    primary = {"episodes": episodes, "units": units}
    history = {"messages": total, "complete": complete, "share_complete": complete / total if total else None,
               "messages_with_revision_above_1": total - complete}
    return eg.apply_gates(PROTOCOL, primary, history, window)


def test_gates_pass_only_when_all_three_hold():
    ok = _gate(300, 20, 10, 10, ["2025-01-01", "2026-06-01"])
    assert ok["all_pass"] and eg.fuller_fetch_needs(ok) == []
    few = _gate(199, 20, 10, 10, ["2025-01-01", "2026-06-01"])
    assert not few["G1_count"]["passes"] and not few["all_pass"]
    few_units = _gate(300, 14, 10, 10, ["2025-01-01", "2026-06-01"])
    assert not few_units["G1_count"]["passes"]
    revised = _gate(300, 20, 9, 10, ["2025-01-01", "2026-06-01"])
    assert not revised["G2_point_in_time"]["passes"] and "revision" in eg.fuller_fetch_needs(revised)[0]
    short = _gate(300, 20, 10, 10, ["2025-11-11", "2026-11-11"])
    assert not short["G3_span"]["passes"] and short["G3_span"]["months"] < 12.1
    assert not _gate(300, 20, 0, 0, ["2025-01-01", "2026-06-01"])["G2_point_in_time"]["passes"]


# ---------------------------------------------------------------- descriptive extras

def test_reason_summary_separates_empty_listed_and_status_notes():
    uninformative = PROTOCOL["reasons"]["uninformative"]
    rows = [msg("a", reason=""), msg("b", reason="None"), msg("c", reason="Status changed to Completed"),
            msg("d", reason="LP valve failure")]
    s = eg.reason_summary(frame(*rows), uninformative)
    assert s["empty_share"] == 0.25 and s["declared_list_share"] == 0.25 and s["status_change_note_share"] == 0.25
    assert s["uninformative_share"] == 0.5


def test_publication_delay_uses_only_never_revised_messages():
    rows = [msg("a", rev=1, start="2026-01-02T00:00:00Z", publish="2026-01-01T00:00:00Z"),
            msg("b", rev=1, start="2026-01-02T00:00:00Z", publish="2026-01-02T06:00:00Z"),
            msg("c", rev=4, start="2026-01-02T00:00:00Z", publish="2026-01-09T00:00:00Z")]
    d = eg.publication_delay(frame(*rows))
    assert d["n"] == 2 and d["share_published_after_start"] == 0.5
    assert d["hours_after_start"]["p50"] == pytest.approx(-9.0)


def test_post_hoc_share_of_full_unavailability_is_labelled():
    rows = [msg("a", normal=400, lost=400), msg("b", normal=400, lost=100), msg("c", normal=None, lost=10)]
    r = eg.post_hoc_checks(frame(*rows))
    assert "post hoc" in r["label"] and r["messages_with_both_capacities"] == 2
    assert r["share_unavailable_at_least_90pct_of_normal"] == 0.5


# ---------------------------------------------------------------- loading and the whole audit

def _write_register(root: Path, messages: list) -> Path:
    elexon = root / "raw" / "elexon"
    (elexon / "detail").mkdir(parents=True)
    (root / "raw" / "cea").mkdir(parents=True)
    (root / "raw" / "cea" / "manifest.json").write_text("{}", encoding="utf-8")
    body = json.dumps({"metadata": {}, "data": messages}).encode()
    (elexon / "detail" / "00000.json").write_bytes(body)
    manifest = {"source": "https://example.invalid/remit", "window": ["2025-11-11", "2026-11-11"],
                "retrieved_utc": "2026-11-12T06:10:33+00:00", "message_ids": len(messages),
                "files": {"detail/00000.json": {"size_bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}}}
    (elexon / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_load_checks_files_against_the_manifest(tmp_path):
    root = _write_register(tmp_path, [msg("a")])
    msgs, meta = eg.load_messages(root)
    assert len(msgs) == 1 and meta["integrity"] == {"checked": 1, "problems": 0, "skipped": False}
    assert str(msgs["eventStartTime"].dt.tz) == "UTC"
    (root / "raw" / "elexon" / "detail" / "00000.json").write_bytes(b'{"metadata": {}, "data": []}')
    with pytest.raises(ValueError, match="differ from the manifest"):
        eg.load_messages(root)
    assert eg.load_messages(root, verify=False)[0].empty


def test_full_audit_on_a_tiny_register_is_descriptive_only(tmp_path):
    rows = [msg("a", asset="T_A-1"), msg("b", asset="T_B-1", unit="B-1", rev=2),
            msg("c", asset="T_C-1", unit="C-1", status="Dismissed"), msg("d", fuel="Nuclear")]
    root = _write_register(tmp_path, rows)
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps(PROTOCOL), encoding="utf-8")
    report = eg.build_report(root, protocol_path)
    res = report["results"]
    assert report["origin"] == "DERIVED" and report["run_id"][-9] == "-"
    assert report["protocol"]["sha256"] == hashlib.sha256(protocol_path.read_bytes()).hexdigest()
    assert res["variants"]["primary"]["episodes"] == 2 and res["variants"]["primary"]["units"] == 2
    assert res["gates"]["G1_count"]["passes"] is False and res["gates"]["G2_point_in_time"]["passes"] is False
    assert res["decision"].startswith("descriptive_only")
    text = eg.render_markdown(report)
    assert "FAIL" in text and "NaN" not in text and "What a fuller fetch would need" in text
    json.dumps(report)                         # JSON-safe


def test_audit_refuses_a_retrieval_time_that_differs_from_the_declaration(tmp_path):
    root = _write_register(tmp_path, [msg("a")])
    manifest_path = root / "raw" / "elexon" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["retrieved_utc"] = "2026-11-13T00:00:00+00:00"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="retrieval time"):
        eg.build_report(root)


def test_module_reads_no_network_and_writes_only_its_report():
    source = Path(eg.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx"):
        assert banned not in source
    main_part = source.split("def main", 1)[1]
    assert source.count("write_text(") == 2 and main_part.count("write_text(") == 2   # the two report files, only in main


def test_quantiles_handle_empty_input():
    assert eg._quantiles(np.array([])) is None
    assert eg._quantiles(np.array([1.0, 2.0, 3.0]))["p50"] == 2.0
