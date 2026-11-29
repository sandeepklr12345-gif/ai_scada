"""Tests for the lane keys and the per-key decision history. The second domain here ("SECOND") is a test fixture, not a configured domain.

The code in ``scripts/api/main.py`` is exercised without importing it (it needs GPU libraries): the two functions
that use the lane keys are cut out of its source and run against fakes. Run from the repository root:
    python -X utf8 -m pytest scripts/api -q
"""

from __future__ import annotations

import ast
import json
import logging
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest
from fastapi import HTTPException

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import decision_events, lane_keys  # noqa: E402

MAIN = PROJECT_ROOT / "scripts" / "api" / "main.py"
REPO_CONFIG = PROJECT_ROOT / "config" / "lane_keys.json"


def _doc(second_equipment=None, **overrides):
    doc = {"version": 1, "model_domains": {
        "600MW": {"lane": "plant_signals", "source_id": 1, "equipment_id": 3},
        "SECOND": {"lane": "security", "source_id": 2, "equipment_id": second_equipment}}}
    doc.update(overrides)
    return doc


@pytest.fixture()
def config(tmp_path, monkeypatch):
    """Write a lane-keys file and point the module at it; call the returned function again to change it."""
    path = tmp_path / "lane_keys.json"
    monkeypatch.setenv(lane_keys.CONFIG_ENV, str(path))

    stamp = [time.time_ns()]

    def write(doc):
        path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
        # The loader caches on (modified time, size). File times tick coarsely, so two writes of the same size can
        # share a time and the second would be served from the cache; give every write its own time.
        stamp[0] += 10_000_000
        os.utime(path, ns=(stamp[0], stamp[0]))
        return path
    write(_doc())
    write.path = path
    return write


# --------------------------------------------------------------------------
# lane_keys
# --------------------------------------------------------------------------

def test_the_repository_config_is_valid_and_has_the_expected_shape():
    keys = lane_keys.parse(json.loads(REPO_CONFIG.read_text(encoding="utf-8")))
    by = {k.domain: k for k in keys}
    assert set(by) == {"600MW"}
    assert (by["600MW"].lane, by["600MW"].source_id, by["600MW"].equipment_id) == ("plant_signals", 1, 3)


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d.update(version=2), "version 1"),
    (lambda d: d.update(model_domains={}), "non-empty"),
    (lambda d: d["model_domains"]["600MW"].update(lane="plant"), "lane must be one of"),
    (lambda d: d["model_domains"]["600MW"].update(source_id=True), "source_id"),
    (lambda d: d["model_domains"]["600MW"].update(source_id=0), "source_id"),
    (lambda d: d["model_domains"]["600MW"].update(equipment_id=-1), "equipment_id"),
    (lambda d: d["model_domains"]["600MW"].update(equipment_id="3"), "equipment_id"),
    (lambda d: d["model_domains"]["SECOND"].update(source_id=1), "share source_id"),
])
def test_parse_rejects_every_broken_rule(mutate, message):
    doc = _doc()
    mutate(doc)
    with pytest.raises(ValueError, match=message):
        lane_keys.parse(doc)


def test_load_key_for_write_key_and_lane_of(config, caplog):
    keys = lane_keys.load()
    assert keys["600MW"].configured and not keys["SECOND"].configured
    assert lane_keys.key_for("600MW").equipment_id == 3
    with pytest.raises(lane_keys.LaneKeyNotConfigured):
        lane_keys.key_for("SECOND")
    with pytest.raises(KeyError):
        lane_keys.key_for("OUTAGE")
    with caplog.at_level(logging.WARNING, logger=lane_keys.log.name):
        assert lane_keys.write_key("SECOND") is None
    assert "decision not stored" in caplog.text
    assert lane_keys.write_key("600MW").source_id == 1
    assert lane_keys.lane_of(1, 3) == "plant_signals" and lane_keys.lane_of(2, 3) is None and lane_keys.lane_of(1, 9) is None


def test_config_edits_are_picked_up_and_a_broken_file_is_refused(config):
    assert lane_keys.lane_of(2, 11) is None
    config(_doc(second_equipment=11))
    assert lane_keys.lane_of(2, 11) == "security" and lane_keys.write_key("SECOND").equipment_id == 11
    config(_doc(second_equipment=11, version=9))
    with pytest.raises(ValueError):
        lane_keys.load()


# --------------------------------------------------------------------------
# per-key decision history
# --------------------------------------------------------------------------

class FakeStorage:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def get_recent_alarms(self, source_id=None, equipment_id=None, event_type=None, limit=20):
        self.calls.append((source_id, equipment_id, event_type, limit))
        return [dict(r) for r in self.rows.get((source_id, equipment_id), [])][:limit]


def _event(event_id, ts, source, equipment):
    return {"event_id": event_id, "timestamp": ts, "source_id": source, "equipment_id": equipment, "event_type": "DSS_DECISION",
            "alarm_code": "DSS_LEVEL_2", "severity": "WARNING", "status": "PENDING_REVIEW", "description": "d"}


def test_history_queries_one_key_at_a_time_labels_each_event_and_sorts_newest_first(config):
    config(_doc(second_equipment=11))
    storage = FakeStorage({(1, 3): [_event(5, 100, 1, 3), _event(2, 90, 1, 3)],
                           (2, 11): [_event(7, 100, 2, 11), _event(6, 95, 2, 11)]})
    events = decision_events.recent_decision_events(storage)
    assert [(e["event_id"], e["model_domain"]) for e in events] == [(7, "SECOND"), (5, "600MW"), (6, "SECOND"), (2, "600MW")]
    assert sorted(storage.calls) == [(1, 3, "DSS_DECISION", 20), (2, 11, "DSS_DECISION", 20)]
    assert all(e["model_domain"] == ("600MW" if e["source_id"] == 1 else "SECOND") for e in events)
    assert len(decision_events.recent_decision_events(storage, limit=3)) == 3


def test_history_filters_by_domain_skips_an_unconfigured_domain_and_rejects_an_unknown_one(config):
    storage = FakeStorage({(1, 3): [_event(1, 1, 1, 3)]})
    assert [e["model_domain"] for e in decision_events.recent_decision_events(storage)] == ["600MW"]
    assert storage.calls == [(1, 3, "DSS_DECISION", 20)]
    assert decision_events.recent_decision_events(storage, "SECOND") == [] and len(storage.calls) == 1
    with pytest.raises(KeyError):
        decision_events.recent_decision_events(storage, "OUTAGE")


# --------------------------------------------------------------------------
# the real functions of main.py, cut out and run against fakes
# --------------------------------------------------------------------------

def _function_from_main(name, namespace):
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    module = ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[]))
    exec(compile(module, str(MAIN), "exec"), namespace)
    return namespace[name]


class RecordingStorage(FakeStorage):
    def __init__(self, rows=None):
        super().__init__(rows or {})
        self.saved = []

    def save_alarm(self, **kwargs):
        self.saved.append(kwargs)
        return 100 + len(self.saved)


def _decision(level):
    return SimpleNamespace(decision_level=level, action="a", reason="r", anomaly_score=None,
                           predicted_attack_mechanism=None, classifier_score=None)


@pytest.fixture()
def persist(config):
    storage = RecordingStorage()
    fn = _function_from_main("persist_dss_decision_event", {"postgres_storage": storage, "write_key": lane_keys.write_key})
    return fn, storage


def test_persist_files_each_domain_under_its_own_key(persist, config):
    fn, storage = persist
    config(_doc(second_equipment=11))
    assert fn(timestamp=1, decision=_decision("LEVEL_2"), model_domain="600MW") == 101
    assert fn(timestamp=2, decision=_decision("LEVEL_3"), model_domain="SECOND") == 102
    assert [(s["source_id"], s["equipment_id"], s["severity"]) for s in storage.saved] == [(1, 3, "WARNING"), (2, 11, "CRITICAL")]
    assert all(s["event_type"] == "DSS_DECISION" and s["status"] == "PENDING_REVIEW" for s in storage.saved)


def test_persist_stores_nothing_for_level_1_or_for_an_unconfigured_domain_and_never_falls_back(persist):
    fn, storage = persist
    assert fn(timestamp=1, decision=_decision("LEVEL_1"), model_domain="600MW") is None
    assert fn(timestamp=2, decision=_decision("LEVEL_2"), model_domain="SECOND") is None
    assert storage.saved == []
    with pytest.raises(KeyError):
        fn(timestamp=3, decision=_decision("LEVEL_2"), model_domain="NOT_A_DOMAIN")
    with pytest.raises(ValueError):
        fn(timestamp=4, decision=_decision("LEVEL_9"), model_domain="600MW")


def test_history_route_reads_through_the_lane_keys_and_rejects_an_unknown_domain(config):
    config(_doc(second_equipment=11))
    storage = FakeStorage({(1, 3): [_event(1, 1, 1, 3)], (2, 11): [_event(2, 2, 2, 11)]})
    fn = _function_from_main("decision_history", {"Optional": Optional, "HTTPException": HTTPException,
                                                  "recent_decision_events": decision_events.recent_decision_events,
                                                  "decision_event_flags": decision_events.decision_event_flags,
                                                  "plant_contract": SimpleNamespace(decision_stamp=lambda **_: {"faked": True}),
                                                  "postgres_storage": storage})
    body = fn()
    assert body["status"] == "success" and [e["model_domain"] for e in body["events"]] == ["SECOND", "600MW"]
    assert [e["model_domain"] for e in fn(model_domain="600MW")["events"]] == ["600MW"]
    with pytest.raises(HTTPException) as error:
        fn(model_domain="nope")
    assert error.value.status_code == 422
