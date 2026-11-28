"""Hidden wear of the six machines, and the symptoms wear causes.

Pure functions of plain numbers, so the one-second engine and the long-life data generator use the same rules. ``damage``
runs from 0 (as new) to 1 (failed). It is hidden: no route returns it and no model may take it as an input.
Life parameters in ``config/simulated_plant.json`` and all stress, symptom and
degradation formulas below are illustrative assumptions, not universal wear
laws or equipment-validated remaining-life relationships. The IF97 physics
upgrade does not validate these rules or any existing simulation-trained AI.
"""

from __future__ import annotations

import math
from typing import Dict, Mapping

MACHINES = ("boiler", "turbine", "generator", "pump", "condenser", "mill")


def stress(machine: str, load: float, steam_temperature: float, oxygen: float, pump_flow: float) -> float:
    """How fast the machine ages against its nominal life. 1 is normal running; ``load`` is power divided by 600 MW."""
    if machine == "boiler":
        return 0.5 + 0.5 * math.exp(min(3.0, (steam_temperature - 538.0) / 12.0)) + max(0.0, 3.0 - oxygen) * 0.4
    if machine == "turbine":
        return 0.6 + 0.5 * load + max(0.0, steam_temperature - 545.0) * 0.05
    if machine == "generator":
        return 0.4 + 1.1 * load * load
    if machine == "pump":
        return 0.8 + 0.3 * load + (1.5 if pump_flow < 500.0 else 0.0)
    if machine == "condenser":
        return 0.8 + 0.3 * load
    if machine == "mill":
        return 0.2 + 1.1 * load
    raise KeyError(machine)


def symptom(damage: float) -> float:
    """What wear does to the readings: hardly visible at first, steep near failure. 0 at 0, 1 at 1."""
    d = min(max(damage, 0.0), 1.2)
    return 0.15 * d + 0.85 * d ** 4


def grow(damage: float, hours: float, life_hours: float, rate: float, stress_factor: float) -> float:
    return damage + hours / life_hours * rate * stress_factor


def start_damage(machine_cfg: Mapping[str, float]) -> float:
    return machine_cfg["start_hours"] / machine_cfg["life_hours"]


def symptoms(damage: Mapping[str, float]) -> Dict[str, float]:
    return {m: symptom(damage[m]) for m in MACHINES}
