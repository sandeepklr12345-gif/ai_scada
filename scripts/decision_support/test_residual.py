"""Replay detector and advisory-only API checks. Never connect to a production database."""
import math

import pytest
from psycopg2 import OperationalError

from scripts.decision_support.decision_engine import (
    POWER, DecisionInput, DecisionSupportEngine, assess_power,
)


def readings(current=500, prior=500, earlier=500):
    return {POWER: current, POWER + "_lag_1": prior, POWER + "_lag_2": earlier, POWER + "_lag_5": 500}


@pytest.mark.parametrize("values,count,level", [
    ((500, 500, 500), 0, "LEVEL_1"),
    ((540, 500, 500), 1, "LEVEL_2"),
    ((540, 500, 540), 1, "LEVEL_2"),
    ((540, 540, 500), 2, "LEVEL_2"),
    ((460, 460, 460), 3, "LEVEL_3"),
    ((502, 540, 540), 0, "LEVEL_1"),
])
def test_tail_only_and_no_state_across_retries(values, count, level):
    sample = readings(*values)
    result = assess_power(sample)
    assert result == assess_power(sample)
    assert result.consecutive == count
    decision = DecisionSupportEngine().evaluate(DecisionInput(
        anomaly_state=result.state, persistent_anomaly_count=result.consecutive, anomaly_score=result.score,
    ))
    assert decision.decision_level == level
    assert result.score == pytest.approx(abs(values[0] - 500) / 11.68)


def test_missing_or_invalid_history_is_never_normal():
    assert assess_power({}).state == "UNAVAILABLE"
    assert assess_power({POWER: 1}).state == "INSUFFICIENT_HISTORY"
    for value in [math.inf, -math.inf, math.nan, None]:
        assert assess_power(readings(value)).state == "UNAVAILABLE"


def test_api_runs_frozen_models_and_rules_when_optional_store_is_down(monkeypatch):
    from scripts.api import main

    def offline(**kwargs):
        raise OperationalError("offline")

    monkeypatch.setattr(main.postgres_storage, "save_alarm", offline)
    for count, level in [(0, "LEVEL_1"), (1, "LEVEL_2"), (3, "LEVEL_3")]:
        features = dict.fromkeys(main.forecasting_engine.features, 0.0)
        features.update(readings(*([540] * count)))
        body = main.decision(main.DecisionRequest(features=features))
        assert body["decision"]["decision_level"] == level
        assert body["decision"]["observed_anomaly_count"] == count
        assert body["decision"]["decision_event_id"] is None
        assert ("DECISION_EVENT_NOT_STORED" in body["contract"]["quality"]) == bool(count)
        assert body["contract"]["lineage"]["rules_evaluation_run"] is None
        assert set(body["forecast"]) >= {"power_2min", "power_10min", "power_30min"}


def test_research_lock_protects_replay_decisions(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from scripts.api import main, research_lock

    lock = research_lock.Lock(tmp_path / "test.json", iterations=1000)
    lock.set_passcode("test-only")
    monkeypatch.setattr(research_lock._Wiring, "lock", lock)
    features = dict.fromkeys(main.forecasting_engine.features, 0.0)
    features.update(readings())
    with TestClient(main.app) as client:
        assert client.post("/decision", json={"features": features}).status_code == 401
        token = client.post("/research/session", json={"passcode": "test-only"}).json()["token"]
        client.headers["X-Research-Token"] = token
        response = client.post("/decision", json={"features": features})
        assert response.status_code == 200
        assert response.json()["decision"]["decision_level"] == "LEVEL_1"
        client.post("/research/session/end")
        assert client.post("/decision", json={"features": features}).status_code == 401
