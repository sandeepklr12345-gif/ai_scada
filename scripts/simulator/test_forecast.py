"""AI layer 1 (forecasting) and how layer 3 (decision support) reads it. No trained model is needed: a fixed stand-in is used."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.simulator import forecast as F  # noqa: E402
from scripts.simulator import service as S  # noqa: E402
from scripts.simulator.advice import Advisor, Oracle  # noqa: E402
from scripts.simulator.engine import Engine  # noqa: E402
from scripts.simulator.store import Store  # noqa: E402


class Shift:
    """Predicts the tag's current value plus a fixed change (the first inputs are the current readings)."""

    def __init__(self, tag: str, change: float) -> None:
        self.at, self.change = F.FEATURES.index(tag), change

    def predict(self, x: np.ndarray) -> np.ndarray:
        return x[:, self.at] + self.change


def stand_in(change: float = 0.0, passed: bool = True) -> F.Forecaster:
    f = F.Forecaster(None)
    f.missing = None
    keys = [F.key(t, m) for t in F.TARGETS for m in F.HORIZONS]
    f.bundle = {"columns": F.COLS, "features": F.FEATURES, "models": {k: Shift(k.split("@")[0], change) for k in keys}, "interval": {k: {"ai": [-1.0, 1.0], "persistence": [-2.0, 2.0]} for k in keys}}
    f.verdicts = {k: "PASSED" if passed else "FAILED" for k in keys}
    return f


def feed(f: F.Forecaster, e: Engine, samples: int) -> None:
    for _ in range(samples):
        e.step(F.SAMPLE_S)
        f.add(e.clock_s, dict(zip(F.COLS, F.record(e))), True)


def forecast_once(f: F.Forecaster) -> bool:
    job = f.take()
    if job is None:
        return False
    f.put(job, f.compute(job))
    return True


def test_the_live_inputs_equal_the_training_inputs():
    samples, first, *_ = F.episode(7, {**F.load_protocol()["data"], "episode_hours": 1})
    x, now, _ = F.episode_rows(samples, first)
    for row, origin in enumerate(range(F.WINDOW - 1, len(samples), F.STEP)):
        window = samples[origin - F.WINDOW + 1:origin + 1].astype(float)
        assert np.allclose(F.features(window, first + origin * F.SAMPLE_S), x[row])
        assert np.allclose(window[-F.STEP:].mean(0)[[F.COLS.index(t) for t in F.TARGETS]], now[row])


def test_without_a_model_nothing_is_forecast_and_the_screen_says_why():
    f, e = F.Forecaster(None), Engine(seed=3)
    feed(f, e, F.WINDOW)
    assert f.take() is None and f.status() == "no model is connected" and all(t["forecasts"] == [] for t in f.view()["tags"])


def test_a_forecast_waits_for_twenty_two_minutes_of_running_and_a_stop_breaks_the_window():
    f, e = stand_in(), Engine(seed=3)
    feed(f, e, F.WINDOW - 1)
    assert not forecast_once(f) and f.status().startswith("waiting")
    feed(f, e, 1)
    assert forecast_once(f) and f.status() == "ready"
    f.add(e.clock_s + 10, dict(zip(F.COLS, F.record(e))), False)
    assert f.latest is None and not f.pending and f.take() is None


def test_one_forecast_every_two_minutes_and_each_is_scored_when_its_time_comes():
    f, e = stand_in(change=0.0), Engine(seed=3)
    feed(f, e, F.WINDOW)
    assert forecast_once(f) and not forecast_once(f)  # the next origin is 2 minutes later
    feed(f, e, F.STEP)
    live = {x["minutes"]: x for x in next(t for t in f.view()["tags"] if t["id"] == "power")["live"]}
    assert live[2]["n"] == 1 and live[10]["n"] == 0
    assert abs(live[2]["mae_ai"] - live[2]["mae_persistence"]) < 1e-9  # a zero change is persistence


def test_the_screen_shows_persistence_where_the_ai_failed_its_test():
    f, e = stand_in(change=5.0, passed=False), Engine(seed=3)
    feed(f, e, F.WINDOW)
    forecast_once(f)
    power = next(t for t in f.view()["tags"] if t["id"] == "power")
    assert all(x["source"] == "PERSISTENCE" and abs(x["point"] - power["now"]) < 1e-3 for x in power["forecasts"])


def test_decision_support_warns_once_when_a_passed_forecast_crosses_an_alarm_limit():
    notes = []
    e = Engine(seed=3, on_event=notes.append)
    f, advisor = stand_in(change=20.0), Advisor(Oracle(None))  # +20 °C takes steam temperature past its 550 °C alarm
    feed(f, e, F.WINDOW)
    for _ in range(2):
        forecast_once(f)
        advisor.forecast(e, f)
        feed(f, e, F.STEP)
    assert any(w["id"] == "steam_temperature_high" and w["minutes"] == 2 for w in advisor.warnings)
    assert sum("forecast warning: Steam temperature high" in n["text"] for n in notes) == 1
    f.bundle["models"] = {k: Shift(k.split("@")[0], 0.0) for k in f.bundle["models"]}
    forecast_once(f)
    advisor.forecast(e, f)
    assert advisor.warnings == [] and any("forecast warning ended" in n["text"] for n in notes)


def test_no_warning_from_a_forecast_that_failed_its_test():
    e = Engine(seed=3)
    f, advisor = stand_in(change=20.0, passed=False), Advisor(Oracle(None))
    feed(f, e, F.WINDOW)
    forecast_once(f)
    advisor.forecast(e, f)
    assert advisor.warnings == []


def test_the_service_shows_the_layers_and_the_forecast():
    runner = S.Runner(Store(":memory:"), forecaster=stand_in())
    app = S.create_app(lambda: runner, run=False)
    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        runner.advance(F.WINDOW * F.SAMPLE_S)
        assert runner.read_forecast()
        body = client.get("/sim/forecast").json()
        assert body["layer"] == 1 and body["status"] == "ready" and len(body["tags"]) == len(F.TARGETS)
        assert all(len(t["forecasts"]) == len(F.HORIZONS) for t in body["tags"])
        layers = client.get("/sim/ai").json()["layers"]
        assert [x["layer"] for x in layers] == [0, 1, 2, 3] and layers[3]["reads"] == "layers 1 and 2"
