"""Runs of the simulated step-up transformer for the cooling study (plan section 7).

Each run is made again from its key ``<seed>:<set>:<index>`` and the protocol (``config/transformer_cooling_protocol.json``):
one transformer from ``transformer.py`` at 1-minute steps, with its per-run spread and hidden disturbances, a daily
dispatch with the configured ramp, overnight stops, and one instructor fault at a declared level, or none.

``make`` returns two things kept apart: the monitor's records (what a plant's SCADA would see, 1-minute means) and the
truth the study scores with (the fault's start and the true insulation ageing). The monitor only ever gets the first.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from scripts.simulator import transformer as X

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "config" / "transformer_cooling_protocol.json"
DAY_S = 86400.0
NOISE = {"gt_load_pct": 0.2, "gt_top_oil_c": 0.2, "gt_winding_c": 0.3, "gt_air_c": 0.1}  # the engine's (GT_TAGS), per second
READINGS = tuple(NOISE)


def load_protocol(path: Path = PROTOCOL) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Spec:
    """What one run is, drawn from its key before anything runs."""

    key: str
    fault: Optional[str]
    level: float
    start_day: float
    stops: Tuple[Tuple[float, float], ...]  # (start s, hours)
    fault_start_s: Optional[float]
    ramp_s: float


def kinds(protocol: Mapping[str, Any]) -> List[Tuple[str, float]]:
    """The fault levels in the declared order."""
    return [(name, float(level)) for name, f in protocol["faults"].items() for level in f["levels"]]


def specs(protocol: Mapping[str, Any], set_name: str) -> List[Spec]:
    counts = protocol["sets"][set_name]
    plan: List[Tuple[Optional[str], float]] = [(None, 0.0)] * counts["healthy"]
    for kind in kinds(protocol):
        plan += [kind] * counts["per_fault_level"]
    return [spec(protocol, f"{protocol['seed']}:{set_name}:{i}", fault, level) for i, (fault, level) in enumerate(plan)]


def spec(protocol: Mapping[str, Any], key: str, fault: Optional[str], level: float) -> Spec:
    r, rng = protocol["runs"], random.Random(f"plan:{key}")
    start_day = rng.uniform(*r["start_day"])
    st = r["stops"]
    days: List[int] = []
    for _ in range(rng.randint(*st["count"])):
        day = rng.randint(*st["days"])
        while day in days:
            day += 1
        days.append(day)
    stops = tuple(((d - 1) * DAY_S + st["start_hour"] * 3600.0, rng.uniform(*st["hours"])) for d in sorted(days))
    fault_start = ramp = None
    if fault is not None:
        low, high = r["fault_start_day"]
        fault_start = 60.0 * math.floor(rng.uniform(low, high) * DAY_S / 60.0)
        ramp = rng.uniform(*protocol["faults"][fault]["ramp_days"]) * DAY_S
    return Spec(key, fault, level, start_day, stops, fault_start, ramp or 0.0)


def settings_for(base: Mapping[str, Any], s: Spec) -> Dict[str, Any]:
    """The transformer's settings for this run: its start day, and its fault at the declared level."""
    cfg = copy.deepcopy(dict(base))
    cfg["air"]["start_day"] = s.start_day
    f = cfg["faults"]
    if s.fault == "radiator_fouling":
        f["radiator_fouling"]["loss"] = s.level
    elif s.fault == "cooler_blocked":
        f["cooler_blocked"]["effectiveness"] = 1.0 - s.level
    elif s.fault == "top_oil_sensor_drift":
        f["top_oil_sensor_drift"]["k"] = s.level
    return cfg


@dataclass
class Truth:
    """What the study scores with; never given to the monitor."""

    t: np.ndarray
    aged_hours: np.ndarray
    fault_start_s: Optional[float]


def make(s: Spec, protocol: Mapping[str, Any], base: Optional[Mapping[str, Any]] = None,
         clock_s: float = 0.0) -> Tuple[List[Dict[str, Any]], Truth]:
    r, d = protocol["runs"], protocol["runs"]["dispatch"]
    cfg = settings_for(base or X.load_settings(), s)
    load, noise = random.Random(f"load:{s.key}"), random.Random(f"noise:{s.key}")
    levels: Dict[int, Tuple[float, float, float]] = {}

    def target(t: float) -> float:
        day, hour = int(t // DAY_S), t / 3600.0 % 24.0
        if day not in levels:
            levels[day] = (load.uniform(*d["night_share"]), load.uniform(*d["day_share"]), load.uniform(*d["peak_share"]))
        night, mid, peak = levels[day]
        return d["rated_gross_mw"] * (night if hour < 6 or hour >= 23 else peak if 17 <= hour < 22 else mid)

    gross = target(clock_s)
    gt = X.Transformer(cfg, random.Random(f"gt:{s.key}"), spread=True, clock_s=clock_s, gross_mw=gross, energised=True, on_grid=True)
    n = int(round(r["days"] * DAY_S / r["step_s"]))
    dt, ramp = float(r["step_s"]), d["ramp_mw_per_min"] * r["step_s"] / 60.0
    records, ts, aged = [], np.empty(n), np.empty(n)
    t = clock_s
    for i in range(n):
        t += dt
        on = not any(a < t <= a + hours * 3600.0 for a, hours in s.stops)
        gross = gross + max(-ramp, min(ramp, target(t) - gross)) if on else 0.0
        shares = {}
        if s.fault is not None and t > s.fault_start_s:
            shares[s.fault] = min(1.0, (t - s.fault_start_s) / s.ramp_s) if s.ramp_s else 1.0
        effects = X.fault_effects(cfg, shares)
        gt.advance(dt, t, gross, on, on, effects)
        reading = gt.instruments(effects)
        record = {"t": t, "energised": on, "commanded": [float(c) for c in gt.commanded], "running": [float(g) for g in gt.running]}
        for key, sd in NOISE.items():
            record[key] = reading[key] + noise.gauss(0.0, sd / math.sqrt(60.0))
        records.append(record)
        ts[i], aged[i] = t, gt.aged_hours
    return records, Truth(ts, aged, s.fault_start_s)


def digest(records: List[Mapping[str, Any]]) -> str:
    """SHA-256 of a run's records, so a run made again can be checked against the stored result."""
    rows = np.array([[r["t"], float(r["energised"]), *(r[k] for k in READINGS), *r["commanded"], *r["running"]] for r in records])
    return hashlib.sha256(np.ascontiguousarray(rows, dtype="<f8").tobytes()).hexdigest()
