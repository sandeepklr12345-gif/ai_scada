"""The Rust steam module against the iapws Python path it replaces. Skipped where the module is not built."""

import math

import numpy as np
import pytest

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
