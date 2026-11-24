"""Tests for the structured decision fields (backend item B4): ``scripts/api/decision_events.py``, the stored text written
by ``persist_dss_decision_event`` in ``scripts/api/main.py``, and the ``/decision/history`` route.

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

The functions of ``main.py`` are cut out of its source and run against fakes (no database, no model, no server). The
evaluation report behind the contract block is a hand-built TEST FIXTURE (``world``), not a result.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest
from fastapi import HTTPException

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import decision_events as D  # noqa: E402
from scripts.api import lane_keys, plant_contract as P  # noqa: E402
from scripts.api.test_plant_contract import _from_main, world  # noqa: E402,F401
from scripts.decision_support.decision_engine import DecisionInput, DecisionSupportEngine  # noqa: E402

REASON = "The 600 MW stream has forecasting support, but no compatible anomaly detector is available."
LEGACY = f"DSS decision: LEVEL_2; action=APPROVAL_REQUIRED; reason={REASON}; anomaly_score=None; predicted_attack_mechanism=None; classifier_score=None"
CURRENT = f"DSS decision: LEVEL_2; action=APPROVAL_REQUIRED; reason={REASON}; anomaly_score=None"
NONE = {"level": None, "action": None, "reason": None}


# --------------------------------------------------------------------------
# reading the stored event
# --------------------------------------------------------------------------

@pytest.mark.parametrize("code, text, expected", [
    ("DSS_LEVEL_2", CURRENT, {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON}),
    ("DSS_LEVEL_2", LEGACY, {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON}),  # stored before B4
    ("DSS_LEVEL_3", "DSS decision: LEVEL_3; action=HUMAN_ONLY; reason=Persistent anomaly.; anomaly_score=0.5",
     {"level": "LEVEL_3", "action": "HUMAN_ONLY", "reason": "Persistent anomaly."}),
    ("DSS_LEVEL_2", "DSS decision: LEVEL_2; action=A; reason=one; two, three; anomaly_score=None",
     {"level": "LEVEL_2", "action": "A", "reason": "one; two, three"}),  # a ';' inside the reason is kept
    ("DSS_LEVEL_2", "DSS decision: LEVEL_2; action=A; reason=line one\nline two; anomaly_score=None",
     {"level": "LEVEL_2", "action": "A", "reason": "line one\nline two"}),
    ("DSS_LEVEL_2", "DSS decision: LEVEL_2; action=A; reason=; anomaly_score=None", {"level": "LEVEL_2", "action": "A", "reason": ""}),
    (None, CURRENT, {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON}),  # no usable code: level from the text
    ("OTHER_CODE", CURRENT, {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON}),
    ("DSS_LEVEL_9", CURRENT, {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON}),
    ("DSS_LEVEL_2", "something else entirely", {"level": "LEVEL_2", "action": None, "reason": None}),  # level survives
    ("DSS_LEVEL_2", None, {"level": "LEVEL_2", "action": None, "reason": None}),
    ("DSS_LEVEL_2", 7, {"level": "LEVEL_2", "action": None, "reason": None}),
    ("DSS_LEVEL_2", "DSS decision: LEVEL_2; action=A; reason=r", {"level": "LEVEL_2", "action": None, "reason": None}),  # cut short
    ("DSS_LEVEL_2", CURRENT.replace("LEVEL_2", "LEVEL_3", 1), NONE),  # the code and the text disagree: nothing is guessed
    ("DSS_LEVEL_3", CURRENT, NONE),
    (None, None, NONE),
    (5, "", NONE),
])
def test_level_action_and_reason_are_read_from_the_stored_code_and_text(code, text, expected):
    assert D.structured_decision(code, text) == expected


def test_the_flag_names_any_event_that_could_not_be_read_fully():
    ok = {"decision": {"level": "LEVEL_2", "action": "A", "reason": "r"}}
    assert D.decision_event_flags([]) == [] and D.decision_event_flags([ok, ok]) == []
    for bad in (NONE, {"level": "LEVEL_2", "action": None, "reason": None}, {"level": None, "action": "A", "reason": "r"}):
        assert D.decision_event_flags([ok, {"decision": bad}]) == [D.NOT_PARSED_FLAG]
    assert D.decision_event_flags([{"decision": {"level": "LEVEL_2", "action": "A", "reason": ""}}]) == []  # an empty reason is read, not lost


# --------------------------------------------------------------------------
# the stored text of a new event
# --------------------------------------------------------------------------

class RecordingStorage:
    def __init__(self):
        self.saved = []

    def save_alarm(self, **kwargs):
        self.saved.append(kwargs)
        return 100 + len(self.saved)


def _decision(level, action, reason, score=None):
    # the removed models' outputs are set on purpose, to show they are not written
    return SimpleNamespace(decision_level=level, action=action, reason=reason, anomaly_score=score,
                           predicted_attack_mechanism="SOME_ATTACK", classifier_score=0.97)


def _persist():
    storage = RecordingStorage()
    fn = _from_main("persist_dss_decision_event", {"postgres_storage": storage, "write_key": lane_keys.write_key})
    return fn, storage


def test_a_new_event_stores_no_output_of_the_removed_attack_classifier():
    fn, storage = _persist()
    fn(timestamp=1, decision=_decision("LEVEL_2", "APPROVAL_REQUIRED", REASON), model_domain="600MW")
    fn(timestamp=2, decision=_decision("LEVEL_3", "HUMAN_ONLY", "Persistent anomaly.", score=0.5), model_domain="600MW")
    texts = [s["description"] for s in storage.saved]
    assert texts == [CURRENT, "DSS decision: LEVEL_3; action=HUMAN_ONLY; reason=Persistent anomaly.; anomaly_score=0.5"]
    assert not any("predicted_attack_mechanism" in t or "classifier_score" in t or "SOME_ATTACK" in t or "0.97" in t for t in texts)
    assert [(s["alarm_code"], s["severity"], s["status"], s["event_type"]) for s in storage.saved] == [
        ("DSS_LEVEL_2", "WARNING", "PENDING_REVIEW", "DSS_DECISION"), ("DSS_LEVEL_3", "CRITICAL", "PENDING_REVIEW", "DSS_DECISION")]


def test_the_unchanged_screen_still_reads_a_new_event_the_way_it_read_an_old_one():
    # the two regular expressions of parseDecisionDescription in frontend/src/components/dashboard/Panels.tsx
    def screen(text):
        action = re.search(r"action=([^;]+)", text)
        reason = re.search(r"reason=(.*?); anomaly_score=", text)
        return action.group(1).strip(), reason.group(1).strip()

    assert screen(CURRENT) == screen(LEGACY) == ("APPROVAL_REQUIRED", REASON)


@pytest.mark.parametrize("state, count", [("ANOMALY", 0), ("INSUFFICIENT_HISTORY", 0), ("UNAVAILABLE", 0), ("NORMAL", 0), ("UNAVAILABLE", 3), ("NORMAL", 5)])
def test_what_the_rule_engine_decides_is_what_is_read_back_from_the_stored_event(state, count):
    result = DecisionSupportEngine().evaluate(DecisionInput(anomaly_state=state, persistent_anomaly_count=count))
    fn, storage = _persist()
    event_id = fn(timestamp=1, decision=result, model_domain="600MW")
    if result.decision_level == "LEVEL_1":
        assert event_id is None and storage.saved == []  # nothing is stored for a normal state
        return
    saved = storage.saved[0]
    assert D.structured_decision(saved["alarm_code"], saved["description"]) == {
        "level": result.decision_level, "action": result.action, "reason": result.reason}


def test_the_caller_supplied_reason_of_the_decision_route_is_read_back_whole():
    reason = ("The 600 MW stream has forecasting support, "
              "but no compatible anomaly detector is available.")
    result = DecisionSupportEngine().evaluate(DecisionInput(anomaly_state="UNAVAILABLE", anomaly_unavailable_reason=reason))
    fn, storage = _persist()
    fn(timestamp=1, decision=result, model_domain="600MW")
    assert D.structured_decision(storage.saved[0]["alarm_code"], storage.saved[0]["description"])["reason"] == reason


# --------------------------------------------------------------------------
# the history route
# --------------------------------------------------------------------------

def _row(event_id, ts, code="DSS_LEVEL_2", text=CURRENT):
    return {"event_id": event_id, "timestamp": ts, "source_id": 1, "equipment_id": 3, "event_type": "DSS_DECISION",
            "alarm_code": code, "severity": "WARNING", "status": "PENDING_REVIEW", "description": text}


class FakeStorage:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def get_recent_alarms(self, source_id=None, equipment_id=None, event_type=None, limit=20):
        self.calls.append((source_id, equipment_id, event_type, limit))
        return [dict(r) for r in self.rows][:limit]


def test_every_event_gains_a_decision_and_keeps_every_old_key_unchanged():
    rows = [_row(2, 200, text=LEGACY), _row(1, 100, "DSS_LEVEL_3", "DSS decision: LEVEL_3; action=HUMAN_ONLY; reason=r; anomaly_score=None")]
    events = D.recent_decision_events(FakeStorage(rows))
    assert [e["event_id"] for e in events] == [2, 1]
    for event, row in zip(events, rows):
        assert {k: v for k, v in event.items() if k not in ("model_domain", "decision")} == row  # the stored text is left as it is
        assert event["model_domain"] == "600MW"
    assert [e["decision"] for e in events] == [{"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": REASON},
                                               {"level": "LEVEL_3", "action": "HUMAN_ONLY", "reason": "r"}]


def _route(storage):
    return _from_main("decision_history", {
        "Optional": Optional, "HTTPException": HTTPException, "recent_decision_events": D.recent_decision_events,
        "decision_event_flags": D.decision_event_flags, "plant_contract": P, "postgres_storage": storage})


def test_the_route_returns_the_structured_fields_and_flags_an_event_it_could_not_read(world):
    body = _route(FakeStorage([_row(2, 200, text=LEGACY), _row(1, 100)]))()
    assert set(body) == {"status", "events", "contract"} and all(e["decision"]["action"] == "APPROVAL_REQUIRED" for e in body["events"])
    assert C.validate_stamp(body["contract"]) == [] and D.NOT_PARSED_FLAG not in body["contract"]["quality"]

    odd = _route(FakeStorage([_row(2, 200, text="free text written by hand"), _row(1, 100)]))()
    assert odd["events"][0]["decision"] == {"level": "LEVEL_2", "action": None, "reason": None}
    assert D.NOT_PARSED_FLAG in odd["contract"]["quality"] and odd["contract"]["value_origin"] == "DERIVED"

    empty = _route(FakeStorage([]))()
    assert empty["events"] == [] and "NO_STORED_EVENTS" in empty["contract"]["quality"] and D.NOT_PARSED_FLAG not in empty["contract"]["quality"]


def test_decision_stamp_adds_extra_flags_once_and_keeps_its_own(world):
    quality = P.decision_stamp(has_values=False, flags=["X", "X", "NO_STORED_EVENTS"])["quality"]
    assert quality.count("X") == 1 and quality.count("NO_STORED_EVENTS") == 1
    assert P.decision_stamp()["quality"] == P.decision_stamp(flags=())["quality"]


def test_the_registry_labels_the_new_field_derived():
    route = C.route_lookup()[("GET", "/decision/history")]
    for key in ("events.decision", "events.decision.level", "events.decision.action", "events.decision.reason"):
        assert C.origin_of(route, key) is C.Origin.DERIVED, key
    assert C.origin_of(route, "events.event_id") is C.Origin.CONTEXT and C.origin_of(route, "events.status") is C.Origin.STATUS
