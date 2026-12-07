"""The transformer cooling monitor (plan step 3): healthy runs stay inside the band, each fault gives its expected
detector, the monitor takes readings only, and stale or missing input gives INSUFFICIENT_EVIDENCE.

The runs here are made like the study's (plan section 7), in short: a random start day, the per-run spread of the
thermal values, the hidden sun, wind and sensor offsets, a daily dispatch with the 8 MW/min ramp, and the noise of
1-minute means. The CUSUM thresholds are provisional until the study's tuning runs set them."""

from __future__ import annotations

import ast
import copy
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pytest

from scripts.simulator import transformer as X
from scripts.simulator import transformer_monitor as M
from scripts.simulator.engine import GT_TAGS, Engine

DAY = 1440  # minutes
NOISE = {"gt_load_pct": 0.2, "gt_top_oil_c": 0.2, "gt_winding_c": 0.3, "gt_air_c": 0.1}  # the engine's, per second


class Run:
    """One simulated transformer at 1-minute steps. ``fault`` takes an instructor fault at a share of full effect,
    reached over ``ramp_min``; ``stop`` takes the unit off for some hours, after which it ramps up from zero."""

    def __init__(self, seed: int, spread: bool = True, start_day: Optional[float] = None) -> None:
        self.rng = random.Random(f"run:{seed}")
        cfg = X.load_settings()
        day = self.rng.uniform(0.0, 365.0) if start_day is None else start_day
        self.cfg = {**cfg, "air": {**cfg["air"], "start_day": day}}
        self.gt = X.Transformer(self.cfg, random.Random(f"gt:{seed}"), spread=spread, gross_mw=400.0, energised=True, on_grid=True)
        self.noise = random.Random(f"noise:{seed}")
        self.gross, self.t, self.levels, self.off_until = 400.0, 0.0, {}, -1.0
        self.faults: Dict[str, tuple] = {}

    def fault(self, name: str, level: float = 1.0, ramp_min: float = 0.0) -> None:
        self.faults[name] = (self.t, level, ramp_min * 60.0)

    def stop(self, hours: float) -> None:
        self.off_until = self.t + hours * 3600.0

    def _dispatch(self) -> float:
        day, hour = int(self.t // 86400), self.t / 3600.0 % 24.0
        if day not in self.levels:  # night, day and evening peak, as shares of 600 MW
            self.levels[day] = (self.rng.uniform(0.55, 0.70), self.rng.uniform(0.75, 0.90), self.rng.uniform(0.95, 1.0))
        night, mid, peak = self.levels[day]
        return 600.0 * (night if hour < 6 or hour >= 23 else peak if 17 <= hour < 22 else mid)

    def minutes(self, n: int) -> List[Dict[str, Any]]:
        out = []
        for _ in range(n):
            self.t += 60.0
            on = self.t > self.off_until
            self.gross = self.gross + max(-8.0, min(8.0, self._dispatch() - self.gross)) if on else 0.0
            shares = {f: level * (min(1.0, (self.t - at) / ramp) if ramp else 1.0) for f, (at, level, ramp) in self.faults.items()}
            effects = X.fault_effects(self.cfg, shares)
            self.gt.advance(60.0, self.t, self.gross, on, on, effects)
            reading = self.gt.instruments(effects)
            record = {"t": self.t, "energised": on, "commanded": [float(c) for c in self.gt.commanded],
                      "running": [float(r) for r in self.gt.running]}
            for key, sd in NOISE.items():
                record[key] = reading[key] + self.noise.gauss(0.0, sd / math.sqrt(60.0))
            out.append(record)
        return out


@pytest.fixture(scope="module")
def learned():
    """Three runs after their 14 healthy learning days, each with the model fitted to them."""
    out = {}
    for seed in (1, 2, 3):
        run = Run(seed)
        out[seed] = (run, M.fit(run.minutes(14 * DAY)))
    return out


def watch(model: M.ThermalModel, records: List[Dict[str, Any]], cfg=None) -> List[Dict[str, Any]]:
    monitor = M.Monitor(model, cfg)
    return [monitor.update(r) for r in records]


def first(views: List[Dict[str, Any]], detector: str) -> Optional[float]:
    """Minutes from the first record to the first one where the detector is on."""
    t0 = views[0]["t"]
    return next(((v["t"] - t0) / 60.0 for v in views if v["detectors"][detector] is not None), None)


def statuses(views: List[Dict[str, Any]]) -> set:
    return {v["status"] for v in views}


# ---- healthy

def test_healthy_noisy_runs_stay_inside_the_band_and_raise_nothing(learned):
    """Sixteen monitored days per run, with an 8-hour stop. Cloudy afternoons after sunny learning days give the
    residual a heavy lower tail, so the check is that 99 % of minutes lie inside the band and none above it (the side
    a cooling fault moves to)."""
    inside = above = total = 0
    for seed, (run, model) in learned.items():
        run = copy.deepcopy(run)
        records = run.minutes(9 * DAY)
        run.stop(8)
        records += run.minutes(7 * DAY)
        views = watch(model, records)
        assert statuses(views) == {"NORMAL", "INSUFFICIENT_EVIDENCE"}, seed
        assert sum(v["status"] == "INSUFFICIENT_EVIDENCE" for v in views) == 8 * 60
        banded = [v for v in views if v["band_c"]]
        total += len(banded)
        inside += sum(v["band_c"][0] <= v["measured_top_oil_c"] <= v["band_c"][1] for v in banded)
        above += sum(v["measured_top_oil_c"] > v["band_c"][1] for v in banded)
    assert inside >= 0.99 * total and above == 0


def test_the_fit_finds_plausible_values_and_keeps_the_nameplate_natural_cooling(learned):
    cfg = X.load_settings()
    for run, model in learned.values():
        assert 0.7 * cfg["top_oil_rise_k"] < model.rise_k < 1.3 * cfg["top_oil_rise_k"]
        assert 0.6 * cfg["oil_time_constant_min"] < model.oil_tau_min < 1.4 * cfg["oil_time_constant_min"]
        assert model.natural == cfg["natural_cooling"] and abs(model.air_offset_k) <= 5.0
        assert 0.5 <= model.sigma_k < 2.0 and model.gradient_sigma_k >= 0.5 and model.source == "learned"
        assert model.minutes == 14 * DAY - 1  # the first record starts the expected temperatures, so it is not fitted


def test_it_learns_from_its_own_first_fourteen_days_then_watches(learned):
    run = Run(4)
    monitor = M.Monitor()
    learning = run.minutes(14 * DAY)
    views = [monitor.update(r) for r in learning]
    assert statuses(views[:-1]) == {"LEARNING"} and monitor.model is not None and monitor.model.source == "learned"
    assert monitor.model == M.fit(learning)
    after = [monitor.update(r) for r in run.minutes(DAY)]
    assert statuses(after) == {"NORMAL"} and all(v["expected_top_oil_c"] is not None for v in after[1:])


def test_a_stored_model_loads_back_the_same(learned, tmp_path):
    model = learned[1][1]
    path = tmp_path / "cooling_monitor.json"
    path.write_text(__import__("json").dumps({"model": model.to_dict()}), encoding="utf-8")
    loaded = M.load_model(path)
    assert loaded.source == "loaded" and loaded == M.ThermalModel(**{**model.to_dict(), "source": "loaded"})


# ---- faults

def after_fault(learned, seed: int, fault: str, level: float = 1.0, ramp_min: float = 0.0, days: float = 2.0, before_min: int = 60):
    run, model = learned[seed]
    run = copy.deepcopy(run)
    records = run.minutes(before_min)
    run.fault(fault, level, ramp_min)
    records += run.minutes(int(days * DAY))
    views = watch(model, records)
    return views[:before_min], views[before_min:]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_partly_blocked_cooler_is_found_by_the_thermal_model_alone(learned, seed):
    before, views = after_fault(learned, seed, "cooler_blocked", days=2.0)
    assert statuses(before) == {"NORMAL"}
    found = first(views, "D2")
    assert found is not None and found < 1.5 * DAY
    assert first(views, "D1") is None and first(views, "sensor") is None
    warned = next(v for v in views if v["status"] == "COOLING_WARNING")
    assert warned["check"] == M.CHECKS["cooling"]
    assert -3600 <= warned["detectors"]["D2"] - views[0]["t"] <= 2 * 3600  # the CUSUM's estimate of when the gap began
    assert warned["measured_top_oil_c"] > warned["expected_top_oil_c"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_fouled_radiators_are_found_by_the_thermal_model_alone(learned, seed):
    _, views = after_fault(learned, seed, "radiator_fouling", ramp_min=2 * DAY, days=6.0)
    found = first(views, "D2")
    assert found is not None and found < 5 * DAY
    assert first(views, "D1") is None and first(views, "sensor") is None


@pytest.mark.parametrize("seed,level", [(1, 0.375), (2, 1.0), (3, 0.75)])  # 3, 8 and 6 K
def test_a_drifting_top_oil_sensor_is_reported_as_a_sensor_not_as_cooling(learned, seed, level):
    _, views = after_fault(learned, seed, "top_oil_sensor_drift", level=level, ramp_min=30, days=2.0)
    found = first(views, "sensor")
    assert found is not None and found < 120
    assert "COOLING_WARNING" not in statuses(views)
    suspect = next(v for v in views if v["status"] == "SENSOR_SUSPECT")
    assert suspect["check"] == M.CHECKS["sensor"] and suspect["measured_gradient_k"] < suspect["expected_gradient_k"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_cooler_that_fails_to_run_is_found_by_its_running_signal_within_a_minute(learned, seed):
    _, views = after_fault(learned, seed, "cooler_fails", days=1.0)
    assert first(views, "D1") == 0.0
    assert views[0]["status"] == "COOLING_WARNING" and views[0]["check"] == M.CHECKS["signal"]
    assert first(views, "D2") is None  # the standby group takes over, so the oil is as expected


def test_lost_cooler_supply_is_found_by_the_running_signal_at_once(learned):
    _, views = after_fault(learned, 1, "cooler_supply_lost", days=20 / DAY)
    assert first(views, "D1") == 0.0 and views[0]["running"] == 0 and views[0]["status"] == "COOLING_WARNING"


def test_no_group_running_while_energised_fires_the_running_signal_rule(learned):
    monitor = M.Monitor(learned[1][1])
    monitor.update(record(60.0))
    v = monitor.update(record(120.0, commanded=[0.0] * 4, running=[0.0] * 4))
    assert v["detectors"]["D1"] == 120.0 and v["status"] == "COOLING_WARNING" and v["check"] == M.CHECKS["signal"]


def test_the_live_expectation_is_the_fitted_model_minute_by_minute(learned):
    """What the monitor shows live is exactly the open-loop model it was fitted with, daily cycle and all."""
    run, model = learned[2]
    run = copy.deepcopy(run)
    records = run.minutes(2 * DAY)
    views = watch(model, records)
    cfg = M.load_settings()
    plate = M.Nameplate.of(cfg)
    series = M._Series(records, plate, cfg["monitor"])
    p = (model.rise_k, model.oil_tau_min, model.air_offset_k, model.natural, *model.daily_k)
    assert np.allclose([v["expected_top_oil_c"] for v in views], M._expected_oil(p, series, plate), atol=1e-9)
    gradient = M._expected_gradient((model.gradient_k, model.gradient_offset_k), series, plate)
    assert np.allclose([v["expected_gradient_k"] for v in views], gradient, atol=1e-9)


def test_fixed_and_lowered_alarms_fire_on_their_limits(learned):
    cfg = M.load_settings()
    model = learned[1][1]
    monitor = M.Monitor(model)
    base = {"t": 60.0, "energised": True, "gt_load_pct": 80.0, "gt_air_c": 30.0, "gt_winding_c": 85.0,
            "commanded": [1.0, 1.0, 1.0, 0.0], "running": [1.0, 1.0, 1.0, 0.0]}
    v = monitor.update({**base, "gt_top_oil_c": cfg["monitor"]["lowered_top_oil_c"] + 1})
    assert v["detectors"]["D0_lowered"] is not None and v["detectors"]["D0"] is None
    v = monitor.update({**base, "t": 120.0, "gt_top_oil_c": 91.0, "gt_winding_c": 105.0})
    assert v["detectors"]["D0"] == 120.0 and v["status"] == "COOLING_WARNING"


def test_the_operator_reset_clears_the_evidence_but_keeps_the_model(learned):
    run, model = learned[2]
    run = copy.deepcopy(run)
    monitor = M.Monitor(model)
    run.fault("cooler_blocked")
    views = [monitor.update(r) for r in run.minutes(2 * DAY)]
    assert views[-1]["status"] == "COOLING_WARNING"
    monitor.reset()
    run.faults.clear()
    after = [monitor.update(r) for r in run.minutes(60)]
    assert after[0]["status"] == "NORMAL" and monitor.model is model


# ---- what it reads

def test_the_monitor_takes_readings_only():
    """Rule 2: it imports neither the engine nor the transformer model, and refuses any key a plant's SCADA would not
    have."""
    source = Path(M.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any("engine" in m or m.endswith("transformer") or "simulator" in m for m in imported), imported
    assert set(M.READINGS) <= set(GT_TAGS)
    assert M.INPUT_KEYS == {"t", "energised", "commanded", "running", "age_s", *M.READINGS}
    good = {"t": 60.0, "energised": True, "gt_load_pct": 80.0, "gt_top_oil_c": 60.0, "gt_winding_c": 75.0, "gt_air_c": 30.0,
            "commanded": [1.0, 1.0, 0.0, 0.0], "running": [1.0, 1.0, 0.0, 0.0]}
    for hidden in ("hot_spot_c", "effectiveness", "aged_hours", "faults", "top_oil_true_c"):
        with pytest.raises(ValueError):
            M.Monitor().update({**good, hidden: 1.0})


def test_its_settings_are_in_the_transformer_config_with_a_source():
    cfg = M.load_settings()
    assert "monitor" in cfg and "monitor" in cfg["sources"] and cfg["monitor"]["cusum_k"] == 0.5


# ---- input it cannot use

def record(t: float, **change) -> Dict[str, Any]:
    r = {"t": t, "energised": True, "gt_load_pct": 80.0, "gt_top_oil_c": 60.0, "gt_winding_c": 75.0, "gt_air_c": 30.0,
         "commanded": [1.0, 1.0, 0.0, 0.0], "running": [1.0, 1.0, 0.0, 0.0]}
    r.update(change)
    return {k: v for k, v in r.items() if v is not ...}


@pytest.mark.parametrize("change,why", [
    ({"gt_top_oil_c": ...}, "missing"),
    ({"gt_winding_c": None}, "missing"),
    ({"gt_air_c": float("nan")}, "missing"),
    ({"gt_load_pct": 400.0}, "out of range"),
    ({"gt_top_oil_c": -80.0}, "out of range"),
    ({"age_s": {"gt_top_oil_c": 300.0}}, "not updated"),
    ({"energised": False}, "de-energised"),
    ({"running": [1.0, 1.0]}, "signals are missing"),
])
def test_missing_stale_or_implausible_input_gives_insufficient_evidence(learned, change, why):
    monitor = M.Monitor(learned[1][1])
    assert monitor.update(record(60.0))["status"] == "NORMAL"
    v = monitor.update(record(120.0, **change))
    assert v["status"] == "INSUFFICIENT_EVIDENCE" and why in v["reason"] and v["expected_top_oil_c"] is None
    assert all(s is None for s in v["detectors"].values())


def test_a_stale_reading_not_yet_five_minutes_old_is_still_used(learned):
    monitor = M.Monitor(learned[1][1])
    monitor.update(record(60.0))
    assert monitor.update(record(120.0, age_s={"gt_top_oil_c": 240.0}))["status"] == "NORMAL"


def test_after_a_gap_the_expected_temperature_starts_again_from_the_measured_one(learned):
    monitor = M.Monitor(learned[1][1])
    monitor.update(record(60.0))
    monitor.update(record(120.0, gt_top_oil_c=61.0))
    v = monitor.update(record(120.0 + 600.0, gt_top_oil_c=70.0))
    assert v["status"] == "NORMAL" and v["expected_top_oil_c"] == 70.0
    v = monitor.update(record(780.0, gt_top_oil_c=70.0))
    assert v["expected_top_oil_c"] == pytest.approx(70.0, abs=1.0)


def test_on_energising_the_expected_temperature_starts_from_the_measured_one(learned):
    run, model = learned[3]
    run = copy.deepcopy(run)
    monitor = M.Monitor(model)
    [monitor.update(r) for r in run.minutes(60)]
    run.stop(6)
    dead = [monitor.update(r) for r in run.minutes(6 * 60)]
    assert statuses(dead) == {"INSUFFICIENT_EVIDENCE"} and "de-energised" in dead[-1]["reason"]
    back = [monitor.update(r) for r in run.minutes(3)]
    assert back[0]["status"] == "NORMAL" and back[1]["expected_top_oil_c"] == pytest.approx(back[0]["measured_top_oil_c"], abs=1.0)


# ---- with the engine

def test_minute_means_from_the_running_engine_feed_the_monitor(learned):
    """The wiring: 1-minute means of the engine's readings and cooler signals feed the monitor, and a cooler that fails
    to run is found by its running signal within two minutes. The thermal model's findings are tested on the runs
    above: a model fitted on another transformer carries that transformer's sensor offsets, so live (step 5) needs a
    model fitted on the engine's own transformer."""
    e = Engine(seed=6)
    e.command("setpoint", {"loop": "load", "value": 600})
    means, monitor, views = M.MinuteMeans(), M.Monitor(learned[1][1]), []

    def run_for(seconds: int) -> None:
        for _ in range(seconds):
            e.step()
            done = means.add(e.clock_s, e.gt_energised, e.tags, e.gt.groups())
            if done:
                views.append(monitor.update(done))

    run_for(1800)
    assert len(views) == 29 and statuses(views) == {"NORMAL"} and views[0]["t"] == 60.0
    assert views[-1]["loading_pct"] == pytest.approx(e.tags["gt_load_pct"], abs=3.0)
    assert views[-1]["running"] == e.tags["gt_coolers_running"]
    e.command("fault", {"fault": "cooler_fails", "on": True})
    run_for(150)
    assert views[-1]["status"] == "COOLING_WARNING" and views[-1]["detectors"]["D1"] is not None
    assert views[-1]["detectors"]["D1"] <= e.clock_s - 60.0


def test_minute_means_count_a_minute_as_energised_only_if_every_second_was():
    means = M.MinuteMeans(groups=1)
    tags = {k: 1.0 for k in M.READINGS}
    out = [means.add(float(t), t != 30, tags, [{"commanded": True, "running": t > 15}]) for t in range(1, 62)]
    done = [r for r in out if r]
    assert len(done) == 1 and done[0]["t"] == 60.0 and not done[0]["energised"]
    assert done[0]["running"] == [pytest.approx(45 / 60)] and done[0]["commanded"] == [1.0] and done[0]["gt_top_oil_c"] == 1.0
