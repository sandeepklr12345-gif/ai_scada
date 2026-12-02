"""Tests for ``validation.py`` and ``GET /sim/validation``: every AI output of the simulated plant checked against what
the plant then did. No port, model or real database: the store is in-memory SQLite and the models are stand-ins.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.simulator import service as S  # noqa: E402
from scripts.simulator import validation as V  # noqa: E402
from scripts.simulator.advice import CONFIRM  # noqa: E402
from scripts.simulator.engine import Engine  # noqa: E402
from scripts.simulator.forecast import HORIZONS, TARGETS, Forecaster  # noqa: E402
from scripts.simulator.store import Store  # noqa: E402
from scripts.simulator.test_simulator import Said, cmd, roster  # noqa: E402

ALARMS = [{"id": "hot", "tag": "steam_temperature", "op": ">", "limit": 550.0}, {"id": "low", "tag": "oxygen", "op": "<", "limit": 2.2},
          {"id": "not_forecast", "tag": "turbine_vibration", "op": ">", "limit": 7.1}]


def drained(tracker, table):
    return [row for t, row in tracker.drain() if t == table]


# --------------------------------------------------------------------------
# forecasts
# --------------------------------------------------------------------------

def test_forecasts_are_stored_when_scored_and_summed_per_value_and_horizon():
    store = Store(":memory:")
    t = V.Tracker(ALARMS)
    for i in range(40):  # the AI misses by 1, persistence by 3; the truth is inside the interval three times in four
        f = {"ai": 101.0, "ai_low": 99.0 if i % 4 else 101.5, "ai_high": 102.0, "persistence": 97.0}
        t.forecast(120.0 * i, "power", 10, f, 100.0)
    store.add_checks(t.drain())
    got = {(s["tag"], s["minutes"]): s for s in V.forecast_scores(store.forecast_sums())}
    assert len(got) == len(TARGETS) * len(HORIZONS)
    power = got[("power", 10)]
    assert power["n"] == 40 and power["comparison"] == V.LOWER
    assert power["ai"] == pytest.approx({"mae": 1.0, "rmse": 1.0, "bias": -1.0})
    assert power["persistence"] == pytest.approx({"mae": 3.0, "rmse": 3.0, "bias": 3.0})
    assert power["rmse_skill"] == pytest.approx(2 / 3) and power["inside_ai"] == pytest.approx(0.75)
    assert got[("power", 2)] == {"tag": "power", "minutes": 2, "n": 0, "ai": None, "persistence": None, "inside_ai": None,
                                 "rmse_skill": None, "comparison": V.TOO_FEW}


def test_the_forecaster_reports_each_forecast_when_its_time_comes():
    f, seen = Forecaster(None), []
    f.on_scored = lambda *args: seen.append(args)
    row = {c: 1.0 for c in __import__("scripts.simulator.forecast", fromlist=["COLS"]).COLS}
    f.pending.append({"due": 120.0, "tag": "power", "minutes": 2, "ai": 2.0, "ai_low": 0.0, "ai_high": 3.0, "persistence": 1.5})
    for k in range(13):
        f.add(10.0 * k, row, True)
    assert seen == [(0.0, "power", 2, pytest.approx({"due": 120.0, "tag": "power", "minutes": 2, "ai": 2.0, "ai_low": 0.0, "ai_high": 3.0,
                                                     "persistence": 1.5}), 1.0)]


# --------------------------------------------------------------------------
# machine lives, estimates and proposals
# --------------------------------------------------------------------------

def test_a_life_ends_once_on_failure_or_maintenance_and_the_next_one_starts_after_it():
    e, t = Engine(seed=3), V.Tracker(ALARMS)
    pump = e.machines["pump"]
    t.step(e)
    assert t.drain() == []
    pump["failed"] = True
    t.step(e), t.step(e)
    ended = drained(t, "machine_lives")
    assert [(r["machine"], r["life"], r["how"]) for r in ended] == [("pump", 0, "FAILED")]
    pump["maintenance_hours_left"] = 10.0  # repair of the failed machine: the same life, nothing new
    t.step(e)
    assert t.drain() == []
    e.machines["pump"] = {**pump, "failed": False, "maintenance_hours_left": None, "service_hours": 0.0}
    t.step(e)
    e.machines["pump"]["maintenance_hours_left"] = 36.0
    t.step(e)
    assert [(r["life"], r["how"]) for r in drained(t, "machine_lives")] == [(1, "MAINTENANCE")]


def test_estimates_are_kept_once_per_running_hour_with_both_models():
    e, t = Engine(seed=3), V.Tracker(ALARMS)
    one = {"basis": "AI", "remaining": {"low": 1, "middle": 2, "high": 3}, "chance": {"168": 0.1, "720": 0.2},
           "check": {"ai": {"remaining": {"low": 1, "middle": 2, "high": 3}, "chance": {"168": 0.1, "720": 0.2}},
                     "hours": {"remaining": {"low": 4, "middle": 5, "high": 6}, "chance": {"168": 0.3, "720": 0.4}}}}
    t.estimates(e, {"pump": one}, [])
    t.estimates(e, {"pump": one}, [])  # the same running hour
    e.machines["pump"]["service_hours"] += 1.0
    t.estimates(e, {"pump": one}, [])
    rows = drained(t, "machine_estimates")
    assert len(rows) == 2 and rows[0]["ai_mid"] == 2 and rows[0]["hours_mid"] == 5 and rows[0]["hours_c720"] == 0.4


def row(hours, ai, base, machine="pump", life=0):
    """An estimate: ``ai`` and ``base`` are (low, middle, high, chance168, chance720)."""
    out = {"machine": machine, "life": life, "hours": hours}
    for name, (lo, mid, hi, c1, c2) in (("ai", ai), ("hours", base)):
        out.update({f"{name}_low": lo, f"{name}_mid": mid, f"{name}_high": hi, f"{name}_c168": c1, f"{name}_c720": c2})
    return out


def test_machine_scores_use_failed_lives_for_the_hours_and_known_outcomes_for_the_chance():
    # the pump fails at 1000 running hours; estimates every 10 h from 0 to 990
    rows = [row(h, (1000 - h - 50, 1000 - h, 1000 - h + 50, 0.9 if 1000 - h <= 168 else 0.05, 0.9 if 1000 - h <= 720 else 0.05),
                (100, 400, 900, 0.3, 0.3)) for h in range(0, 1000, 10)]
    lives = [{"machine": "pump", "life": 0, "end_hours": 1000.0, "how": "FAILED"}]
    pump = {s["machine"]: s for s in V.machine_scores(rows, lives, {}, cap=8760.0)}["pump"]
    assert pump["lives_failed"] == 1 and pump["estimates"] == 100
    assert pump["remaining"]["ai"] == pytest.approx({"n": 100, "mae_hours": 0.0, "inside": 1.0})
    assert pump["remaining"]["comparison"] == V.LOWER and pump["remaining"]["hours"]["inside"] < 1.0
    week = pump["chance"]["168"]
    assert week["n"] == 100 and week["failed_within"] == 16 and week["comparison"] == V.LOWER and week["brier_skill"] > 0.9


def test_a_maintained_life_settles_only_the_chances_it_outlasted_and_never_the_remaining_hours():
    rows = [row(h, (1, 2, 3, 0.5, 0.5), (1, 2, 3, 0.5, 0.5)) for h in range(0, 400, 10)]
    lives = [{"machine": "pump", "life": 0, "end_hours": 400.0, "how": "MAINTENANCE"}]
    pump = {s["machine"]: s for s in V.machine_scores(rows, lives, {}, cap=8760.0)}["pump"]
    assert pump["remaining"]["n_rows"] == 0 and pump["remaining"]["comparison"] == V.TOO_FEW
    assert pump["chance"]["168"]["n"] == sum(1 for h in range(0, 400, 10) if 400 - h >= 168)
    assert pump["chance"]["168"]["failed_within"] == 0 and pump["chance"]["168"]["comparison"] == V.TOO_FEW  # no failure: no Brier comparison
    assert pump["chance"]["720"]["n"] == 0


def test_a_running_life_settles_from_the_current_running_hours():
    rows = [row(0.0, (1, 2, 3, 0.5, 0.5), (1, 2, 3, 0.5, 0.5))]
    assert V._span(rows[0], {}, {"pump": (0, 200.0)}) == (None, 200.0)
    assert V._span(rows[0], {}, {"pump": (1, 200.0)}) == (None, None)  # another life


def test_proposals_are_confirmed_by_a_failure_within_their_window():
    proposals = [{"machine": "pump", "life": 0, "hours": 900.0, "level": "NOW"},  # fails 100 h later: confirmed
                 {"machine": "pump", "life": 0, "hours": 100.0, "level": "SOON"},  # fails 900 h later: not within 720
                 {"machine": "mill", "life": 0, "hours": 0.0, "level": "NOW"},  # maintained after 50 h
                 {"machine": "boiler", "life": 0, "hours": 0.0, "level": "NOW"}]  # still running at 20 h
    lives = [{"machine": "pump", "life": 0, "end_hours": 1000.0, "how": "FAILED"}, {"machine": "mill", "life": 0, "end_hours": 50.0, "how": "MAINTENANCE"},
             {"machine": "turbine", "life": 0, "end_hours": 70.0, "how": "FAILED"}]
    got = V.advice_scores(proposals, lives, {"boiler": (0, 20.0)})
    assert got["levels"]["NOW"] == {"CONFIRMED": 1, "NOT_CONFIRMED": 0, "CUT_BY_MAINTENANCE": 1, "PENDING": 1, "confirmed_share": 1.0}
    assert got["levels"]["SOON"]["NOT_CONFIRMED"] == 1 and got["levels"]["SOON"]["confirmed_share"] == 0.0
    assert got["failures"] == 2 and got["failures_with_proposal"] == 1


# --------------------------------------------------------------------------
# forecast warnings and alarm-limit crossings
# --------------------------------------------------------------------------

def sample(t, clock, temp, running=True, forecasting=True):
    t.sample(clock, {"steam_temperature": temp, "oxygen": 4.0, "turbine_vibration": 1.0}, running, forecasting)


def test_a_warning_is_settled_by_a_crossing_within_its_minutes_or_by_its_end():
    t = V.Tracker(ALARMS)
    sample(t, 0, 540)
    t.warnings(0, [{"id": "hot", "tag": "steam_temperature", "minutes": 2}])
    t.warnings(10, [{"id": "hot", "tag": "steam_temperature", "minutes": 2}])  # still the same warning
    sample(t, 60, 545)
    sample(t, 110, 551)
    t.warnings(200, [])
    t.warnings(300, [{"id": "hot", "tag": "steam_temperature", "minutes": 2}])
    sample(t, 300, 540)
    sample(t, 430, 540)
    out = t.drain()
    warnings = [r for k, r in out if k == "warning_checks"]
    assert [(w["clock_s"], w["outcome"]) for w in warnings] == [(0, "CROSSED"), (300, "NOT_CROSSED")]
    crossings = [r for k, r in out if k == "alarm_crossings"]
    assert crossings == [{"alarm": "hot", "tag": "steam_temperature", "clock_s": 110, "warned": 1}]


def test_crossings_without_a_warning_are_counted_and_a_stop_cuts_open_warnings():
    t = V.Tracker(ALARMS)
    sample(t, 0, 540)
    sample(t, 10, 552)  # crossed, nothing warned
    sample(t, 20, 540)
    t.warnings(20, [{"id": "hot", "tag": "steam_temperature", "minutes": 30}])
    sample(t, 30, 540, running=False)
    sample(t, 40, 540, forecasting=False)
    sample(t, 50, 560, forecasting=False)  # no forecasts: not counted
    out = t.drain()
    assert [r["outcome"] for k, r in out if k == "warning_checks"] == ["CUT"]
    assert [(r["clock_s"], r["warned"]) for k, r in out if k == "alarm_crossings"] == [(10, 0)]
    scores = V.warning_scores([r for k, r in out if k == "warning_checks"], [r for k, r in out if k == "alarm_crossings"])
    assert scores == {"warnings": 1, "crossed": 0, "not_crossed": 0, "cut": 1, "crossed_share": None,
                      "crossings": 1, "crossings_warned": 0, "warned_share": 0.0}


# --------------------------------------------------------------------------
# the route
# --------------------------------------------------------------------------

def test_the_route_scores_this_run_and_survives_an_empty_one():
    runner = S.Runner(Store(":memory:"), oracle=Said(), roster=roster())
    with TestClient(S.create_app(lambda: runner, run=False), base_url="http://127.0.0.1") as client:
        body = client.get("/sim/validation").json()
        assert body["data_mode"] == "SIMULATED_PLANT" and "not a real plant" in body["note"]
        assert {"forecasts", "machines", "advice", "warnings", "min_pairs", "outage_hours", "windows_hours"} <= set(body)
        assert all(f["n"] == 0 for f in body["forecasts"]) and body["advice"]["failures"] == 0
        runner.advisor.oracle.chance = 0.9  # the stand-in raises a SOON proposal on the turbine
        for _ in range(CONFIRM + 1):
            runner.advance(60)
            assert runner.read_machines()
        cmd(runner.engine, "stop")
        runner.advance(5)
        runner.engine.machines["turbine"]["failed"] = True
        runner.advance(1)
        body = client.get("/sim/validation").json()
        turbine = {m["machine"]: m for m in body["machines"]}["turbine"]
        assert turbine["estimates"] >= 1 and turbine["lives_failed"] == 1
        assert body["advice"]["levels"]["SOON"]["CONFIRMED"] == 1 and body["advice"]["failures_with_proposal"] == 1
        assert runner.store.checks("machine_lives")[0]["how"] == "FAILED"
