"""The Rust steam module against the iapws Python path it replaces. Skipped where the module is not built."""

import math

import numpy as np
import pytest

from scripts.simulator import plant as P
from scripts.simulator import thermodynamics as T
from scripts.simulator.engine import TAGS, Engine

pytest.importorskip("ai_scada_steam")


def both(fn, *args):
    out = []
    for on in (False, True):
        T.use_rust(on)
        try:
            out.append(fn(*args))
        except Exception as exc:  # the same error on both paths counts as agreement
            out.append((type(exc).__name__, str(exc)))
    T.use_rust(True)
    return out


def close(a, b, rel=1e-13):
    return a == b or abs(a - b) <= rel * max(abs(a), abs(b))


def test_steam_states_agree_with_iapws():
    rng = np.random.default_rng(7)
    for _ in range(1500):
        p, c, h = math.exp(rng.uniform(math.log(7e-4), math.log(20.9))), rng.uniform(1, 780), rng.uniform(100, 3600)
        for a, b in (both(T.state_pt, p, c), both(T.state_ph, p, h)):
            if isinstance(a, tuple):
                assert a == b
            else:
                assert all(close(getattr(a, k), getattr(b, k)) for k in ("h", "s", "T", "x"))


def test_saturation_drum_and_turbine_agree_with_iapws():
    rng = np.random.default_rng(8)
    for _ in range(800):
        p = math.exp(rng.uniform(math.log(6.2e-4), math.log(20.9)))
        assert all(close(x, y) for x, y in zip(*both(T.saturated, p)))
        assert close(*both(T.boiling_c, p * 1000))
        assert close(*both(T.saturation_kpa, rng.uniform(0.02, 370)))
        args = (rng.uniform(3, 17), rng.uniform(380, 560), rng.uniform(3, 15), rng.uniform(0.7, 0.95))
        assert all(close(x, y) for x, y in zip(*both(T.expansion, *args)))
        drum = (rng.uniform(4e4, 9e4), 150.0, rng.uniform(1e4, 1e5))
        energy = T.drum_energy(rng.uniform(2, 18), *drum)
        assert close(*both(T.drum_pressure, energy, *drum))


def test_an_hour_of_the_plant_is_the_same_on_both_paths():
    def run(on):
        T.use_rust(on)
        e = Engine(seed=3)
        rows = []
        for _ in range(3600):
            e.step(1)
            rows.append([e.tags[k] for k in TAGS])
        return np.array(rows)

    python, rust = run(False), run(True)
    T.use_rust(True)
    assert np.allclose(python, rust, rtol=0, atol=1e-8)


def test_plant_helpers_agree_with_the_python_path():
    rng = np.random.default_rng(9)
    cfg = P.physics_defaults()
    for _ in range(400):
        p, c, cond, wear = rng.uniform(3, 17), rng.uniform(380, 560), rng.uniform(3, 15), rng.uniform(0, 1)
        steam = rng.uniform(50, 1900)
        assert close(*both(P.steam_for, rng.uniform(50, 600), p, c, cond, cfg, wear))
        assert close(*both(P.coal_for, steam, p, c, cfg))
        assert close(*both(P.spray_for, steam, p, c, cfg))
        assert close(*both(T.pump_current, steam, p, cfg, wear))


def test_the_plant_step_runs_in_rust_and_matches_python_through_faults_and_a_trip():
    script = {300: ("fault", {"fault": "tube_leak", "on": True}), 900: ("fault", {"fault": "condenser_fouling", "on": True}),
              1500: ("fault", {"fault": "load_rejection", "on": True})}
    python_steps = []
    original = P.Plant._advance_python

    def counted(self, *args):
        python_steps.append(1)
        return original(self, *args)

    def run(on):
        T.use_rust(on)
        e = Engine(seed=4)
        python_steps.clear()
        rows = []
        for second in range(2400):
            if second in script:
                e.command(*script[second])
            e.step(1)
            rows.append([e.tags[k] for k in TAGS])
        return np.array(rows), len(python_steps)

    P.Plant._advance_python = counted
    try:
        (python, _), (rust, in_python) = run(False), run(True)
    finally:
        P.Plant._advance_python = original
        T.use_rust(True)
    assert in_python == 0
    assert np.allclose(python, rust, rtol=0, atol=1e-8)


def test_an_older_build_without_the_plant_functions_falls_back_to_python(monkeypatch):
    real = T.fast_function
    monkeypatch.setattr(T, "fast_function", lambda name: None if name in ("plant_advance", "steam_for", "coal_for",
                                                                           "spray_for", "pump_current") else real(name))
    e = Engine(seed=5)
    e.step(60)
    assert e.state == "RUNNING"
