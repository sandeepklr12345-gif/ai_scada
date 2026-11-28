"""The fast life generator against the second-by-second engine, and the rules of its data."""

import copy
import json

import numpy as np
import pytest

from scripts.simulator import lives as L
from scripts.simulator import wear as W
from scripts.simulator.engine import TAGS, Engine, load_settings

NEW = {m: 0.0 for m in W.MACHINES}


def small_protocol():
    p = copy.deepcopy(L.load_protocol())
    p["data"]["run_hours"] = 24 * 400
    p["data"]["runs"] = {"train": 2, "test_out_of_range": 2}
    return p


def settled(power, damage, hours=3):
    """The engine's own readings after a long hold at one load with the damage frozen, averaged over two minutes."""
    e = Engine(seed=3, power=power)
    for m, v in e.machines.items():
        v["damage"], v["rate"] = damage[m], 0.0
    e.step(int(hours * 3600))
    rows = []
    for _ in range(120):
        e.step(1)
        rows.append(e.tags)
    return e, {k: float(np.mean([r[k] for r in rows])) for k in TAGS}


@pytest.mark.parametrize("power,damage", [
    (440.0, NEW), (300.0, NEW),
    (440.0, {"boiler": 0.6, "turbine": 0.6, "generator": 0.5, "pump": 0.7, "condenser": 0.6, "mill": 0.7}),
    (520.0, {"boiler": 0.3, "turbine": 0.5, "generator": 0.4, "pump": 0.6, "condenser": 0.5, "mill": 0.9}),
])
def test_rest_point_matches_the_engine(power, damage):
    engine, seen = settled(power, damage)
    assert engine.state == "RUNNING"
    want = L.steady(power, W.symptoms(damage), cw_in=seen["cw_in"])
    close = {"power": 1.5, "steam_pressure": 0.05, "steam_temperature": 1.0, "steam_flow": 8, "feedwater_flow": 8, "feedwater_mismatch": 4, "drum_level": 3,
             "coal_flow": 2, "oxygen": 0.08, "spray_flow": 8, "condenser_pressure": 0.15, "cw_out": 0.4, "turbine_speed": 1, "turbine_vibration": 0.05,
             "turbine_bearing_temperature": 0.4, "generator_winding_temperature": 0.6, "pump_vibration": 0.05, "pump_current": 4, "mill_vibration": 0.06,
             "mill_current": 0.5}
    off = {k: (seen[k], want[k]) for k, tol in close.items() if abs(seen[k] - want[k]) > tol}
    assert not off


def test_inputs_are_readings_only():
    assert set(L.INPUTS) == set(TAGS) - {"load_target"}
    assert not [c for c in L.columns() if any(word in c for word in ("damage", "rate", "symptom", "fault"))]


def test_readings_past_a_trip_name_the_machine():
    trips = load_settings()["trips"]
    assert L.tripped_by(L.steady(560.0, NEW), trips) == []
    for machine in ("turbine", "generator", "pump"):
        assert L.tripped_by(L.steady(590.0, {**NEW, machine: 1.0}), trips) == [machine]


def test_a_run_is_repeatable_and_its_labels_agree_with_its_ended_lives():
    p, s = small_protocol(), load_settings()
    # seed 2: its machines end lives inside the 400 days (seed 1's first ends at hour 9,762 under the IF97 physics, just past them)
    rows, ended = L.make_run(2, True, p, s)
    again, ended2 = L.make_run(2, True, p, s)
    assert np.array_equal(rows, again) and ended == ended2 and ended
    col = {c: i for i, c in enumerate(L.columns())}
    assert np.isfinite(rows).all()
    for m in W.MACHINES:
        hours = [e[2] for e in ended if e[1] == m]
        for r in rows:
            ahead = [h for h in hours if h > r[col["hour"]]]
            want = (min(ahead) - r[col["hour"]], 1.0) if ahead else (p["data"]["run_hours"] - r[col["hour"]], 0.0)
            assert (r[col[f"{m}_remaining"]], r[col[f"{m}_ended"]]) == want


def test_wear_rates_of_the_two_kinds_do_not_meet():
    import random
    d = L.load_protocol()["data"]
    lo, hi = d["wear_rate_range"]
    rng = random.Random(5)
    inside = [L._Life(rng, d, 1000.0, False, False).rate for _ in range(400)]
    outside = [L._Life(rng, d, 1000.0, True, False).rate for _ in range(400)]
    assert min(inside) >= lo and max(inside) <= hi
    assert all(r < lo or r > hi for r in outside)


def test_generate_splits_by_whole_run(tmp_path):
    p = small_protocol()
    manifest = L.generate(tmp_path, workers=2, protocol=p)
    runs = {}
    for name in p["data"]["runs"]:
        with np.load(tmp_path / f"{name}.npz") as f:
            assert list(f["columns"]) == L.columns()
            runs[name] = set(f["rows"][:, 0].astype(int))
    assert not runs["train"] & runs["test_out_of_range"]
    assert json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))["sets"].keys() == manifest["sets"].keys()


def test_protocol_is_declared_with_pass_rules():
    p = L.load_protocol()
    assert set(p["pass_per_machine"]) == {"test", "test_out_of_range", "fail"}
    assert p["targets"]["outage_hours"] == [168, 720]
