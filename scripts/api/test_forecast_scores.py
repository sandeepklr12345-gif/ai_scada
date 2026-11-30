"""Tests for ``GET /runtime/forecast-scores`` (``scripts/api/forecast_scores.py`` and the route in ``main.py``).

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

No database, model or server is used: the storage object is the fake of ``test_series.py``, which follows the real
queries, and the evaluation report behind the contract block is the hand-built TEST FIXTURE ``world``.

In ``run_rows`` the power rises 1 MW per two-minute step and each forecast is the true value plus ``h/100``, so at every
scored moment the forecast misses by ``h/100`` and persistence (the value ``h`` minutes earlier) by ``h/2``.
"""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import forecast_scores as S  # noqa: E402
from scripts.api import plant_contract as P  # noqa: E402
from scripts.api import series  # noqa: E402
from scripts.api.test_plant_contract import RUN, _from_main, world  # noqa: E402,F401
from scripts.api.test_series import T0, FakeStorage, run_rows  # noqa: E402

HORIZONS = series.HORIZONS_MINUTES


def by_horizon(scores):
    return {entry["horizon_minutes"]: entry for entry in scores}


# --------------------------------------------------------------------------
# scoring
# --------------------------------------------------------------------------

def test_forecast_and_persistence_are_scored_on_the_same_moments():
    _, scores = S.read(FakeStorage(*run_rows(T0, 100, 1, 1)), 60)
    got = by_horizon(scores)
    for h in HORIZONS:
        entry = got[h]
        # persistence needs the value h minutes earlier, inside the window: the first h/2 points have none
        assert entry["n_pairs"] == 60 - h // 2
        assert entry["forecast"] == pytest.approx({"mae": h / 100, "rmse": h / 100, "bias": -h / 100})
        assert entry["persistence"] == pytest.approx({"mae": h / 2, "rmse": h / 2, "bias": h / 2})
        assert entry["rmse_skill"] == pytest.approx(1 - (h / 100) / (h / 2))
        assert entry["comparison"] == S.LOWER
    assert S.flags(scores) == []


def test_a_forecast_worse_than_persistence_is_reported_as_such():
    ms, ps = run_rows(T0, 100, 1, 1)
    for p in ps:  # now each forecast misses by h instead of h/100
        p["predicted_value"] += p["prediction_horizon_minutes"] - p["prediction_horizon_minutes"] / 100
    _, scores = S.read(FakeStorage(ms, ps), 60)
    for h, entry in by_horizon(scores).items():
        assert entry["forecast"]["rmse"] == pytest.approx(h) and entry["persistence"]["rmse"] == pytest.approx(h / 2)
        assert entry["rmse_skill"] == pytest.approx(-1.0) and entry["comparison"] == S.NOT_LOWER
    assert S.flags(scores) == [f"STORED_FORECASTS_NOT_BETTER_THAN_PERSISTENCE_{h}MIN" for h in HORIZONS]


def test_below_the_minimum_no_comparison_is_stated():
    _, scores = S.read(FakeStorage(*run_rows(T0, 100, 1, 1)), 40)
    got = by_horizon(scores)
    assert [got[h]["n_pairs"] for h in HORIZONS] == [39, 35, 25]
    assert got[2]["comparison"] == S.LOWER and got[10]["comparison"] == S.LOWER
    assert got[30] == {"horizon_minutes": 30, "n_pairs": 25, "forecast": None, "persistence": None,
                       "rmse_skill": None, "comparison": S.TOO_FEW}
    assert S.flags(scores) == ["TOO_FEW_SCORED_PAIRS_30MIN"]


def test_moments_without_a_stored_forecast_are_left_out_of_both_scores():
    ms, ps = run_rows(T0, 100, 1, 1)
    gone = {T0 + timedelta(minutes=2 * i) for i in range(60, 70)}  # ten issue times lost
    ps = [p for p in ps if p["timestamp"] not in gone]
    _, scores = S.read(FakeStorage(ms, ps), 60)
    got = by_horizon(scores)
    assert got[2]["n_pairs"] == 59 - 10 and got[2]["persistence"]["rmse"] == pytest.approx(1.0)


def test_the_window_stops_at_a_replay_restart_so_persistence_never_reaches_into_an_older_replay():
    first, _ = run_rows(T0, 50, 1, 1, value=lambda i: 9000.0)  # an older replay with wild values and no forecasts
    second = run_rows(T0 + timedelta(days=30), 50, 100, 1)
    window, scores = S.read(FakeStorage(first + second[0], second[1]), 100)
    assert window.window["earlier_rows_left_out"] == 50 and "WINDOW_CUT_AT_REPLAY_RESTART" in window.flags
    for entry in scores:
        assert entry["persistence"]["rmse"] == pytest.approx(entry["horizon_minutes"] / 2)


def test_flat_power_gives_no_skill_rather_than_a_division_by_zero():
    ms, ps = run_rows(T0, 100, 1, 1, value=lambda i: 500.0)
    entry = by_horizon(S.read(FakeStorage(ms, ps), 60)[1])[2]
    assert entry["persistence"]["rmse"] == 0 and entry["rmse_skill"] is None and entry["comparison"] == S.NOT_LOWER


def test_an_empty_database_scores_nothing():
    _, scores = S.read(FakeStorage(), 60)
    assert all(e["n_pairs"] == 0 and e["comparison"] == S.TOO_FEW for e in scores)


# --------------------------------------------------------------------------
# the route of main.py, cut out and run against the fake
# --------------------------------------------------------------------------

def _route(storage):
    return _from_main("runtime_forecast_scores", {"forecast_scores_view": S, "postgres_storage": storage,
                                                  "plant_contract": P, "HTTPException": HTTPException})


def test_the_route_returns_the_scores_with_a_derived_block(world):
    fn = _route(FakeStorage(*run_rows(T0, 800, 1, 1)))
    body = fn()
    assert set(body) == {"status", "tag", "unit", "min_pairs", "scores", "window", "reading", "contract"}
    assert body["window"]["requested_last"] == S.DEFAULT_LAST == series.MAX_LAST
    assert body["min_pairs"] == S.MIN_PAIRS and body["unit"] == "MW" and "Descriptive only" in body["reading"]
    assert [e["horizon_minutes"] for e in body["scores"]] == list(HORIZONS)
    json.dumps(jsonable_encoder(body), allow_nan=False)
    block = body["contract"]
    assert C.validate_stamp(block) == [] and block["value_origin"] == "DERIVED" and block["run_id"] == RUN
    assert block["lineage"]["measured_values"]["value_origin"] == "MEASURED"


def test_the_route_block_carries_the_score_flags(world):
    body = _route(FakeStorage(*run_rows(T0, 100, 1, 1)))(last=40)
    assert "TOO_FEW_SCORED_PAIRS_30MIN" in body["contract"]["quality"]


def test_bad_windows_are_422_and_nothing_is_read(world):
    storage = FakeStorage(*run_rows(T0, 5, 1, 1))
    for last in (0, series.MAX_LAST + 1):
        with pytest.raises(HTTPException) as error:
            _route(storage)(last=last)
        assert error.value.status_code == 422
    assert storage.calls == []


def test_the_route_is_registered_in_the_plant_lane_with_an_origin_for_every_field(world):
    route = C.route_lookup()[("GET", "/runtime/forecast-scores")]
    assert route.lanes == (C.Lane.PLANT,) and route.writes == () and route.module == "main"
    body = _route(FakeStorage(*run_rows(T0, 100, 1, 1)))(last=60)
    for key in body:
        assert C.origin_of(route, key) is not None, key
    for key in body["scores"][0]:
        assert C.origin_of(route, f"scores.{key}") is not None, key
    assert C.origin_of(route, "scores.forecast") is C.Origin.DERIVED
    assert C.origin_of(route, "scores.n_pairs") is C.Origin.CONTEXT
