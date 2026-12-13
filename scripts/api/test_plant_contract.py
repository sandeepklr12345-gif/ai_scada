"""Tests for the contract block on the six 600 MW routes (``scripts/api/plant_contract.py``).

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

The routes of ``scripts/api/main.py`` are cut out of its source and run against fakes (no database, no model, no
server). The evaluation report and the model files below are hand-built TEST FIXTURES, not real results.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pandas as pd
import pytest
from fastapi import HTTPException

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import decision_events, lineage, plant_contract as P  # noqa: E402
from scripts.decision_support.decision_engine import DecisionInput  # noqa: E402

MAIN = PROJECT_ROOT / "scripts" / "api" / "main.py"
RUN = "20261119T111310Z-770edf73"
DATA_SHA = "5f03b0d08665bfa6777bdaa09a821c9e7bf8edb213d22783144c39cfe605c9a8"


def _report(skills=(-0.012, -0.073, -0.236), run_id=RUN) -> dict:
    summary = {h: {"variants": {P.FROZEN_VARIANT: {"skill_mean_folds": v}}} for h, v in zip(P.HORIZONS, skills) if v is not None}
    return {"run_id": run_id, "created_utc": "2026-11-19T11:13:10+00:00", "data_sha256": DATA_SHA, "summary": summary}


def _write(path: Path, content: bytes) -> None:
    """Write a file and give it a modified time of its own: the readers cache on (path, time, size)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    stamp = time.time_ns() + 10_000_000 * (1 + _write.count)
    _write.count += 1
    os.utime(path, ns=(stamp, stamp))


_write.count = 0


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A temp reports folder with a fixture evaluation report, fixture model files and a fixture rule engine."""
    reports = tmp_path / "reports"
    _write(reports.joinpath(*P.EVALUATION_REPORT), json.dumps(_report()).encode())
    models = tmp_path / "models"
    for name in P.MODEL_FILES:
        _write(models / name, f"fixture {name}".encode())
    engine = tmp_path / "decision_engine.py"
    _write(engine, b"# fixture rule engine\n")
    monkeypatch.setenv(lineage.REPORTS_ENV, str(reports))
    monkeypatch.setattr(P, "MODEL_DIR", models)
    monkeypatch.setattr(P, "DECISION_ENGINE", engine)
    monkeypatch.setattr(P, "PROJECT_ROOT", tmp_path)
    return SimpleNamespace(reports=reports, models=models, engine=engine, report_path=reports.joinpath(*P.EVALUATION_REPORT))


# --------------------------------------------------------------------------
# MEASURED
# --------------------------------------------------------------------------

def test_measured_block_is_valid_says_replay_and_flags_missing_data_and_bad_quality():
    block = P.measured_stamp(quality_status="GOOD")
    assert C.validate_stamp(block) == [] and block["value_origin"] == "MEASURED" and block["lane"] == "plant_signals"
    assert block["quality"] == ["REPLAYED_NOT_LIVE", "REPLAY_CLOCK_NOT_PLANT_CLOCK"]
    assert "not a plant clock" in block["time_basis"] and block["source_id"] and block["unit_id"]
    assert "NO_DATA" in P.measured_stamp(available=False)["quality"]
    assert "SOURCE_QUALITY_BAD" in P.measured_stamp(quality_status="bad")["quality"]
    assert "SOURCE_QUALITY_STALE__X_" in P.measured_stamp(quality_status="stale (x)")["quality"]
    assert not any(q.startswith("SOURCE_QUALITY") for q in P.measured_stamp(quality_status=None)["quality"])


# --------------------------------------------------------------------------
# DERIVED: forecasts and decisions
# --------------------------------------------------------------------------

def test_forecast_block_names_the_run_and_the_model_files_and_flags_no_skill(world):
    block = P.forecast_stamp()
    assert C.validate_stamp(block) == [] and block["value_origin"] == "DERIVED" and block["run_id"] == RUN
    lin = block["lineage"]
    assert lin["evaluation_data_sha256"] == DATA_SHA and lin["model_card"].endswith("MODEL_CARD_unit1_forecast.md")
    assert lin["model_files_sha256"]["600mw_2min_final.joblib"] == hashlib.sha256(b"fixture 600mw_2min_final.joblib").hexdigest()
    assert set(lin["model_files_sha256"]) == set(P.MODEL_FILES)
    assert lin["skill_vs_persistence_mean_of_folds"] == {"2min": -0.012, "10min": -0.073, "30min": -0.236}
    assert "not the run that produced a value" in lin["run_role"]
    assert block["quality"] == ["TRAINED_AND_EVALUATED_ON_ONE_WEEK", "SKILL_VS_PERSISTENCE_NOT_POSITIVE_2MIN",
                                "SKILL_VS_PERSISTENCE_NOT_POSITIVE_10MIN", "SKILL_VS_PERSISTENCE_NOT_POSITIVE_30MIN"]
    assert "readiness" not in block


def test_skill_flags_follow_the_report_per_horizon(world):
    _write(world.report_path, json.dumps(_report(skills=(0.05, -0.01, None))).encode())
    assert P.forecast_stamp()["quality"] == ["TRAINED_AND_EVALUATED_ON_ONE_WEEK", "SKILL_VS_PERSISTENCE_NOT_POSITIVE_10MIN",
                                             "SKILL_VS_PERSISTENCE_UNKNOWN_30MIN"]
    assert "NO_STORED_PREDICTIONS" in P.forecast_stamp(has_values=False)["quality"]


def test_decision_block_adds_the_rule_engine_and_flags_a_missing_detector(world):
    block = P.decision_stamp(anomaly_state="UNAVAILABLE")
    assert C.validate_stamp(block) == [] and block["run_id"] == RUN
    lin = block["lineage"]
    assert lin["rule_engine_sha256"] == hashlib.sha256(b"# fixture rule engine\n").hexdigest()
    assert lin["rule_engine_file"] == "decision_engine.py" and lin["rules_evaluation_run"] is None
    assert "ANOMALY_STATE_UNAVAILABLE" in block["quality"]
    assert "ANOMALY_STATE_INSUFFICIENT_HISTORY" in P.decision_stamp(anomaly_state="insufficient_history")["quality"]
    assert not any(q.startswith("ANOMALY_STATE") for q in P.decision_stamp(anomaly_state="NORMAL")["quality"])
    assert not any(q.startswith("ANOMALY_STATE") for q in P.decision_stamp()["quality"])
    assert "NO_STORED_EVENTS" in P.decision_stamp(has_values=False)["quality"]


@pytest.mark.parametrize("make", [P.forecast_stamp, P.decision_stamp])
def test_a_derived_block_is_refused_when_the_run_cannot_be_found_and_no_path_leaks(world, make):
    world.report_path.unlink()
    for content in (None, b"{ not json", json.dumps([1, 2]).encode(), json.dumps({"created_utc": "x"}).encode(),
                    json.dumps({"run_id": 12}).encode()):
        if content is not None:
            _write(world.report_path, content)
        with pytest.raises(HTTPException) as error:
            make()
        assert error.value.status_code == 500 and str(world.reports) not in error.value.detail and "run id" in error.value.detail


def test_stamps_follow_edits_to_the_report_and_the_model_files(world):
    assert P.forecast_stamp()["run_id"] == RUN
    other = "20261201T000000Z-aaaaaaaa"
    _write(world.report_path, json.dumps(_report(run_id=other)).encode())
    assert P.forecast_stamp()["run_id"] == other
    before = P.file_sha256(world.models / P.MODEL_FILES[0])
    _write(world.models / P.MODEL_FILES[0], b"changed")
    assert P.file_sha256(world.models / P.MODEL_FILES[0]) not in (None, before)
    assert P.file_sha256(world.models / "missing.joblib") is None


def test_the_real_evaluation_report_gives_valid_blocks_when_it_is_present():
    path = lineage.reports_dir().joinpath(*P.EVALUATION_REPORT)
    if not path.is_file():
        pytest.skip("the forecast evaluation report is not present")
    run_id = json.loads(path.read_text(encoding="utf-8"))["run_id"]
    for block in (P.forecast_stamp(), P.decision_stamp(anomaly_state="UNAVAILABLE")):
        assert C.validate_stamp(block) == [] and block["run_id"] == run_id
    assert set(P.forecast_stamp()["lineage"]["skill_vs_persistence_mean_of_folds"]) == set(P.HORIZONS)


# --------------------------------------------------------------------------
# the six routes of main.py, cut out and run against fakes
# --------------------------------------------------------------------------

def _from_main(name: str, namespace: dict):
    node = next(n for n in ast.walk(ast.parse(MAIN.read_text(encoding="utf-8"))) if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), str(MAIN), "exec"), namespace)
    return namespace[name]


class FakeStorage:
    def __init__(self, measurement=None, predictions=None, events=None):
        self.measurement, self.predictions, self.events = measurement, predictions or [], events or []

    def get_latest_measurement(self, **_):
        return self.measurement

    def get_latest_predictions(self, **_):
        return self.predictions


def test_runtime_latest_keeps_its_keys_and_adds_a_measured_block(world):
    row = {"measurement_id": 1, "timestamp": "t", "source_id": 1, "equipment_id": 3, "parameter_id": 1, "value": 500.0, "quality_status": "GOOD"}
    fn = _from_main("runtime_latest", {"postgres_storage": FakeStorage(measurement=row), "plant_contract": P})
    body = fn()
    assert set(body) == {"status", "measurement", "contract"} and body["measurement"] == row
    assert C.validate_stamp(body["contract"]) == [] and body["contract"]["value_origin"] == "MEASURED" and "NO_DATA" not in body["contract"]["quality"]
    empty = _from_main("runtime_latest", {"postgres_storage": FakeStorage(), "plant_contract": P})()
    assert empty["measurement"] is None and "NO_DATA" in empty["contract"]["quality"]
    bad = _from_main("runtime_latest", {"postgres_storage": FakeStorage(measurement={**row, "quality_status": "BAD"}), "plant_contract": P})()
    assert "SOURCE_QUALITY_BAD" in bad["contract"]["quality"]


def test_runtime_raw_keeps_the_snapshot_keys_and_adds_a_measured_block(world):
    snap = {"available": True, "source": "600MW_HISTORICAL_REPLAY", "timestamp": "t", "step": 3, "feature_count": 71, "features": {"a": 1.0}}
    body = _from_main("runtime_raw", {"read_latest_600mw_raw_snapshot": lambda: dict(snap), "plant_contract": P})()
    assert set(body) == {"status", *snap, "contract"} and body["features"] == snap["features"]
    assert body["contract"]["value_origin"] == "MEASURED" and "NO_DATA" not in body["contract"]["quality"]
    gone = _from_main("runtime_raw", {"read_latest_600mw_raw_snapshot": lambda: {**snap, "available": False, "features": {}}, "plant_contract": P})()
    assert "NO_DATA" in gone["contract"]["quality"]


def test_predictions_and_history_keep_their_keys_and_add_a_derived_block(world):
    pred = [{"prediction_id": 1, "timestamp": "t", "predicted_value": 500.0, "prediction_horizon_minutes": 2}]
    body = _from_main("predictions_latest", {"postgres_storage": FakeStorage(predictions=pred), "plant_contract": P})()
    assert set(body) == {"status", "predictions", "contract"} and body["predictions"] == pred
    assert body["contract"]["value_origin"] == "DERIVED" and body["contract"]["run_id"] == RUN
    assert "NO_STORED_PREDICTIONS" in _from_main("predictions_latest", {"postgres_storage": FakeStorage(), "plant_contract": P})()["contract"]["quality"]

    events = [{"event_id": 1, "model_domain": "600MW", "decision": {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": "r"}}]
    ns = {"Optional": Optional, "HTTPException": HTTPException, "recent_decision_events": lambda storage, domain=None: list(events),
          "decision_event_flags": decision_events.decision_event_flags, "postgres_storage": None, "plant_contract": P}
    history = _from_main("decision_history", ns)()
    assert set(history) == {"status", "events", "contract"} and history["events"] == events
    assert history["contract"]["run_id"] == RUN and "NO_STORED_EVENTS" not in history["contract"]["quality"]
    events.clear()
    assert "NO_STORED_EVENTS" in _from_main("decision_history", ns)()["contract"]["quality"]


def test_forecast_route_keeps_its_keys_and_adds_a_derived_block(world):
    engine = SimpleNamespace(predict_dict=lambda data: {"power_2min": 500.0})
    body = _from_main("forecast", {"pd": pd, "forecasting_engine": engine, "plant_contract": P})(SimpleNamespace(features={"a": 1}))
    assert set(body) == {"status", "forecast", "contract"} and body["forecast"] == {"power_2min": 500.0}
    assert body["contract"]["value_origin"] == "DERIVED" and C.validate_stamp(body["contract"]) == []


class FakeDecisionEngine:
    def evaluate(self, decision_input):
        return SimpleNamespace(decision_level="LEVEL_1", action="a", reason="r", predicted_attack_mechanism=None,
                               classifier_score=None, anomaly_score=None)


def _decision_fn(saved: list):
    def persist(**kwargs):
        saved.append(kwargs)
        return 7

    from scripts.decision_support.decision_engine import assess_power
    ns = {"assess_power": assess_power, "pd": pd, "HTTPException": HTTPException, "DecisionInput": DecisionInput, "decision_engine": FakeDecisionEngine(),
          "forecasting_engine": SimpleNamespace(features=["a", "b"], predict_dict=lambda data: {"power_2min": 500.0, "power_10min": 501.0, "power_30min": 502.0}),
          "persist_dss_decision_event": persist, "plant_contract": P}
    return _from_main("decision", ns)


def test_decision_route_adds_a_derived_block_that_says_the_detector_is_unavailable(world):
    saved: list = []
    request = SimpleNamespace(features={"a": 1, "b": 2}, persistent_anomaly_count=0)
    body = _decision_fn(saved)(request)
    assert {"status", "model_domain", "forecast", "decision", "contract"} == set(body) and body["decision"]["decision_event_id"] == 7
    assert body["contract"]["value_origin"] == "DERIVED" and body["contract"]["run_id"] == RUN
    assert "ANOMALY_STATE_UNAVAILABLE" in body["contract"]["quality"] and len(saved) == 1


def test_no_decision_record_is_stored_when_the_run_behind_it_cannot_be_found(world):
    world.report_path.unlink()
    saved: list = []
    with pytest.raises(HTTPException) as error:
        _decision_fn(saved)(SimpleNamespace(features={"a": 1, "b": 2}, persistent_anomaly_count=0))
    assert error.value.status_code == 500 and saved == []


def test_an_unsupported_feature_set_is_still_refused_with_422_before_any_contract_work(world):
    world.report_path.unlink()
    saved: list = []
    with pytest.raises(HTTPException) as error:
        _decision_fn(saved)(SimpleNamespace(features={"a": 1}, persistent_anomaly_count=0))
    assert error.value.status_code == 422 and saved == []


def test_the_six_routes_are_registered_with_a_contract_field():
    routes = C.route_lookup()
    for key in (("GET", "/runtime/latest"), ("GET", "/runtime/raw"), ("GET", "/predictions/latest"),
                ("GET", "/decision/history"), ("POST", "/forecast"), ("POST", "/decision")):
        assert routes[key].fields["contract"] is C.Origin.CONTEXT, key
