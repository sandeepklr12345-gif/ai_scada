"""The simulated plant's generator step-up transformer: electrical path, thermal model and cooler groups.

This module holds the true state only. Readings with noise, alarms, trips and faults belong to the engine; the cooling
monitor never imports this module. Every number is in ``config/simulated_transformer.json``, with its source.

Thermal model: the IEC 60076-7 differential equations (top oil, and the two-part hot-spot gradient that overshoots after
a load step). Each first-order part is stepped exactly, as an exponential with the inputs held over the step, so
1-second steps (live) and 1-minute steps (study) give the same temperatures. Cooling capacity ``c`` is the natural share
plus each running group's share times its effectiveness. The steady top-oil rise is the rated rise times
((1 + R K^2) / (1 + R) / c)^x, and the oil time constant grows as 1/c (for x = 1 this is the heat balance
C dT/dt = loss - G (T - ambient) with G proportional to c). The hot-spot gradient does not depend on the coolers.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

SETTINGS = Path(__file__).resolve().parents[2] / "config" / "simulated_transformer.json"
DAY_S = 86400.0
SETTLE_DAYS = 3.0  # over 20 oil time constants with group 1 running, nearly 10 with natural cooling alone
SPREAD_KEYS = ("top_oil_rise_k", "hot_spot_gradient_k", "oil_time_constant_min", "winding_time_constant_min", "load_loss_kw",
               "natural_cooling")


def load_settings() -> Dict[str, Any]:
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Effects:
    """What the instructor's faults do to the true transformer. Groups are numbered from 1."""

    failed: Tuple[int, ...] = ()  # commanded, but give no running signal
    effectiveness: Tuple[float, ...] = (1.0, 1.0, 1.0, 1.0)  # share of each group's heat removal still working
    supply_lost: bool = False  # the coolers' supply: no group runs
    top_oil_sensor_k: float = 0.0  # the top-oil reading's error; the oil is unchanged


HEALTHY = Effects()


def fault_effects(cfg: Mapping[str, Any], shares: Mapping[str, float]) -> Effects:
    """The effects of the instructor's faults in ``cfg["faults"]``, each at its share of full effect (0 to 1)."""
    f, s = cfg["faults"], lambda name: shares.get(name, 0.0)
    effectiveness = [1.0] * int(cfg["groups"])
    if s("cooler_blocked"):
        g = f["cooler_blocked"]["group"] - 1
        effectiveness[g] *= 1.0 - (1.0 - f["cooler_blocked"]["effectiveness"]) * s("cooler_blocked")
    fouled = 1.0 - f["radiator_fouling"]["loss"] * s("radiator_fouling")
    return Effects(failed=(f["cooler_fails"]["group"],) if s("cooler_fails") else (),
                   effectiveness=tuple(e * fouled for e in effectiveness),
                   supply_lost=bool(s("cooler_supply_lost")),
                   top_oil_sensor_k=f["top_oil_sensor_drift"]["k"] * s("top_oil_sensor_drift"))


@dataclass(frozen=True)
class Electrical:
    aux_mw: float = 0.0
    input_mw: float = 0.0  # into the transformer from the generator side
    loss_mw: float = 0.0
    export_mw: float = 0.0  # to the grid; input = export + loss whenever energised
    loading: float = 0.0  # MVA over rating


def electrical(cfg: Mapping[str, Any], gross_mw: float, energised: bool, on_grid: bool) -> Electrical:
    """On the grid: the auxiliary load is taken before the transformer, the rest goes through it. Energised but off the
    grid (before synchronising): the generator supplies the core loss only. Magnetising current is not modelled."""
    if not (energised or on_grid):
        return Electrical()
    core = cfg["core_loss_kw"] / 1000.0
    if not on_grid:
        return Electrical(input_mw=core, loss_mw=core)
    aux = cfg["aux_fixed_mw"] + cfg["aux_share"] * gross_mw
    power = gross_mw - aux
    k = abs(power) / cfg["power_factor"] / cfg["rating_mva"]
    loss = core + cfg["load_loss_kw"] / 1000.0 * k * k
    return Electrical(aux, power, loss, power - loss, k)


def loss_ratio(cfg: Mapping[str, Any], k: float) -> float:
    """Total loss at loading k over total loss at rated loading: (1 + R k^2) / (1 + R)."""
    r = cfg["load_loss_kw"] / cfg["core_loss_kw"]
    return (1.0 + r * k * k) / (1.0 + r)


def steady_top_oil_rise(cfg: Mapping[str, Any], k: float, capacity: float, energised: bool = True) -> float:
    return cfg["top_oil_rise_k"] * (loss_ratio(cfg, k) / capacity) ** cfg["x"] if energised else 0.0


def hot_spot_rise(cfg: Mapping[str, Any], k: float) -> float:
    """Steady hot spot over top oil."""
    return cfg["hot_spot_gradient_k"] * k ** cfg["y"]


def ageing_rate(hot_spot_c: float, cfg: Mapping[str, Any]) -> float:
    """IEC 60076-7 relative ageing of paper that is not thermally upgraded: 1 at the reference, doubling per step."""
    return 2.0 ** ((hot_spot_c - cfg["ageing_reference_c"]) / cfg["ageing_doubling_k"])


def _decay(dt: float, tau: float) -> float:
    return math.exp(-dt / tau)


class Air:
    """Air temperature at the transformer, with the sun on the tank and the wind. Without ``rng`` only the yearly and
    daily cycles remain: no weather, no sun, no wind."""

    def __init__(self, cfg: Mapping[str, Any], rng: Optional[random.Random], clock_s: float) -> None:
        self.a, self.h, self.rng = cfg["air"], cfg["hidden"], rng
        self.weather = rng.gauss(0.0, self.a["weather_k"]) if rng else 0.0
        self.wind_z = rng.gauss(0.0, 1.0) if rng else 0.0
        self.day = -1
        self.clear = False
        self._new_day(clock_s)

    def _new_day(self, clock_s: float) -> None:
        day = int(clock_s // DAY_S)
        if day != self.day:
            self.day = day
            self.clear = bool(self.rng and self.rng.random() < self.h["clear_day_share"])

    def advance(self, dt: float, clock_s: float) -> None:
        if self.rng is None:
            return
        self._new_day(clock_s)
        a = _decay(dt, self.a["weather_hours"] * 3600.0)
        self.weather = a * self.weather + math.sqrt(1.0 - a * a) * self.a["weather_k"] * self.rng.gauss(0.0, 1.0)
        w = _decay(dt, self.h["wind_hours"] * 3600.0)
        self.wind_z = w * self.wind_z + math.sqrt(1.0 - w * w) * self.rng.gauss(0.0, 1.0)

    def air_c(self, clock_s: float) -> float:
        a = self.a
        day_of_year = a["start_day"] + clock_s / DAY_S
        hour = clock_s / 3600.0 % 24.0
        return (a["mean_c"] + a["season_k"] * math.cos(2 * math.pi * (day_of_year - a["season_peak_day"]) / 365.25)
                + a["day_k"] * math.cos(2 * math.pi * (hour - a["day_peak_hour"]) / 24.0) + self.weather)

    def sun_k(self, clock_s: float) -> float:
        """Extra temperature of the sunlit tank: zero before 07:00 and after 19:00, highest at 13:00, on clear days."""
        if not self.clear:
            return 0.0
        return self.h["sun_k"] * max(0.0, math.sin(math.pi * (clock_s / 3600.0 % 24.0 - 7.0) / 12.0))

    def wind(self) -> float:
        """0 (still) to 1 (windy); always 0 without ``rng``."""
        return 0.5 * (1.0 + math.tanh(self.wind_z)) if self.rng else 0.0


class Transformer:
    """True state of the transformer. ``rng`` adds the disturbances the monitor is never told (weather, sun, wind,
    sensor and meter offsets); ``spread`` also varies the thermal values by up to the configured share (study runs).
    It starts where its own cooler control would have brought it under the given conditions (see ``_settle``), because
    the oil takes hours to settle."""

    def __init__(self, cfg: Optional[Mapping[str, Any]] = None, rng: Optional[random.Random] = None, spread: bool = False,
                 clock_s: float = 0.0, gross_mw: float = 0.0, energised: bool = False, on_grid: bool = False) -> None:
        c = dict(cfg or load_settings())
        h = c["hidden"]
        if spread and rng is not None:
            for key in SPREAD_KEYS:
                c[key] = c[key] * (1.0 + rng.uniform(-h["spread"], h["spread"]))
        self.cfg = c
        self.n = int(c["groups"])
        self.standby = int(c["standby"]["group"]) - 1
        self.share = (1.0 - c["natural_cooling"]) / c["duty_groups"]
        if rng is None:
            self.offsets = {"top_oil": 0.0, "winding": 0.0, "air": 0.0, "meter_in": 0.0, "meter_out": 0.0}
        else:
            low, high = h["air_sensor_offset_k"]
            self.offsets = {"top_oil": rng.uniform(-h["top_oil_offset_k"], h["top_oil_offset_k"]),
                            "winding": rng.uniform(-h["winding_offset_k"], h["winding_offset_k"]),
                            "air": rng.uniform(low, high),
                            "meter_in": rng.uniform(-h["meter_gain"], h["meter_gain"]),
                            "meter_out": rng.uniform(-h["meter_gain"], h["meter_gain"])}
        self.air = Air(c, rng, clock_s)
        self.commanded: List[bool] = [False] * self.n
        self.running: List[bool] = [False] * self.n
        self._waiting = [0.0] * self.n  # seconds commanded without a running signal
        self.aged_hours = 0.0
        self.clock_s = clock_s
        self._settle(clock_s, gross_mw, energised, on_grid)

    # ---- state

    @property
    def ambient_c(self) -> float:
        """What the tank feels: air plus sun. The air sensor sees the air only."""
        return self.air.air_c(self.clock_s) + self.air.sun_k(self.clock_s)

    @property
    def hot_spot_c(self) -> float:
        return self.top_oil_c + self.h1 - self.h2

    def capacity(self, effects: Effects = HEALTHY) -> float:
        removed = sum(self.share * effects.effectiveness[g] for g in range(self.n) if self.running[g])
        return (self.cfg["natural_cooling"] + removed) * (1.0 + self.cfg["hidden"]["wind_cooling"] * self.air.wind())

    def groups(self) -> List[Dict[str, Any]]:
        return [{"group": g + 1, "commanded": self.commanded[g], "running": self.running[g], "standby": g == self.standby}
                for g in range(self.n)]

    def instruments(self, effects: Effects = HEALTHY) -> Dict[str, float]:
        """What the meters and sensors read, before the engine adds their random noise."""
        e, o = self.elec, self.offsets
        return {
            "gt_input_mw": e.input_mw * (1.0 + o["meter_in"]),
            "gt_export_mw": e.export_mw * (1.0 + o["meter_out"]),
            "aux_mw": e.aux_mw,
            "gt_load_pct": 100.0 * e.loading,
            "gt_top_oil_c": self.top_oil_c + o["top_oil"] + effects.top_oil_sensor_k,
            "gt_winding_c": self.hot_spot_c + o["winding"],  # thermal image with its own oil bulb
            "gt_air_c": self.air.air_c(self.clock_s) + o["air"],
            "gt_coolers_running": float(sum(self.running)),
            "gt_coolers_mismatch": float(sum(c and not r for c, r in zip(self.commanded, self.running))),
        }

    # ---- one step

    def advance(self, dt: float, clock_s: float, gross_mw: float, energised: bool, on_grid: bool, effects: Effects = HEALTHY) -> None:
        """``clock_s`` is the time at the end of the step, as the engine counts it."""
        self.clock_s = clock_s
        self.air.advance(dt, clock_s)
        self.elec = electrical(self.cfg, gross_mw, energised, on_grid)
        live = energised or on_grid
        self._control(dt, live, effects)
        self._heat(dt, live, effects)
        self.aged_hours += ageing_rate(self.hot_spot_c, self.cfg) * dt / 3600.0

    oil_capacity_ratio = 1.0

    def _heat(self, dt: float, live: bool, effects: Effects) -> None:
        c, k = self.cfg, self.elec.loading
        capacity = self.capacity(effects)
        oil_tau_s = c["oil_time_constant_min"] * 60.0 * self.oil_capacity_ratio
        target = self.ambient_c + steady_top_oil_rise(c, k, capacity, live)
        self.top_oil_c = target + (self.top_oil_c - target) * _decay(dt, c["k11"] * c["oil_time_constant_min"] * 60.0 / capacity * self.oil_capacity_ratio)
        rise = hot_spot_rise(c, k)
        h1, h2 = c["k21"] * rise, (c["k21"] - 1.0) * rise
        self.h1 = h1 + (self.h1 - h1) * _decay(dt, c["k22"] * c["winding_time_constant_min"] * 60.0)
        self.h2 = h2 + (self.h2 - h2) * _decay(dt, oil_tau_s / c["k22"])

    def _control(self, dt: float, live: bool, effects: Effects) -> None:
        """The plant's automatic cooler control, from its own oil and winding contacts (the true temperatures)."""
        c, oil, winding, band = self.cfg, self.top_oil_c, self.hot_spot_c, self.cfg["hysteresis_k"]
        if not live:
            self.commanded = [False] * self.n
        else:
            self.commanded[0] = True
            for stage in c["staging"]:
                g = stage["group"] - 1
                if oil >= stage["top_oil_c"] or winding >= stage["winding_c"]:
                    self.commanded[g] = True
                elif oil < stage["top_oil_c"] - band and winding < stage["winding_c"] - band:
                    self.commanded[g] = False
        self._signals(dt, effects)
        s, rule = self.standby, c["standby"]
        lost = any(self._waiting[g] >= rule["changeover_s"] for g in range(self.n) if g != s)
        if live and (lost or winding >= rule["winding_c"]):
            self.commanded[s] = True
        elif not live or (not lost and winding < rule["winding_c"] - band):
            self.commanded[s] = False
        self._signals(0.0, effects, only=s)

    def _signals(self, dt: float, effects: Effects, only: Optional[int] = None) -> None:
        for g in range(self.n) if only is None else (only,):
            self.running[g] = self.commanded[g] and not effects.supply_lost and (g + 1) not in effects.failed
            self._waiting[g] = self._waiting[g] + dt if self.commanded[g] and not self.running[g] else 0.0

    def _settle(self, clock_s: float, gross_mw: float, energised: bool, on_grid: bool) -> None:
        """Start where the plant's own cooler control would have brought it. From cold, the oil and the cooler stages run
        forward for SETTLE_DAYS at these conditions held fixed (the air, sun and wind of ``clock_s``), in exact 1-minute
        steps. That ends at the steady state or, where the 5 K hysteresis makes a stage switch on and off (with one group
        the oil passes the switch-on point, with one more it falls below the switch-off point), at a point on that slow
        cycle. Solving for a steady state instead jumps between all stages and none in that case."""
        self.elec = electrical(self.cfg, gross_mw, energised, on_grid)
        live = energised or on_grid
        rise = hot_spot_rise(self.cfg, self.elec.loading)
        self.h1, self.h2 = self.cfg["k21"] * rise, (self.cfg["k21"] - 1.0) * rise
        self.top_oil_c = self.ambient_c
        for _ in range(int(SETTLE_DAYS * DAY_S / 60.0)):
            self._control(60.0, live, HEALTHY)
            self._heat(60.0, live, HEALTHY)
        self._control(0.0, live, HEALTHY)  # the start is a state its control keeps
