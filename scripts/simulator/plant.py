"""The physical plant: boiler, steam, turbine, generator, condenser. One call to ``advance`` is one simulated second or less.

A lumped model, good enough to behave like a plant under control. It is tuned to the steady values of the real 600 MW
week (see ``tuned_to`` in the settings) and is not a validated model of that unit. Turbine speed, condenser pressure,
cooling-water temperature and drum level have no tag in the real file, so nothing checks those four.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

COAL_MAX, AIR_MAX, STEAM_VALVE, FEED_MAX, SPRAY_MAX = 360.0, 560.0, 115.0, 2200.0, 500.0
RATED_MW = 600.0


def steam_for(power: float) -> float:
    """Steam flow (t/h) the turbine needs for this power (MW) at the reference condenser pressure."""
    return max(0.0, 3.1 * power - 70.0)


def power_from(steam: float) -> float:
    return steam / 3.1 + 22.6 * min(1.0, steam / 400.0)


def coal_for(steam: float) -> float:
    return (max(steam, 0.0) / 0.974) ** (1 / 1.3)


def pressure_curve(power: float) -> float:
    """Sliding pressure (MPa), the line of the real week, held at 17."""
    return min(17.0, 0.0292 * power + 0.72)


def oxygen_curve(power: float) -> float:
    return min(8.2, max(3.6, 13.35 - 0.0167 * power))


def lambda_of(oxygen: float) -> float:
    return 21.0 / (21.0 - min(20.0, oxygen))


def saturation_kpa(celsius: float) -> float:
    return 0.61078 * math.exp(17.27 * celsius / (celsius + 237.3))


@dataclass
class Effects:
    """What wear and injected faults do to the plant right now."""
    leak: float = 0.0           # t/h of steam lost through tubes
    fouling: float = 0.0        # 0 clean, 1 badly fouled
    turbine: float = 0.0        # symptom of turbine wear
    generator: float = 0.0
    pump: float = 0.0
    mill: float = 0.0
    mill_blockage: float = 0.0  # share of coal flow lost


class Plant:
    """True values. The instrument layer (noise, drift) is in the engine."""

    def __init__(self, power: float) -> None:
        steam = steam_for(power)
        self.coal = self.heat = coal_for(steam)
        self.evaporation = self.steam = steam
        self.pressure = pressure_curve(power)
        self.pressure_rate = 0.0
        self.air = self.coal * lambda_of(oxygen_curve(power))
        self.feed, self.bypass = steam, 0.0
        self.spray = 0.0
        self.steam_temperature = 538.0
        self.level_mass, self.swell = 0.0, 0.0
        self.cooling = 70.0
        self.cw_in = 18.0
        self.cw_out = 28.0
        self.condenser_pressure = 6.5
        self.speed = 3000.0
        self.power = power
        self.breaker, self.turbine_latched, self.fuel = True, True, True
        self.bearing, self.winding = 78.0, 92.0

    @property
    def oxygen(self) -> float:
        if self.coal < 5.0:
            return 20.9
        return min(20.9, max(0.0, 21.0 * (1.0 - self.coal / max(self.air, 1.0))))

    @property
    def level(self) -> float:
        return self.level_mass + self.swell

    def advance(self, valves: dict, effects: Effects, dt: float, clock_s: float) -> None:
        # fire side
        mill_limit = 1.0 - 0.15 * effects.mill - effects.mill_blockage
        coal_command = valves["coal"] / 100.0 * COAL_MAX * max(0.0, mill_limit) if self.fuel else 0.0
        self.coal += (coal_command - self.coal) * dt / (40.0 if self.fuel else 8.0)
        self.air += (valves["damper"] / 100.0 * AIR_MAX - self.air) * dt / 15.0
        burn = min(1.0, max(0.0, self.oxygen / 1.5))  # fuel-rich fires lose heat
        excess = 1.0 - 0.006 * max(0.0, self.oxygen - oxygen_curve(self.power))
        self.heat += (self.coal * burn * excess - self.heat) * dt / 30.0
        self.evaporation = 0.974 * max(self.heat, 0.0) ** 1.3

        # steam side
        turbine_steam = STEAM_VALVE * valves["governor"] / 100.0 * self.pressure if self.turbine_latched else 0.0
        bypass = 0.0 if self.breaker else min(900.0, max(0.0, self.pressure - 6.2) * 400.0)  # to the condenser when off the grid
        relief = max(0.0, self.pressure - 18.8) * 3000.0
        self.steam, self.bypass = turbine_steam, bypass
        out = turbine_steam + bypass + relief + effects.leak
        before = self.pressure
        self.pressure = max(0.1, self.pressure + (self.evaporation - out - 0.6 * self.pressure) * dt / 26000.0)
        rate = (self.pressure - before) / dt
        self.pressure_rate += (rate - self.pressure_rate) * dt / 10.0

        # drum water
        feed_max = FEED_MAX * (1.0 - 0.25 * effects.pump)
        self.feed += (valves["feedwater"] / 100.0 * feed_max - self.feed) * dt / 6.0
        blowdown = 60.0 if self.level_mass > 100.0 and not self.breaker else 0.0  # drains a flooded drum once off the grid
        self.level_mass += (self.feed - out - blowdown - 0.6 * self.pressure) / 3600.0 / 0.027 * dt
        self.level_mass = min(600.0, max(-600.0, self.level_mass))
        self.swell = -4000.0 * self.pressure_rate

        # steam temperature
        self.spray += (valves["spray"] / 100.0 * SPRAY_MAX - self.spray) * dt / 8.0
        if self.coal > 20.0:
            mismatch = (self.evaporation - out) / max(out, 300.0)
            free = 575.0 + 60.0 * max(-0.5, min(0.5, mismatch)) + 2.0 * (self.oxygen - oxygen_curve(self.power))
            target = min(620.0, free - 0.135 * self.spray * 1300.0 / max(turbine_steam, 600.0))
            if not self.breaker:
                target = min(target, 500.0)
            lag = 90.0
        else:
            target, lag = 200.0, 14400.0
        self.steam_temperature += (target - self.steam_temperature) * dt / lag

        # condenser
        ambient = 18.0 + 3.0 * math.sin(2.0 * math.pi * clock_s / 86400.0)
        self.cw_in += (ambient - self.cw_in) * dt / 600.0
        self.cooling += (valves["cooling"] - self.cooling) * dt / 10.0
        flow = max(0.02, self.cooling / 100.0) * 26.0  # m3/s
        rejected = (turbine_steam + bypass) / 3600.0 * 2100.0  # MW
        rise = rejected / (flow * 4.19)
        self.cw_out += (self.cw_in + rise - self.cw_out) * dt / 20.0
        terminal = 5.0 * (turbine_steam + bypass) / 1300.0 * (1.0 + 3.5 * effects.fouling)
        target_kpa = min(101.0, saturation_kpa(min(100.0, self.cw_in + rise + terminal)))
        self.condenser_pressure += (target_kpa - self.condenser_pressure) * dt / 25.0

        # turbine and generator
        gross = power_from(turbine_steam) * (1.0 - 0.008 * (self.condenser_pressure - 6.5)) * (1.0 - 0.04 * effects.turbine)
        gross = max(0.0, gross)
        if self.breaker:
            self.power += (gross - self.power) * dt / 4.0
            self.speed += (3000.0 - self.speed) * dt
        else:
            self.power = 0.0
            drag = 3.0 * (self.speed / 3000.0) ** 2 + 0.3
            self.speed = max(0.0, self.speed + (gross / RATED_MW * 3000.0 / 14.0 - drag * 0.6) * dt)
        load = self.power / RATED_MW
        self.bearing += (45.0 + 33.0 * self.speed / 3000.0 + 8.0 * load + 35.0 * effects.turbine - self.bearing) * dt / 180.0
        self.winding += (40.0 + 60.0 * load * load + 12.0 * load + 45.0 * effects.generator - self.winding) * dt / 400.0
