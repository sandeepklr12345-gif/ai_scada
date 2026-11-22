"""Tests for the gas gates re-run with revision histories (synthetic TEST FIXTURES, not Elexon data).

    python -m pytest scripts/outage_risk/test_elexon_gas_revisions.py -q
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk import elexon_gas as eg  # noqa: E402
from scripts.outage_risk import elexon_gas_revisions as er  # noqa: E402
from scripts.outage_risk import test_elexon_gas as tg  # noqa: E402

PROTOCOL = er.load_protocol()
CUTOFF = pd.Timestamp("2026-11-12T06:10:33Z")
AFTER = "2026-11-15T00:00:00Z"


def rec(i, mrid, rev, publish, **kw):
    return {**tg.msg(mrid, rev=rev, publish=publish, **kw), "id": i}


def world():
    """Held: H1 (rev 3, history 1 and 2 fetched), H2 (rev 2, revision 1 never fetched), H3 (rev 1), H4 (wind).
    Earlier window: E1 (rev 1), E2 (rev 3 published after the cut-off; revisions 1 and 2 fetched), E3 (rev 1, published after it)."""
    held = [rec(101, "H1", 3, "2026-01-01T03:00:00Z", asset="T_A-1", unit="A-1", start="2026-01-01T00:00:00Z", end="2026-01-02T00:00:00Z"),
            rec(102, "H2", 2, "2026-02-01T03:00:00Z", asset="T_A-2", unit="A-2", start="2026-02-01T00:00:00Z", end="2026-02-02T00:00:00Z"),
            rec(103, "H3", 1, "2026-03-01T00:00:00Z", asset="T_B-1", unit="B-1", start="2026-03-01T03:00:00Z", end="2026-03-02T00:00:00Z"),
            rec(104, "H4", 1, "2026-04-01T00:00:00Z", asset="T_W-1", unit="W-1", fuel="Wind")]
    earlier = [rec(201, "E1", 1, "2025-03-01T00:00:00Z", asset="T_C-1", unit="C-1", start="2025-03-01T01:00:00Z", end="2025-03-02T00:00:00Z"),
               rec(202, "E2", 3, AFTER, asset="T_D-1", unit="D-1", start="2025-04-01T00:00:00Z", end="2025-04-02T00:00:00Z"),
               rec(205, "E3", 1, AFTER, asset="T_E-1", unit="E-1", start="2025-05-01T00:00:00Z", end="2025-05-02T00:00:00Z")]
    revisions = [rec(91, "H1", 1, "2026-01-01T02:00:00Z", asset="T_A-1", unit="A-1", start="2026-01-01T00:00:00Z", end="2026-01-02T00:00:00Z"),
                 rec(92, "H1", 2, "2026-01-01T02:30:00Z", asset="T_A-1", unit="A-1", start="2026-01-01T00:00:00Z", end="2026-01-02T00:00:00Z"),
                 rec(203, "E2", 1, "2025-04-01T01:00:00Z", asset="T_D-1", unit="D-1", start="2025-04-01T00:00:00Z", end="2025-04-02T00:00:00Z"),
                 rec(204, "E2", 2, "2025-04-01T05:00:00Z", asset="T_D-1", unit="D-1", start="2025-04-01T00:00:00Z", end="2025-04-02T00:00:00Z")]
    return held, earlier, revisions


def register(root: Path, held, earlier, revisions, status="complete") -> Path:
    tg._write_register(root, held)
    out = root / "raw" / "elexon_revisions"
    out.mkdir(parents=True)
    files = {}
    for name, rows in (("detail_earlier.jsonl", earlier), ("detail_revisions.jsonl", revisions)):
        body = b"".join(json.dumps({"ids": [r["id"] for r in rows], "fetched_utc": "x", "response": {"metadata": {}, "data": rows},
                                    "missing": []}).encode() + b"\n" for rows in ([rows[:2], rows[2:]] if rows else []))
        (out / name).write_bytes(body)
        files[name] = {"size_bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    pending = {k: 0 for k in ("lists", "detail_ids", "detail_batches", "revisions", "revision_detail_ids", "revision_detail_batches")}
    (out / "manifest.json").write_text(json.dumps({"protocol": {"sha256": "x" * 64}, "status": status, "pending": pending, "files": files}),
                                       encoding="utf-8")
    return root


def run(tmp_path, held=None, earlier=None, revisions=None):
    w = world()
    root = register(tmp_path, held or w[0], earlier or w[1], revisions or w[2])
    return er.build_report(root)


# ---------------------------------------------------------------- protocol

def test_protocol_keeps_g2_strict_and_is_fixed_to_the_two_earlier_protocols():
    assert "Strict" in PROTOCOL["gates"]["G2_point_in_time"]["rule"] and "strict" in PROTOCOL["owner_decision"].lower()
    assert PROTOCOL["cutoff"]["utc"] == eg.load_protocol()["scope"]["retrieval_utc"]
    assert PROTOCOL["inputs"]["combined_window"] == {"from": "2024-11-11", "to": "2026-11-11", "note": PROTOCOL["inputs"]["combined_window"]["note"]}
    assert set(er.check_fixed_inputs(PROTOCOL)) == {"gas_audit_protocol", "revisions_fetch_protocol"}
    assert any("Nothing was computed for in-scope messages" in line for line in PROTOCOL["seen_before_declaring"])
    assert PROTOCOL["not_seen"] and PROTOCOL["information_only"]


def test_a_changed_earlier_protocol_stops_the_run(tmp_path):
    changed = tmp_path / "gas.json"
    shutil.copy(eg.PROTOCOL_PATH, changed)
    changed.write_text(changed.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="differs from the hash"):
        er.check_fixed_inputs(PROTOCOL, {"gas_audit_protocol": changed, "revisions_fetch_protocol": er.FETCH_PROTOCOL_PATH})


# ---------------------------------------------------------------- state at the cut-off

def frame_of(rows, source="held"):
    df = pd.DataFrame([{**{c: r.get(c) for c in er.RECORD_COLUMNS}, "source": source} for r in rows])
    for c in eg.TIME_COLUMNS:
        df[c] = pd.to_datetime(df[c], utc=True, errors="coerce")
    return df


def test_state_is_the_highest_revision_published_by_the_cutoff():
    rows = [rec(1, "A", 1, "2026-01-01T00:00:00Z"), rec(2, "A", 2, "2026-02-01T00:00:00Z"), rec(3, "A", 3, AFTER),
            rec(4, "B", 1, AFTER), rec(5, "C", 1, None), rec(6, None, 1, "2026-01-01T00:00:00Z")]
    state, kept, counts = er.state_at(frame_of(rows), CUTOFF)
    assert dict(zip(state["mrid"], state["id"])) == {"A": 2}
    assert counts == {"records": 6, "no_mrid": 1, "no_publish_time": 1, "published_after_cutoff": 2, "messages_seen": 3,
                      "messages_with_a_record_by_cutoff": 1, "messages_dropped_for_having_none": 2, "messages_with_tied_top_revision": 0}
    assert sorted(kept["id"]) == [1, 2]


def test_ties_between_records_of_the_same_revision_follow_amendment_1():
    held = frame_of([rec(10, "T1", 2, "2026-03-01T10:00:00Z"), rec(40, "T4", 1, "2026-03-01T09:00:00Z")], "held")
    history = frame_of([rec(11, "T1", 2, "2026-03-01T11:00:00Z"),                            # later, but the held record wins
                        rec(20, "T2", 2, "2026-03-01T09:00:00Z"), rec(21, "T2", 2, "2026-03-01T12:00:00Z"),   # later publishTime wins
                        rec(30, "T3", 2, "2026-03-01T09:00:00Z"), rec(31, "T3", 2, "2026-03-01T09:00:00Z"),   # then the higher id
                        rec(41, "T4", 2, "2026-03-01T08:00:00Z")],                           # a higher revision beats the held record
                       "revisions")
    state, _, counts = er.state_at(pd.concat([held, history], ignore_index=True), CUTOFF)
    assert dict(zip(state["mrid"], state["id"])) == {"T1": 10, "T2": 21, "T3": 31, "T4": 41}
    assert counts["messages_with_tied_top_revision"] == 3


def test_histories_flag_gaps_duplicates_and_a_missing_first_revision():
    rows = [rec(1, "ok", 1, "x"), rec(2, "ok", 2, "x"), rec(3, "gap", 1, "x"), rec(4, "gap", 3, "x"), rec(5, "late", 2, "x"),
            rec(6, "dup", 1, "x"), rec(7, "dup", 1, "x"), rec(8, "dup", 2, "x"), rec(9, "one", 1, "x")]
    h = er.message_histories(pd.DataFrame(rows))
    assert h["complete"].to_dict() == {"ok": True, "gap": False, "late": False, "dup": False, "one": True}
    assert h["missing"].to_dict() == {"ok": 0, "gap": 1, "late": 1, "dup": 0, "one": 0}
    status = pd.Series({"ok": "Active", "gap": "Active", "late": "Inactive", "dup": "Active", "one": "Active"})
    a = er.anatomy(h, status, {"ok", "gap"})
    assert (a["messages"], a["complete"], a["with_gaps"], a["highest_revision_above_1"]) == (5, 2, 3, 4)
    assert a["gap_patterns_not_exclusive"] == {"revision_1_missing": 1, "later_revisions_missing": 1,
                                               "duplicate_revision_numbers": 1, "exactly_one_revision_missing": 2}
    assert a["by_window"] == {"in the held extract": {"messages": 2, "with_gaps": 1}, "earlier window only": {"messages": 3, "with_gaps": 2}}
    assert a["by_status"]["Inactive"] == {"messages": 1, "with_gaps": 1} and a["by_highest_revision"]["1"] == {"messages": 1, "with_gaps": 0}
    empty = pd.DataFrame({"mrid": pd.Series(dtype=str), "revisionNumber": pd.Series(dtype="int64")})
    assert er.anatomy(er.message_histories(empty), status, set())["messages"] == 0


# ---------------------------------------------------------------- loading

def test_loading_merges_the_sources_and_dedupes_identical_ids(tmp_path):
    held, earlier, revisions = world()
    root = register(tmp_path, held, earlier, revisions + [held[0]])      # the held record again, identical
    frame, meta = er.load_records(root)
    assert len(frame) == 11 and meta["records_by_source"] == {"held": 4, "earlier": 3, "revisions": 5} and meta["duplicate_ids_across_files"] == 1
    assert meta["held"]["integrity"]["problems"] == 0 and meta["fetched"]["integrity"]["problems"] == 0
    assert (frame["source"] == "held").sum() == 4                         # the held copy is kept


def test_loading_stops_on_conflicting_ids_incomplete_fetch_or_changed_file(tmp_path):
    held, earlier, revisions = world()
    changed = {**held[0], "eventStatus": "Dismissed"}
    with pytest.raises(ValueError, match="same id differ"):
        er.load_records(register(tmp_path / "a", held, earlier, revisions + [changed]))
    with pytest.raises(ValueError, match="not complete"):
        er.load_records(register(tmp_path / "b", held, earlier, revisions, status="partial"))
    root = register(tmp_path / "c", held, earlier, revisions)
    (root / "raw" / "elexon_revisions" / "detail_revisions.jsonl").write_bytes(b"")
    with pytest.raises(ValueError, match="differ from their manifest"):
        er.load_records(root)
    assert len(er.load_records(root, verify=False)[0]) == 7


# ---------------------------------------------------------------- the whole re-run

def test_strict_g2_fails_on_one_in_scope_gap_and_the_decision_is_descriptive(tmp_path):
    report = er.build_report(register(tmp_path, *world()))
    r = report["results"]
    assert report["origin"] == "DERIVED" and report["protocol"]["owner_decision"].startswith("G2 stays strict")
    assert r["state_at_cutoff"]["published_after_cutoff"] == 2 and r["state_at_cutoff"]["messages_dropped_for_having_none"] == 1
    assert r["reproduction_check"] == {"held_messages": 4, "held_messages_whose_state_record_differs": 0, "variants_equal": True,
                                       "held_primary_episodes": 3, "held_primary_units": 3, "passes": True}
    p = r["variants"]["primary"]
    assert (p["messages"], p["units"], p["episodes"]) == (5, 5, 5)      # H1, H2, H3, E1, E2 (E2 as of its revision 2)
    a = r["g2_anatomy_primary_statuses"]
    assert (a["messages"], a["complete"], a["with_gaps"]) == (5, 4, 1) and a["gap_patterns_not_exclusive"]["revision_1_missing"] == 1
    g = r["gates"]
    assert g["G2_point_in_time"]["passes"] is False and g["G1_count"]["passes"] is False and g["G3_span"]["passes"] is True
    assert r["failing_gates"] == ["G1_count", "G2_point_in_time"] and r["decision"].startswith("descriptive_only")
    assert r["information_only"]["primary_without_incomplete_histories"] == {"episodes": 4, "units": 4, "g1_floor_holds": False}
    d = r["first_revision_delay"]
    assert d["n"] == 4 and d["in_scope_messages_without_revision_1"] == 1 and d["share_published_after_start"] == 0.5
    assert r["revisions_per_in_scope_message"]["max"] == 3 and r["revisions_per_in_scope_message"]["p50"] == 2
    text = er.render_markdown(report)
    assert "FAIL" in text and "NaN" not in text and "G2 strict" in text and "Information only" in text
    json.dumps(report)


def test_the_state_of_an_earlier_window_message_is_cut_at_the_held_retrieval_time(tmp_path):
    report = er.build_report(register(tmp_path, *world()))
    # E2's revision 3 was published after the cut-off, so it is seen as revision 2 and its history 1..2 is complete
    assert report["results"]["g2_anatomy_primary_statuses"]["by_window"]["earlier window only"] == {"messages": 2, "with_gaps": 0}


def test_g2_passes_when_every_in_scope_history_is_complete(tmp_path):
    held, earlier, revisions = world()
    revisions = revisions + [rec(90, "H2", 1, "2026-02-01T02:00:00Z", asset="T_A-2", unit="A-2", start="2026-02-01T00:00:00Z", end="2026-02-02T00:00:00Z")]
    r = er.build_report(register(tmp_path, held, earlier, revisions))["results"]
    assert r["gates"]["G2_point_in_time"]["passes"] is True and r["g2_anatomy_primary_statuses"]["with_gaps"] == 0
    assert r["failing_gates"] == ["G1_count"] and r["decision"].startswith("descriptive_only")


def test_a_tied_history_record_keeps_the_held_state_and_counts_as_a_duplicate_revision_number(tmp_path):
    held, earlier, revisions = world()
    revisions = revisions + [rec(301, "H3", 1, "2026-03-01T05:00:00Z", asset="T_B-1", unit="B-1", start="2026-03-01T03:00:00Z", end="2026-03-02T00:00:00Z")]
    r = er.build_report(register(tmp_path, held, earlier, revisions))["results"]
    assert r["reproduction_check"]["passes"] is True and r["state_at_cutoff"]["messages_with_tied_top_revision"] == 1
    a = r["g2_anatomy_primary_statuses"]
    assert a["gap_patterns_not_exclusive"]["duplicate_revision_numbers"] == 1 and a["with_gaps"] == 2     # H2 and H3
    assert r["gates"]["G2_point_in_time"]["passes"] is False


def test_a_held_message_that_changed_before_the_cutoff_stops_the_reproduction_check(tmp_path):
    held, earlier, revisions = world()
    revisions = revisions + [rec(300, "H3", 2, "2026-06-01T00:00:00Z", asset="T_B-1", unit="B-1")]
    with pytest.raises(ValueError, match="reproduction check failed"):
        er.build_report(register(tmp_path, held, earlier, revisions))


def test_a_retrieval_time_that_differs_from_the_cutoff_stops_the_run(tmp_path):
    root = register(tmp_path, *world())
    path = root / "raw" / "elexon" / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["retrieved_utc"] = "2026-11-13T00:00:00+00:00"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="differ"):
        er.build_report(root)


def test_module_reads_no_network_and_writes_only_its_report():
    source = Path(er.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "urllib", "socket", "httpx", "http.client"):
        assert banned not in source
    assert source.count("write_text(") == 2 and source.split("def main", 1)[1].count("write_text(") == 2
