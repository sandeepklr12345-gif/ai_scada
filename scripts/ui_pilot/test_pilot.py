"""Tests for the UI pilot facilitator tool (temporary files; the committed protocol is checked for design problems)."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.ui_pilot import pilot  # noqa: E402


@pytest.fixture()
def protocol_file(tmp_path: Path) -> Path:
    """A draft copy of the committed settings (the committed file is declared, so the stamp is cleared in the copy only)."""
    protocol = pilot.load()
    protocol["declared_utc"] = None
    protocol["frontend"]["commit_at_declaration"] = None
    protocol["status"] = "Draft copy for tests."
    target = tmp_path / "ui_pilot_protocol.json"
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(protocol, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return target


def test_committed_protocol_design_is_sound():
    assert pilot.check(pilot.load()) == []


def test_committed_protocol_stays_declared_with_its_build():
    protocol = pilot.load()
    assert pilot.declared(protocol)
    assert protocol["frontend"]["commit_at_declaration"]


def test_blocks_follow_start_condition_and_pairs():
    protocol = pilot.load()
    assert pilot.blocks(protocol, "P1") == [("A", "T1"), ("A", "T2"), ("B", "T3"), ("B", "T4")]
    assert pilot.blocks(protocol, "P2") == [("B", "T1"), ("B", "T2"), ("A", "T3"), ("A", "T4")]
    for person in protocol["schedule"]["persons"]:
        conditions = [c for c, _ in pilot.blocks(protocol, person)]
        assert conditions.count("A") == 2 and conditions.count("B") == 2


def test_check_catches_a_broken_schedule():
    protocol = pilot.load()
    protocol["schedule"]["persons"]["P1"]["A"] = ["T1", "T1"]
    assert any("P1" in p for p in pilot.check(protocol))
    protocol = pilot.load()
    for entry in protocol["schedule"]["persons"].values():
        entry["start"] = "A"
    assert any("alternating" in p for p in pilot.check(protocol))


def test_declare_stamps_and_hash_matches_the_file(protocol_file: Path):
    before = pilot.load(protocol_file)
    assert not pilot.declared(before)
    digest = pilot.declare(protocol_file)
    assert digest == hashlib.sha256(protocol_file.read_bytes()).hexdigest()
    after = pilot.load(protocol_file)
    assert pilot.declared(after) and list(after) == list(before)
    commit = after["frontend"]["commit_at_declaration"]
    assert commit is None or len(commit) >= 7
    assert b"\r\n" not in protocol_file.read_bytes()
    with pytest.raises(ValueError):
        pilot.declare(protocol_file)


def declared_protocol(protocol_file: Path) -> tuple[dict, str]:
    pilot.declare(protocol_file)
    return pilot.load(protocol_file), pilot.sha256(protocol_file)


def test_nothing_is_recorded_before_declaration(protocol_file: Path, tmp_path: Path):
    with pytest.raises(ValueError, match="draft"):
        pilot.append_trial(pilot.load(protocol_file), "x", tmp_path, person="P1", task="T1", correct="y", seconds=30, confidence=4, timed_out="n")
    assert not (tmp_path / "trials.csv").exists()


def test_append_trial_validates_and_derives_the_condition(protocol_file: Path, tmp_path: Path):
    protocol, digest = declared_protocol(protocol_file)
    row = pilot.append_trial(protocol, digest, tmp_path, person="P2", task="T1", correct="y", seconds=41.5, confidence=4, timed_out="n")
    assert row["condition"] == "B" and row["protocol_sha256"] == digest
    bad = dict(person="P2", task="T2", correct="y", seconds=30, confidence=3, timed_out="n")
    for change, message in [({"person": "P9"}, "unknown person"), ({"task": "T9"}, "unknown task"), ({"correct": "maybe"}, "correct"),
                            ({"seconds": 0}, "seconds"), ({"seconds": 181}, "seconds"), ({"confidence": 6}, "confidence"),
                            ({"timed_out": "y"}, "timed out")]:
        with pytest.raises(ValueError, match=message):
            pilot.append_trial(protocol, digest, tmp_path, **{**bad, **change})
    with pytest.raises(ValueError, match="already recorded"):
        pilot.append_trial(protocol, digest, tmp_path, person="P2", task="T1", correct="n", seconds=20, confidence=2, timed_out="n")
    pilot.append_trial(protocol, digest, tmp_path, person="P2", task="T2", correct="n", seconds=180, confidence=1, timed_out="y")
    assert len(pilot._read(tmp_path / "trials.csv")) == 2


def test_append_person(protocol_file: Path, tmp_path: Path):
    protocol, digest = declared_protocol(protocol_file)
    pilot.append_person(protocol, digest, tmp_path, person="P1", screen="1920x1080", seen_before="n", live_answer="no")
    with pytest.raises(ValueError, match="already"):
        pilot.append_person(protocol, digest, tmp_path, person="P1", screen="1920x1080", seen_before="n", live_answer="no")
    with pytest.raises(ValueError, match="live-answer"):
        pilot.append_person(protocol, digest, tmp_path, person="P2", screen="1920x1080", seen_before="n", live_answer="maybe")


def row(person, task, cond, correct, seconds, confidence=3):
    return {"utc": "t", "person": person, "task": task, "condition": cond, "correct": correct, "seconds": str(seconds), "confidence": str(confidence), "timed_out": "n", "protocol_sha256": "h"}


def test_rule_met_not_met_and_not_evaluable():
    met = [row("P1", "T1", "A", "y", 40), row("P3", "T1", "A", "y", 50), row("P2", "T1", "B", "y", 52),
           row("P1", "T2", "A", "y", 60), row("P2", "T2", "B", "y", 65)]
    assert pilot.rule_3d(met)["verdict"] == "met"
    slow = met[:2] + [row("P2", "T1", "B", "y", 61)] + met[3:]
    assert pilot.rule_3d(slow)["verdict"] == "not met"              # 61 > 1.2 x median(45) = 54
    wrong = met[:2] + [row("P2", "T1", "B", "n", 40)] + met[3:]
    assert pilot.rule_3d(wrong)["verdict"] == "not met"             # wrong share 1/1 against 0/2
    assert pilot.rule_3d(met[:3])["verdict"] == "not evaluable"     # no T2 yet
    assert pilot.rule_3d(wrong[:3] + [row("P1", "T2", "A", "y", 30)])["verdict"] == "not met"   # T1 already fails, T2 missing B


def test_summarize_reports_counts_and_flags_mixed_protocol_versions():
    protocol = pilot.load()
    trials = [row("P1", "T1", "A", "y", 40), row("P2", "T1", "B", "n", 80)]
    trials[1]["protocol_sha256"] = "other"
    text = pilot.summarize(protocol, trials, [{"person": "P1", "live_answer": "no", "protocol_sha256": "h"}])
    assert "n = 2" in text and "WARNING" in text and "no 1" in text and "no claim about operators" in text


def reply_set(**over):
    base = {
        "/predictions/latest": {"predictions": [{"prediction_horizon_minutes": 30}],
                                "contract": {"quality": ["SKILL_VS_PERSISTENCE_NOT_POSITIVE_30MIN"], "lineage": {"skill_vs_persistence_mean_of_folds": {"30min": -0.2}}}},
        "/outage-risk/summary": {"run_id": "20261119T100525Z-79156adb"},
        "/lineage/runs": {"runs": [{"run_id": "20261119T100525Z-79156adb", "n_claims": 8}]},
        "/lineage/runs/20261119T100525Z-79156adb": {"claims": [{}] * 8},
        "/virtual-sensors/unit2-tey": {"estimate_available": False, "readiness": "NOT_READY", "candidates": [{"passes": False}], "reason": "no candidate passes"},
    }
    base.update(over)
    return lambda path: base[path]


def test_key_from_replies():
    key, problems = pilot.derive_key(reply_set())
    assert problems == []
    assert key["T1"]["answer"] == "measured"
    assert key["T2"] == {"compared_with": "the last measured value held flat", "verdict": "not shown to beat it"}
    assert key["T3"] == {"run_id": "20261119T100525Z-79156adb", "run_id_short": "79156adb", "claims": 8}
    assert key["T4"]["usable"] is False and key["T4"]["any_candidate_passes"] is False


def test_key_flags_what_must_be_settled_first():
    positive = reply_set(**{"/predictions/latest": {"predictions": [{"prediction_horizon_minutes": 30}], "contract": {"quality": [], "lineage": {"skill_vs_persistence_mean_of_folds": {"30min": 0.04}}}}})
    key, problems = pilot.derive_key(positive)
    assert key["T2"]["verdict"].startswith("shown to beat it") and problems == []
    key, problems = pilot.derive_key(reply_set(**{"/predictions/latest": {"predictions": [], "contract": {"quality": []}}}))
    assert any("30-minute" in p for p in problems) and key["T2"]["verdict"] == "unknown"
    _, problems = pilot.derive_key(reply_set(**{"/lineage/runs": {"runs": [{"run_id": "20261119T100525Z-79156adb", "n_claims": 7}]}}))
    assert any("run list says 7" in p for p in problems)
    _, problems = pilot.derive_key(reply_set(**{"/virtual-sensors/unit2-tey": {"estimate_available": True}}))
    assert any("no longer holds" in p for p in problems)
