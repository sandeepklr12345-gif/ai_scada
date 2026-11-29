"""Makes the simulated machine lives the outage AI is trained and tested on (``config/simulated_lives_protocol.json``).

    python -X utf8 -m scripts.simulator.lives              # all sets, into data/simulated_lives (not in git)

A life is tens of thousands of hours, so the plant is not stepped second by second: ``steady`` solves the same equations
for their rest point, with the six loops in AUTO. ``test_lives.py`` holds it against the engine. Wear uses ``wear.py``
itself. Damage, wear rate and faults are never written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import time
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

import numpy as np

from scripts.simulator import plant as P
from scripts.simulator import wear as W
from scripts.simulator.engine import TAGS, load_settings

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "config" / "simulated_lives_protocol.json"
OUT = ROOT / "data" / "simulated_lives"
INPUTS = [tag for tag in TAGS if tag != "load_target"]
MEAN_OF = 60  # one-second readings in one recorded reading
DAY_SHAPE = (-1.0, 0.3, 1.0, 0.2)  # night, morning, afternoon, evening
CW_FLOW = 26.0


def load_protocol() -> Dict[str, Any]:
    return json.loads(PROTOCOL.read_text(encoding="utf-8"))


def boiling_c(kpa: float) -> float:
    """The inverse of ``plant.saturation_kpa``."""
    x = math.log(kpa / 0.61078)
    return 237.3 * x / (17.27 - x)


def steady(load: float, s: Mapping[str, float], cw_in: float = 18.0, temperature_setpoint: float = 538.0, oxygen_offset: float = 0.0,
           vacuum_setpoint: float = 6.5) -> Dict[str, float]:
    """The readings the plant settles at, without noise, for a load target (MW) and the symptoms of the six machines.

    ``feed_limit`` (t/h) is what the worn pump can deliver; a demand above it is not a rest point, the drum runs empty.
    """
    leak, curve = 120.0 * s["boiler"], P.pressure_curve(load)
    oxygen = P.oxygen_curve(load) + oxygen_offset
    most_coal = P.COAL_MAX * (1.0 - 0.15 * s["mill"])
    cp, power = vacuum_setpoint, load
    for _ in range(40):
        before = cp
        share = (1.0 - 0.008 * (cp - 6.5)) * (1.0 - 0.04 * s["turbine"])
        wanted = P.steam_for(load / share + 70.0 / 3.1 - 22.6) if share > 0 else 0.0
        excess = 1.0 - 0.006 * max(0.0, oxygen - P.oxygen_curve(power))
        pressure, most_steam = curve, P.STEAM_VALVE * curve
        most_evaporation = 0.974 * (most_coal * excess) ** 1.3
        if min(wanted, most_steam) + leak + 0.6 * curve > most_evaporation:  # short of coal: the valve is wide open and pressure sags
            pressure = (most_evaporation - leak) / (P.STEAM_VALVE + 0.6)
            most_steam = P.STEAM_VALVE * pressure
        steam = min(wanted, most_steam)
        power = P.power_from(steam) * share
        rejected = steam / 3600.0 * 2100.0
        terminal = 5.0 * steam / 1300.0 * (1.0 + 3.5 * s["condenser"])
        room = boiling_c(vacuum_setpoint) - cw_in - terminal
        flow = min(CW_FLOW, max(0.02 * CW_FLOW, rejected / (4.19 * room))) if room > 0.01 else CW_FLOW
        rise = rejected / (flow * 4.19)
        cp = min(101.0, P.saturation_kpa(min(100.0, cw_in + rise + terminal)))
        if abs(cp - before) < 1e-6:
            break
    out = steam + leak
    evaporation = out + 0.6 * pressure
    coal = (evaporation / 0.974) ** (1 / 1.3) / excess
    free = 575.0 + 60.0 * (0.6 * pressure / out) + 2.0 * (oxygen - P.oxygen_curve(power))
    per_spray = 0.135 * 1300.0 / max(steam, 600.0)
    spray = min(P.SPRAY_MAX, max(0.0, (free - temperature_setpoint) / per_spray))
    share_of_load, pump_on, mill_on = power / P.RATED_MW, evaporation / P.FEED_MAX, coal / P.COAL_MAX
    return {
        "power": power, "steam_pressure": pressure, "steam_temperature": min(620.0, free - per_spray * spray), "steam_flow": steam,
        "feedwater_flow": evaporation, "feedwater_mismatch": leak, "drum_level": 0.0, "coal_flow": coal, "oxygen": oxygen, "spray_flow": spray,
        "condenser_pressure": cp, "cw_in": cw_in, "cw_out": cw_in + rise, "turbine_speed": 3000.0,
        "turbine_vibration": 1.6 + 0.6 * share_of_load + 9.5 * s["turbine"],
        "turbine_bearing_temperature": 78.0 + 8.0 * share_of_load + 35.0 * s["turbine"],
        "generator_winding_temperature": 40.0 + 60.0 * share_of_load ** 2 + 12.0 * share_of_load + 45.0 * s["generator"],
        "pump_vibration": 1.4 + 1.0 * pump_on + 8.0 * s["pump"],
        "pump_current": 60.0 + 620.0 * pump_on * (1.0 + 0.2 * s["pump"]),
        "mill_vibration": 2.0 + 1.5 * mill_on + 7.0 * s["mill"],
        "mill_current": 28.0 + 40.0 * mill_on * (1.0 + 0.25 * s["mill"]),
        "feed_limit": P.FEED_MAX * (1.0 - 0.25 * s["pump"]),
    }


TRIP_MACHINE = {"high_vibration": "turbine", "bearing_temperature": "turbine", "generator_winding": "generator", "low_vacuum": "condenser"}


def tripped_by(readings: Mapping[str, float], trips: List[Dict[str, Any]]) -> List[str]:
    """The machines that push a reading past its protection limit at this rest point."""
    found = {TRIP_MACHINE[t["id"]] for t in trips if t["id"] in TRIP_MACHINE and readings[t["tag"]] > t["limit"]}
    if readings["feedwater_flow"] > readings["feed_limit"]:
        found.add("pump")
    return sorted(found)


def columns() -> List[str]:
    return ["run", "hour", *INPUTS, *(f"{m}_hours" for m in W.MACHINES), *(f"{m}_remaining" for m in W.MACHINES), *(f"{m}_ended" for m in W.MACHINES)]


class _Life:
    """One machine from new (or from its start condition) to the end of its life. Hidden: it stays inside this process."""

    def __init__(self, rng: random.Random, d: Mapping[str, Any], life_hours: float, out_of_range: bool, used: bool) -> None:
        if out_of_range:
            self.rate = rng.uniform(*d["wear_rate_out_of_range"][rng.randrange(2)])
        else:
            lo, hi = d["wear_rate_range"]
            self.rate = lo - 1.0
            while not lo <= self.rate <= hi:
                self.rate = math.exp(rng.gauss(0.0, d["wear_rate_log_sd"]))
        self.damage = rng.uniform(*d["start_damage"]) if used else 0.0
        self.hours = self.damage * life_hours / self.rate
        fault = d["fault"]
        self.fault_from = rng.uniform(*fault["from_damage"]) if rng.random() < fault["chance_per_life"] else 2.0
        self.fault_factor = rng.uniform(*fault["rate_factor"])

    def age(self, hours: float, life_hours: float, stress: float) -> None:
        rate = self.rate * (self.fault_factor if self.damage >= self.fault_from else 1.0)
        self.damage = W.grow(self.damage, hours, life_hours, rate, stress)
        self.hours += hours


def make_run(run: int, out_of_range: bool, protocol: Mapping[str, Any], settings: Mapping[str, Any]) -> Tuple[np.ndarray, List[Tuple[int, str, float, float, str]]]:
    """The rows of one run, and its ended lives: (run, machine, hour, machine hours, reason)."""
    d, machines, trips = protocol["data"], settings["machines"], settings["trips"]
    rng = random.Random(f"{d['seed']}-{run}")
    noise = {tag: TAGS[tag][2] / math.sqrt(MEAN_OF) for tag in INPUTS}
    lives = {m: _Life(rng, d, machines[m]["life_hours"], out_of_range, True) for m in W.MACHINES}

    load_cfg, sp = d["load_mw"], d["setpoints"]
    mean, swing, weekend = rng.uniform(*load_cfg["mean"]), rng.uniform(*load_cfg["day_swing"]), rng.uniform(*load_cfg["weekend_drop"])
    lo_t, hi_t = sp["steam_temperature_limits"]
    temperature = min(hi_t, max(lo_t, rng.gauss(538.0, sp["steam_temperature_sd"])))
    oxygen_offset = min(1.0, max(-1.0, rng.gauss(0.0, sp["oxygen_offset_sd"])))
    vacuum = rng.uniform(*sp["condenser_pressure"])

    step_h, per_window = d["step_hours"], d["record_every_hours"] // d["step_hours"]
    rows: List[List[float]] = []
    open_rows: Dict[str, List[int]] = {m: [] for m in W.MACHINES}
    ended: List[Tuple[int, str, float, float, str]] = []
    n = len(W.MACHINES)
    first_hours = 2 + len(INPUTS)
    wander, pick = 0.0, 0
    for k in range(d["run_hours"] // step_h):
        hour = k * step_h
        if k % per_window == 0:
            pick = k + rng.randrange(per_window)
        wander = load_cfg["wander_keep"] * wander + math.sqrt(1 - load_cfg["wander_keep"] ** 2) * rng.gauss(0.0, load_cfg["wander_sd"])
        load = mean + swing * DAY_SHAPE[k % 4] / 2 - (weekend if (hour // 24) % 7 >= 5 else 0.0) + wander
        load = min(load_cfg["limits"][1], max(load_cfg["limits"][0], load))
        cw_in = 18.0 + 3.0 * math.sin(2.0 * math.pi * ((hour % 24) + step_h / 2) / 24.0)
        symptoms = W.symptoms({m: lives[m].damage for m in W.MACHINES})
        now = steady(load, symptoms, cw_in, temperature, oxygen_offset, vacuum)

        over = tripped_by(now, trips)
        for i, m in enumerate(W.MACHINES):
            failed = lives[m].damage >= 1.0
            if failed or m in over:
                ended.append((run, m, float(hour), lives[m].hours, "failed" if failed else "trip"))
                for r in open_rows[m]:
                    rows[r][first_hours + n + i] = hour - rows[r][1]
                    rows[r][first_hours + 2 * n + i] = 1.0
                open_rows[m] = []
                lives[m] = _Life(rng, d, machines[m]["life_hours"], out_of_range, False)
        if over or any(lives[m].hours == 0.0 for m in W.MACHINES):
            now = steady(load, W.symptoms({m: lives[m].damage for m in W.MACHINES}), cw_in, temperature, oxygen_offset, vacuum)

        if k == pick:
            readings = [now[tag] + (rng.gauss(0.0, noise[tag]) if noise[tag] else 0.0) for tag in INPUTS]
            rows.append([run, hour, *readings, *(lives[m].hours for m in W.MACHINES), *[0.0] * (2 * n)])
            for m in W.MACHINES:
                open_rows[m].append(len(rows) - 1)
        for m in W.MACHINES:
            stress = W.stress(m, now["power"] / P.RATED_MW, now["steam_temperature"], now["oxygen"], now["feedwater_flow"])
            lives[m].age(step_h, machines[m]["life_hours"], stress)
    for i, m in enumerate(W.MACHINES):  # not ended: what was observed
        for r in open_rows[m]:
            rows[r][first_hours + n + i] = d["run_hours"] - rows[r][1]
    return np.asarray(rows, dtype=np.float32), ended


def generate(out: Path = OUT, workers: int = 10, protocol: Dict[str, Any] | None = None) -> Dict[str, Any]:
    started = time.time()
    protocol, settings = protocol or load_protocol(), load_settings()
    out.mkdir(parents=True, exist_ok=True)
    manifest: Dict[str, Any] = {
        "data_mode": "SIMULATED_PLANT", "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
        "settings_sha256": hashlib.sha256((ROOT / "config" / "simulated_plant.json").read_bytes()).hexdigest(), "columns": columns(), "sets": {}}
    run = 0
    with ProcessPoolExecutor(workers) as pool:
        for name, count in protocol["data"]["runs"].items():
            job = partial(make_run, out_of_range=name == "test_out_of_range", protocol=protocol, settings=settings)
            parts = list(pool.map(job, range(run, run + count), chunksize=2))
            table = np.concatenate([p[0] for p in parts])
            ended = [row for p in parts for row in p[1]]
            path = out / f"{name}.npz"
            np.savez_compressed(path, rows=table, columns=np.array(columns()))
            (out / f"{name}_ended.csv").write_text("run,machine,hour,machine_hours,reason\n" + "".join(f"{r},{m},{h:g},{mh:g},{why}\n" for r, m, h, mh, why in ended), encoding="utf-8")
            manifest["sets"][name] = {
                "runs": [run, run + count - 1], "rows": len(table), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "lives_ended": {m: {why: sum(1 for e in ended if e[1] == m and e[4] == why) for why in ("failed", "trip")} for m in W.MACHINES}}
            run += count
            print(name, json.dumps(manifest["sets"][name]), flush=True)
    manifest["seconds"] = round(time.time() - started, 1)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--workers", type=int, default=10)
    a = parser.parse_args()
    generate(a.out, a.workers)
