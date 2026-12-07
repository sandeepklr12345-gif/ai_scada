"""The step-up transformer model on its own (plan step 1): settings, power balance, steady state, time constant,
step size, cooler control, faults' effects, ageing and the hidden disturbances."""

from __future__ import annotations

import copy
import math
import random

import pytest

from scripts.simulator import transformer as X
from scripts.simulator.transformer import Effects, Transformer


def settings(air_c=None, staging=True):
    """The shipped settings; ``air_c`` holds the air at one temperature, ``staging=False`` keeps group 1 alone."""
    c = copy.deepcopy(X.load_settings())
    if air_c is not None:
        c["air"].update(mean_c=air_c, season_k=0.0, day_k=0.0)
    if not staging:
        c["staging"] = [{**s, "top_oil_c": 999.0, "winding_c": 999.0} for s in c["staging"]]
        c["standby"]["winding_c"] = 999.0
    return c


def on_grid(cfg, gross, **kw):
    return Transformer(cfg, gross_mw=gross, energised=True, on_grid=True, **kw)


def run(t, seconds, dt, gross, effects=X.HEALTHY, energised=True, grid=True):
    for _ in range(int(round(seconds / dt))):
        t.advance(dt, t.clock_s + dt, gross, energised, grid, effects)


def test_every_setting_has_a_source():
    c = X.load_settings()
    missing = [k for k in c if k not in ("name", "status", "sources") and k not in c["sources"]]
    assert missing == []


def test_full_load_numbers():
    e = X.electrical(X.load_settings(), 600.0, True, True)
    assert e.aux_mw == pytest.approx(42.0)
    assert e.input_mw == pytest.approx(558.0)
    assert e.loading == pytest.approx(620.0 / 720.0)
    assert e.loss_mw == pytest.approx(0.3 + 1.6 * (620.0 / 720.0) ** 2)
    assert e.export_mw == pytest.approx(556.51, abs=0.01)


def test_input_is_export_plus_loss_at_every_step():
    rng = random.Random(3)
    t = Transformer(rng=random.Random(4), gross_mw=500.0, energised=True, on_grid=True)
    core = t.cfg["core_loss_kw"] / 1000.0
    for _ in range(2000):
        energised, grid = rng.random() < 0.9, rng.random() < 0.8
        gross = rng.uniform(0.0, 620.0) if grid else 0.0
        t.advance(10.0, t.clock_s + 10.0, gross, energised, grid)
        e = t.elec
        assert e.input_mw == pytest.approx(e.export_mw + e.loss_mw, abs=1e-12)
        if not (energised or grid):
            assert (e.input_mw, e.loss_mw, e.export_mw, e.aux_mw) == (0.0, 0.0, 0.0, 0.0)
            assert not any(t.commanded)
        elif not grid:
            assert (e.input_mw, e.export_mw, e.aux_mw) == (core, 0.0, 0.0)


def test_steady_state_matches_the_closed_form():
    c = settings(air_c=27.0)
    t = on_grid(c, 300.0)
    run(t, 3 * 86400, 60.0, 600.0)
    k = t.elec.loading
    expected = 27.0 + X.steady_top_oil_rise(c, k, t.capacity())
    assert t.top_oil_c == pytest.approx(expected, abs=0.1)
    assert t.hot_spot_c == pytest.approx(expected + X.hot_spot_rise(c, k), abs=0.1)
    assert t.running == [True, True, True, False]  # full load at 27 C: three duty groups, no standby


def test_load_step_reaches_63_percent_in_one_time_constant():
    c = settings(air_c=27.0, staging=False)
    t = on_grid(c, 300.0)
    start = t.top_oil_c
    final = 27.0 + X.steady_top_oil_rise(c, X.electrical(c, 500.0, True, True).loading, t.capacity())
    tau = c["k11"] * c["oil_time_constant_min"] * 60.0 / t.capacity()
    run(t, tau, tau / 100.0, 500.0)
    assert (t.top_oil_c - start) / (final - start) == pytest.approx(1.0 - math.exp(-1.0), abs=0.02)


def test_hot_spot_overshoots_after_a_load_rise():
    c = settings(air_c=27.0, staging=False)
    t = on_grid(c, 300.0)
    gradients = []
    for _ in range(240):
        run(t, 60.0, 60.0, 550.0)
        gradients.append(t.hot_spot_c - t.top_oil_c)
    steady = X.hot_spot_rise(c, t.elec.loading)
    assert max(gradients) > steady + 1.0  # the IEC two-part gradient
    assert gradients[-1] == pytest.approx(steady, abs=0.3)


def test_one_second_and_one_minute_steps_agree_over_a_day():
    c = settings()
    minutes = 24 * 60
    load = [360.0 if m < 360 else min(600.0, 360.0 + 8.0 * (m - 360)) if m < 1080 else 420.0 for m in range(minutes)]
    fine, coarse = on_grid(c, 360.0), on_grid(c, 360.0)
    worst = 0.0
    for m in range(minutes):
        for s in range(1, 61):
            fine.advance(1.0, m * 60.0 + s, load[m], True, True)
        coarse.advance(60.0, (m + 1) * 60.0, load[m], True, True)
        worst = max(worst, abs(fine.top_oil_c - coarse.top_oil_c), abs(fine.hot_spot_c - coarse.hot_spot_c))
    assert worst <= 0.2


def test_cooler_stages_follow_the_temperatures():
    cool = on_grid(settings(air_c=20.0), 300.0)
    assert cool.commanded == [True, False, False, False]
    hot = on_grid(settings(air_c=40.0), 600.0)
    assert hot.commanded == [True, True, True, False]
    assert hot.instruments()["gt_coolers_running"] == 3.0


def test_stage_hysteresis_holds_between_the_limits():
    t = on_grid(settings(air_c=27.0), 300.0)
    t.commanded[1] = True
    t.h1, t.h2 = 0.0, 0.0  # the winding reads as the oil, below its 70 C switch-off
    t.top_oil_c = 52.0  # between the 50 C switch-off and the 55 C switch-on
    t._control(1.0, True, X.HEALTHY)
    assert t.commanded[1]
    t.top_oil_c = 49.0
    t._control(1.0, True, X.HEALTHY)
    assert not t.commanded[1]


def test_failed_group_brings_in_the_standby_after_the_changeover_time():
    t = on_grid(settings(air_c=40.0), 600.0)
    failed = Effects(failed=(1,))
    run(t, 29.0, 1.0, 600.0, failed)
    assert t.instruments(failed)["gt_coolers_mismatch"] == 1.0
    assert not t.commanded[3]
    run(t, 2.0, 1.0, 600.0, failed)
    assert t.commanded[3] and t.running[3]
    assert t.running[0] is False and t.commanded[0] is True


def test_supply_lost_stops_every_group_and_leaves_natural_cooling():
    t = on_grid(settings(air_c=27.0), 600.0)
    lost = Effects(supply_lost=True)
    run(t, 60.0, 1.0, 600.0, lost)
    assert not any(t.running)
    assert t.instruments(lost)["gt_coolers_mismatch"] == float(sum(t.commanded))
    assert t.capacity(lost) == pytest.approx(t.cfg["natural_cooling"])


@pytest.mark.parametrize("effects", [Effects(effectiveness=(0.3, 1.0, 1.0, 1.0)), Effects(effectiveness=(0.7,) * 4)])
def test_blocked_or_fouled_coolers_run_but_the_oil_settles_hotter(effects):
    healthy, faulty = on_grid(settings(air_c=27.0), 600.0), on_grid(settings(air_c=27.0), 600.0)
    run(healthy, 86400, 60.0, 600.0)
    run(faulty, 86400, 60.0, 600.0, effects)
    assert faulty.running[0] and faulty.instruments(effects)["gt_coolers_mismatch"] == 0.0
    assert faulty.top_oil_c > healthy.top_oil_c + 3.0


def test_instructor_faults_map_to_their_effects():
    c = X.load_settings()
    assert X.fault_effects(c, {}) == X.HEALTHY
    assert X.fault_effects(c, {"cooler_fails": 1.0}) == Effects(failed=(1,))
    assert X.fault_effects(c, {"cooler_blocked": 1.0}).effectiveness == pytest.approx((0.3, 1.0, 1.0, 1.0))
    assert X.fault_effects(c, {"cooler_blocked": 0.5}).effectiveness == pytest.approx((0.65, 1.0, 1.0, 1.0))
    assert X.fault_effects(c, {"radiator_fouling": 1.0}).effectiveness == pytest.approx((0.7,) * 4)
    both = X.fault_effects(c, {"cooler_blocked": 1.0, "radiator_fouling": 1.0}).effectiveness
    assert both == pytest.approx((0.21, 0.7, 0.7, 0.7))
    assert X.fault_effects(c, {"top_oil_sensor_drift": 0.25}).top_oil_sensor_k == pytest.approx(2.0)
    assert X.fault_effects(c, {"cooler_supply_lost": 1.0}) == Effects(supply_lost=True)


def test_sensor_drift_moves_the_top_oil_reading_only():
    t = on_grid(settings(air_c=27.0), 600.0)
    drift = Effects(top_oil_sensor_k=8.0)
    plain, drifted = t.instruments(), t.instruments(drift)
    assert drifted["gt_top_oil_c"] - plain["gt_top_oil_c"] == pytest.approx(8.0)
    assert drifted["gt_winding_c"] == plain["gt_winding_c"]


def test_ageing_doubles_every_six_kelvin_and_accumulates():
    c = X.load_settings()
    assert X.ageing_rate(98.0, c) == pytest.approx(1.0)
    assert X.ageing_rate(104.0, c) == pytest.approx(2.0)
    t = on_grid(settings(air_c=27.0), 600.0)
    rate = X.ageing_rate(t.hot_spot_c, c)
    run(t, 3600.0, 60.0, 600.0)
    assert t.aged_hours == pytest.approx(rate, rel=0.01)


@pytest.mark.parametrize("air_c", [10.0, 20.0, 27.0, 35.0, 45.0])
def test_the_start_is_a_state_its_own_cooler_control_keeps(air_c):
    """From cold the stages come on one at a time; the start must not jump to a set of groups the control would switch."""
    for gross in range(0, 621, 20):
        t = on_grid(settings(air_c=air_c), float(gross))
        before = (list(t.commanded), list(t.running))
        assert before[0] == before[1]
        t._control(0.0, True, X.HEALTHY)
        assert (t.commanded, t.running) == before, gross


def test_starts_at_its_steady_state():
    t = on_grid(settings(air_c=27.0), 600.0)
    before = t.top_oil_c
    run(t, 3600.0, 60.0, 600.0)
    assert t.top_oil_c == pytest.approx(before, abs=0.3)


def test_hidden_disturbances_repeat_per_seed_and_stay_in_range():
    a, b = (Transformer(rng=random.Random(11), spread=True, gross_mw=500.0, energised=True, on_grid=True) for _ in range(2))
    run(a, 86400, 60.0, 500.0)
    run(b, 86400, 60.0, 500.0)
    assert a.top_oil_c == b.top_oil_c and a.offsets == b.offsets
    h, nominal = X.load_settings()["hidden"], X.load_settings()
    for seed in range(20):
        t = Transformer(rng=random.Random(seed), spread=True)
        assert abs(t.offsets["top_oil"]) <= h["top_oil_offset_k"] and abs(t.offsets["winding"]) <= h["winding_offset_k"]
        assert h["air_sensor_offset_k"][0] <= t.offsets["air"] <= h["air_sensor_offset_k"][1]
        assert abs(t.offsets["meter_in"]) <= h["meter_gain"] and abs(t.offsets["meter_out"]) <= h["meter_gain"]
        for key in X.SPREAD_KEYS:
            assert abs(t.cfg[key] / nominal[key] - 1.0) <= h["spread"] + 1e-12
    plain = Transformer(gross_mw=500.0, energised=True, on_grid=True)
    assert plain.cfg["top_oil_rise_k"] == nominal["top_oil_rise_k"] and set(plain.offsets.values()) == {0.0}


def test_sun_and_weather_change_the_tank_not_the_air_reading():
    t = Transformer(rng=random.Random(2), gross_mw=500.0, energised=True, on_grid=True)
    t.air.clear, t.clock_s = True, 13 * 3600.0
    assert t.ambient_c - t.air.air_c(t.clock_s) == pytest.approx(t.cfg["hidden"]["sun_k"])
    assert t.instruments()["gt_air_c"] == pytest.approx(t.air.air_c(t.clock_s) + t.offsets["air"])
