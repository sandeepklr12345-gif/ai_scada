"""The step-up transformer inside the engine (plan step 2): readings, alarms, trips, faults and state, and the AI
layers' inputs left exactly as their stored models expect."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from scripts.simulator import forecast as F
from scripts.simulator import grid as G
from scripts.simulator import lives as L
from scripts.simulator import transformer as X
from scripts.simulator.engine import GT_TAGS, OFFLINE, RUNNING, STARTING, TAGS, TRIPPED, Engine, Refused

ROOT = Path(__file__).resolve().parents[2]


def cmd(e, action, **args):
    return e.command(action, args)


def at_load(mw, seed=5, seconds=0):
    e = Engine(seed=seed)
    cmd(e, "setpoint", loop="load", value=mw)
    e.step(seconds)
    return e


def test_the_ai_inputs_are_those_of_their_stored_models():
    forecast_card = json.loads((ROOT / "models" / "simulated_forecast" / "forecast_ai.json").read_text(encoding="utf-8"))
    outage_card = json.loads((ROOT / "models" / "simulated_lives" / "outage_ai.json").read_text(encoding="utf-8"))
    assert F.FEATURES == forecast_card["features"]
    assert L.INPUTS == outage_card["inputs"]
    assert not set(GT_TAGS) & set(TAGS) and not any(t.startswith("gt_") or t == "aux_mw" for t in F.COLS + L.INPUTS)


def test_the_transformer_leaves_the_plant_readings_as_they_were():
    """It draws from its own random stream, so the plant's readings (and the AI data made from them) do not change."""
    with_gt, without = Engine(seed=7), Engine(seed=7)
    without.gt, without.alarm_rules, without.trip_rules = None, without.cfg["alarms"], without.cfg["trips"]
    for e in (with_gt, without):
        cmd(e, "setpoint", loop="load", value=600)
        cmd(e, "fault", fault="cooler_blocked", on=True)
        e.step(900)
    assert {k: with_gt.tags[k] for k in TAGS} == without.tags


def test_the_engine_measures_every_transformer_reading():
    e = Engine()
    assert set(X.Transformer().instruments()) | {
        "gt_ageing_rate", "gt_oil_level_pct", "gt_tray_wet", "gt_loss_residual_mw", "gt_loss_margin_mw",
        "gt_oil_shortfall_pct", "gt_export_age_s", "gt_access_area_oil_kg"
    } == set(GT_TAGS)
    assert set(e.tags) == set(TAGS) | set(GT_TAGS) and all(math.isfinite(v) for v in e.tags.values())
    snap = e.snapshot()
    assert snap["transformer"]["energised"] and [g["group"] for g in snap["transformer"]["groups"]] == [1, 2, 3, 4]
    assert snap["transformer"]["groups"][0]["running"] and snap["transformer"]["groups"][3]["standby"]


def test_the_true_transformer_state_is_never_shown():
    text = json.dumps(Engine().snapshot()).lower()
    assert "aged" not in text and "offset" not in text and "effectiveness" not in text and "hot_spot" not in text


def test_access_area_spill_is_separate_from_contained_oil_and_persists_after_shutdown():
    e = Engine()
    assert e.tags["gt_access_area_oil_kg"] == 0
    cmd(e, "fault", fault="gt_oil_leak", on=True)
    e.step(150)
    assert e.tags["gt_tray_wet"] == 1 and "gt_access_area_spill" not in e.alarms
    e.step(110)
    assert e.tags["gt_access_area_oil_kg"] == pytest.approx(0.26)
    assert e.alarms["gt_access_area_spill"]["state"] == "ACTIVE"
    cmd(e, "fault", fault="gt_oil_leak", on=False)
    cmd(e, "emergency_stop")
    e.step(60)
    assert e.tags["gt_access_area_oil_kg"] == pytest.approx(0.26)
    assert e.alarms["gt_access_area_spill"]["state"] == "ACTIVE"


def test_oil_leak_accumulates_then_stops_without_emptying_the_tray():
    e = Engine()
    initial = e.gt_oil.mass_kg
    cmd(e, "fault", fault="gt_oil_leak", on=True)
    e.step(120)
    oil = e.gt_oil
    assert initial - oil.mass_kg == pytest.approx(1.2)
    assert oil.contained_kg + oil.uncaptured_kg == pytest.approx(1.2)
    assert e.tags["gt_tray_wet"] == 1
    assert e.alarms["gt_oil_in_tray"]["state"] == "ACTIVE"
    cmd(e, "fault", fault="gt_oil_leak", on=False)
    remaining = oil.mass_kg
    e.step(1)
    assert oil.mass_kg == remaining and e.tags["gt_tray_wet"] == 1
    assert oil.level_pct(35) < oil.level_pct(45)
    oil.advance(1e8, 1)
    assert oil.mass_kg == 0 and oil.level_pct(45) == 0
    assert oil.contained_kg + oil.uncaptured_kg == pytest.approx(initial)


@pytest.mark.parametrize("fault", ["gt_export_meter_bias", "gt_winding_resistance"])
def test_load_ramp_and_sustained_meter_difference(fault):
    e = Engine(seed=5, power=550)
    cmd(e, "setpoint", loop="load", value=500)
    e.step(120)
    assert "gt_loss_unexplained" not in e.alarms
    assert "gt_oil_level_low" not in e.alarms
    cmd(e, "fault", fault=fault, on=True)
    e.step(180)
    assert e.alarms["gt_loss_unexplained"]["state"] == "ACTIVE"
    assert e.tags["gt_loss_margin_mw"] > 0
    cmd(e, "fault", fault=fault, on=False)
    e.step(60)
    assert e.alarms["gt_loss_unexplained"]["state"] == "CLEARED"


def test_stale_export_meter_blocks_loss_diagnosis():
    e = Engine()
    cmd(e, "fault", fault="gt_export_meter_stale", on=True)
    cmd(e, "setpoint", loop="load", value=550)
    e.step(180)
    assert e.tags["gt_export_age_s"] == 180
    assert "gt_loss_unexplained" not in e.alarms
    assert e.alarms["gt_meter_stale"]["state"] == "ACTIVE"


def test_the_electrical_path_on_the_grid():
    e = at_load(600, seconds=4800)
    t = e.tags
    assert t["aux_mw"] == pytest.approx(12 + 0.05 * t["power"], abs=1.0)
    assert t["gt_input_mw"] == pytest.approx(t["power"] - t["aux_mw"], abs=2.5)
    assert 1.0 < t["gt_input_mw"] - t["gt_export_mw"] < 4.0  # the loss (about 1.5 MW), plus meter error and noise
    assert t["gt_load_pct"] == pytest.approx(100 * (t["power"] - t["aux_mw"]) / 0.9 / 720, abs=0.6)


def test_a_cooler_that_fails_to_run_brings_in_the_standby_and_alarms():
    e = at_load(440)
    before = e.tags["gt_coolers_running"]
    cmd(e, "fault", fault="cooler_fails", on=True)
    e.step(5)
    assert e.tags["gt_coolers_mismatch"] == 1.0 and e.tags["gt_coolers_running"] == before - 1
    e.step(30)
    groups = e.snapshot()["transformer"]["groups"]
    assert groups[0]["commanded"] and not groups[0]["running"] and groups[3]["running"]
    assert e.tags["gt_coolers_running"] == before and "gt_cooler_not_running" in e.alarms
    cmd(e, "fault", fault="cooler_fails", on=False)
    e.step(5)
    assert e.tags["gt_coolers_mismatch"] == 0.0


def test_cooler_supply_lost_trips_the_unit_first_out_after_twenty_minutes():
    e = at_load(600, seconds=600)
    cmd(e, "fault", fault="cooler_supply_lost", on=True)
    e.step(40)
    assert e.tags["gt_coolers_running"] == 0.0 and {"gt_no_cooler", "gt_cooler_not_running"} <= set(e.alarms)
    e.step(1100)
    assert e.state == RUNNING  # 1140 s
    e.step(70)
    assert e.state == TRIPPED and e.first_out["id"] == "gt_cooling_lost" and not e.plant.breaker
    assert not e.gt_energised and e.tags["gt_export_mw"] == pytest.approx(0.0, abs=2.0)
    cmd(e, "reset_trip")  # off the grid the cooling-lost rule no longer holds
    assert e.state == OFFLINE
    event = e.transformer_outage_view()
    assert event["pre_trip_mw"] > 0 and event["end_s"] is None
    before = event["estimated_mwh"]
    e.step(60)
    assert e.transformer_outage_view()["estimated_mwh"] - before == pytest.approx(event["pre_trip_mw"] / 60)
    cmd(e, "fault", fault="cooler_supply_lost", on=False)
    cmd(e, "start")
    for _ in range(4000):
        e.step()
        if e.plant.breaker:
            break
    closed = e.transformer_outage_view()
    assert e.plant.breaker and closed["end_s"] == e.clock_s
    e.step(10)
    assert e.transformer_outage_view() == closed


@pytest.mark.parametrize("fault,warmer", [("cooler_blocked", 2.0), ("radiator_fouling", 2.0)])
def test_blocked_or_fouled_coolers_give_no_direct_signal_but_hotter_oil(fault, warmer):
    healthy, faulty = at_load(600, seed=9), at_load(600, seed=9)
    cmd(faulty, "fault", fault=fault, on=True)
    for e in (healthy, faulty):
        e.step(4 * 3600)
    assert faulty.gt.top_oil_c > healthy.gt.top_oil_c + warmer
    assert faulty.tags["gt_coolers_mismatch"] == 0.0 and faulty.tags["gt_coolers_running"] >= healthy.tags["gt_coolers_running"]
    assert faulty.state == RUNNING


def test_top_oil_sensor_drift_moves_the_reading_not_the_oil():
    healthy, faulty = at_load(500, seed=11), at_load(500, seed=11)
    cmd(faulty, "fault", fault="top_oil_sensor_drift", on=True)
    for e in (healthy, faulty):
        e.step(900)
    assert faulty.tags["gt_top_oil_c"] - healthy.tags["gt_top_oil_c"] == pytest.approx(4.0, abs=1.0)  # half way up its 30 min ramp
    for e in (healthy, faulty):
        e.step(900)
    assert faulty.gt.top_oil_c == healthy.gt.top_oil_c  # the same oil, step for step
    assert faulty.tags["gt_top_oil_c"] - healthy.tags["gt_top_oil_c"] == pytest.approx(8.0, abs=1.0)
    assert faulty.tags["gt_winding_c"] == pytest.approx(healthy.tags["gt_winding_c"], abs=1.5)


def test_fault_ids_are_known_and_cannot_clash_with_plant_faults():
    e = Engine()
    assert set(e.fault_titles) == set(G.FAULTS) | set(e.cfg["faults"]) | set(e.gt_cfg["faults"])
    with pytest.raises(Refused):
        cmd(e, "fault", fault="cooler", on=True)
    clash = X.load_settings()
    clash["faults"] = {**clash["faults"], "tube_leak": {"title": "x", "ramp_s": 0}}
    with pytest.raises(ValueError):
        Engine(transformer=clash)


def test_energised_from_the_generator_late_in_run_up_and_dead_after_a_trip():
    e = Engine()
    cmd(e, "emergency_stop")
    assert not e.gt_energised
    e.step(5)
    assert e.tags["gt_coolers_running"] == 0.0 and e.tags["gt_coolers_mismatch"] == 0.0 and e.tags["gt_input_mw"] == pytest.approx(0.0, abs=2.0)
    cmd(e, "reset_trip")
    cmd(e, "start")
    seen = False
    for _ in range(4000):
        e.step()
        if e.state == STARTING and e.gt_energised:
            seen = True
            assert not e.plant.breaker and e._when({"when": "energised"}) and not e._when({"when": "online"})
            assert e.gt.elec.input_mw == pytest.approx(0.3) and e.gt.elec.export_mw == 0.0 and e.gt.elec.aux_mw == 0.0
            assert e.tags["gt_coolers_running"] >= 1.0
        if e.state == RUNNING:
            break
    assert seen and e.state == RUNNING and e.gt_energised


def test_twelve_healthy_hours_raise_no_transformer_alarm_and_stay_plausible():
    events = []
    e = Engine(seed=4, on_event=events.append)
    for hour in range(12):
        if hour % 3 == 0:
            cmd(e, "setpoint", loop="load", value=(300, 600, 420, 560)[hour // 3])
        e.step(3600)
        t = e.tags
        assert e.state == RUNNING and all(math.isfinite(v) for v in t.values())
        assert t["gt_air_c"] - 3 < t["gt_top_oil_c"] < 90 and t["gt_top_oil_c"] < t["gt_winding_c"] < 110
        assert 0.0 < t["gt_ageing_rate"] < 1.0 and t["gt_ageing_rate"] == X.ageing_rate(t["gt_winding_c"], e.gt_cfg)
    assert not [x for x in events if x["kind"] in ("TRIP", "ALARM")]
    assert 0.0 < e.gt.aged_hours < 12.0


def test_repeated_transformer_trips_keep_closed_records_newest_first():
    e = Engine()
    rule = e.gt_cfg["trips"][0]
    for cycle in range(22):
        e.clock_s = cycle * 120
        e._trip(rule)
        e._trip(rule)  # repeated protection ticks must not duplicate a trip
        e.clock_s += 60
        e._synchronise()
    latest = e.transformer_outage_view()
    history = list(e.previous_transformer_interruptions)
    assert latest["start_s"] == 21 * 120
    assert [event["start_s"] for event in history] == [i * 120 for i in range(20, 0, -1)]
    assert all(event["duration_s"] == 60 for event in history)
    assert all(event["estimated_mwh"] == pytest.approx(event["pre_trip_mw"] / 60) for event in history)
