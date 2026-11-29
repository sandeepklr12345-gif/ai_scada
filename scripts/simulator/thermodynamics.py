"""IF97 properties and engineering calculations; MPa, K, kg, s, kJ throughout.

The saturation table is interpolated in log pressure, not an alternative steam
equation. It avoids repeated region solves in the inventory energy inversion.
Invalid states raise ValueError rather than silently becoming ideal-gas steam.

The hot path runs in Rust when the optional ``ai_scada_steam`` module is installed (built from ``rust/steam``; a port
of the same iapws equations, matching to rounding). States it does not cover fall through to the iapws code below,
and without the module everything runs here. ``AI_SCADA_STEAM=python`` forces the Python path.
"""
from functools import lru_cache
import math
import os

import numpy as np
from iapws import IAPWS97
from iapws.iapws97 import _Bound_TP, _Region1, _Region2, _Backward2_T_Ph, _PSat_T, _TSat_P
from types import SimpleNamespace
from scipy.optimize import brentq

MIN_P, MAX_P = 0.000612, 21.0

try:
    import ai_scada_steam as _rust
except ImportError:
    _rust = None
_enabled = _rust is not None and os.environ.get("AI_SCADA_STEAM", "").lower() != "python"
_rust_table = False


def _fast():
    """The Rust module, with the saturation table handed over on first use; None for the Python path."""
    global _rust_table
    if not _enabled:
        return None
    if not _rust_table:
        grid, rows = _saturation_table()
        _rust.set_saturation(float(grid[0]), float(grid[1] - grid[0]), rows.tolist())
        _rust_table = True
    return _rust


def fast_function(name):
    """A function of the Rust module, or None for the Python path (also when an older build of the module lacks it)."""
    fast = _fast()
    return getattr(fast, name, None) if fast is not None else None


def use_rust(on=True):
    """Switch between the Rust and Python paths (for comparisons); returns whether Rust is now in use."""
    global _enabled
    _enabled = bool(on) and _rust is not None
    state_pt.cache_clear()
    state_ph.cache_clear()
    return _enabled


def kg_s(tonnes_hour):
    return tonnes_hour / 3.6


def tonnes_hour(kg_second):
    return kg_second * 3.6


@lru_cache(maxsize=32768)
def state_pt(pressure, celsius):
    if not (math.isfinite(pressure) and math.isfinite(celsius)
            and MIN_P <= pressure <= MAX_P and 0.01 <= celsius <= 800):
        raise ValueError("IF97 simulator state outside 0.000612..21 MPa, 0.01..800 C")
    fast = _fast()
    if fast is not None:
        found = fast.state_pt(pressure, celsius)
        if found is not None:
            h, s, v, cp, x, region = found
            return SimpleNamespace(T=celsius + 273.15, P=pressure, h=h, s=s, v=v, cp=cp, x=x, region=region,
                                   rho=1/v, u=h-pressure*1000*v)
    try:
        temperature = celsius + 273.15
        region = _Bound_TP(temperature, pressure)
        if region in (1, 2):
            values = (_Region1 if region == 1 else _Region2)(temperature, pressure)
            return SimpleNamespace(**values, rho=1/values['v'], u=values['h']-pressure*1000*values['v'])
        return IAPWS97(P=pressure, T=temperature)
    except (NotImplementedError, ValueError) as exc:
        raise ValueError("Invalid IF97 pressure/temperature state") from exc


@lru_cache(maxsize=32768)
def state_ph(pressure, enthalpy):
    if not (math.isfinite(pressure) and math.isfinite(enthalpy) and MIN_P <= pressure <= MAX_P):
        raise ValueError("Invalid IF97 pressure/enthalpy state")
    fast = _fast()
    if fast is not None:
        found = fast.state_ph(pressure, enthalpy)
        if found is not None:
            kind, a, b, c, d = found
            if kind == 0:
                return SimpleNamespace(T=a, h=b, x=c, s=d)
            try:
                return state_pt(pressure, a)
            except ValueError as exc:
                raise ValueError("Invalid IF97 pressure/enthalpy state") from exc
    try:
        sat = saturated(pressure)
        if sat[1] <= enthalpy <= sat[2]:
            quality = (enthalpy-sat[1])/(sat[2]-sat[1])
            return SimpleNamespace(T=sat[0], h=enthalpy, x=quality,
                                   s=sat[7]+quality*(sat[8]-sat[7]))
        if enthalpy > sat[2]:
            temperature = _Backward2_T_Ph(pressure, enthalpy)
            if _Bound_TP(temperature, pressure) == 2:
                for _ in range(2):
                    props = _Region2(temperature, pressure)
                    temperature += (enthalpy-props['h'])/props['cp']
                return state_pt(pressure, temperature-273.15)
        return IAPWS97(P=pressure, h=enthalpy)
    except (NotImplementedError, ValueError) as exc:
        raise ValueError("Invalid IF97 pressure/enthalpy state") from exc


def saturation_kpa(celsius):
    if not math.isfinite(celsius) or not 0.01 <= celsius < 373.946:
        raise ValueError("Saturation temperature outside IF97 liquid/vapour range")
    fast = _fast()
    found = fast.saturation_kpa(celsius) if fast is not None else None
    if found is not None:
        return found
    return _PSat_T(celsius + 273.15) * 1000


def boiling_c(kpa):
    if not math.isfinite(kpa) or not MIN_P*1000 <= kpa <= MAX_P*1000:
        raise ValueError("Saturation pressure outside simulator range")
    fast = _fast()
    found = fast.boiling_c(kpa) if fast is not None else None
    if found is not None:
        return found
    return _TSat_P(kpa / 1000) - 273.15


@lru_cache(maxsize=1)
def _saturation_table():
    grid = np.linspace(math.log(MIN_P), math.log(MAX_P), 4096)
    rows = []
    for p in np.exp(grid):
        liquid, vapour = IAPWS97(P=float(p), x=0), IAPWS97(P=float(p), x=1)
        rows.append((liquid.T, liquid.h, vapour.h, liquid.u, vapour.u,
                     liquid.v, vapour.v, liquid.s, vapour.s))
    return grid, np.array(rows)


def saturated(pressure):
    """T, hf, hg, uf, ug, vf, vg, sf, sg, interpolated from IF97."""
    if not math.isfinite(pressure) or not MIN_P <= pressure <= MAX_P:
        raise ValueError("Drum pressure outside supported two-phase envelope")
    fast = _fast()
    if fast is not None:
        return fast.saturated(pressure)
    grid, rows = _saturation_table()
    position = (math.log(pressure) - grid[0]) / (grid[1] - grid[0])
    i = min(len(grid) - 2, max(0, int(position)))
    fraction = position - i
    return rows[i] + fraction * (rows[i + 1] - rows[i])


def drum_energy(pressure, mass, volume, wall_capacity):
    """Rigid drum fluid internal energy + metal sensible heat, kJ.

    Mv=(V-M*vf)/(vg-vf), U=(M-Mv)*uf+Mv*ug+Cmetal*(Tsat-273.15).
    For a completely liquid or vapour filled vessel the two-phase model is
    invalid: the caller must report it, never clip away mass or energy.
    """
    if not math.isfinite(pressure) or not MIN_P <= pressure <= MAX_P:
        raise ValueError("Drum pressure outside supported two-phase envelope")
    fast = _fast()
    if fast is not None:
        return fast.drum_energy(pressure, mass, volume, wall_capacity)
    t, _, _, uf, ug, vf, vg, _, _ = saturated(pressure)
    vapour = (volume - mass * vf) / (vg - vf)
    return mass * uf + vapour * (ug - uf) + wall_capacity * (t - 273.15)


def drum_pressure(energy, mass, volume, wall_capacity):
    if not all(math.isfinite(x) and x > 0 for x in (energy,mass,volume,wall_capacity)):
        raise ValueError('Invalid drum inventory or stored energy')
    fast = _fast()
    if fast is not None:
        return fast.drum_pressure(energy, mass, volume, wall_capacity, MIN_P, MAX_P)
    try:
        pressure = brentq(lambda p: drum_energy(p, mass, volume, wall_capacity) - energy,
                          MIN_P, MAX_P, xtol=1e-10)
    except ValueError as exc:
        raise ValueError('Drum energy outside supported subcritical IF97 envelope') from exc
    props = saturated(pressure)
    vapour = (volume-mass*props[5])/(props[6]-props[5])
    if not 0 <= vapour <= mass:
        raise ValueError('Drum is no longer two phase; flooded/dry-vessel model required')
    return pressure


def expansion(pressure, celsius, condenser_kpa, efficiency, enthalpy=None):
    """hin, hout, shaft specific work (kJ/kg); eta_is applied exactly once.

    A cold/liquid inlet or non-positive pressure ratio produces no shaft work.
    Exhaust in the wet region is evaluated by the IF97 entropy lever rule.
    """
    inlet = state_pt(pressure, celsius) if enthalpy is None else state_ph(pressure, enthalpy)
    outlet_p = condenser_kpa / 1000
    if not MIN_P <= outlet_p <= MAX_P or not 0 < efficiency <= 1:
        raise ValueError("Invalid condenser pressure or turbine efficiency")
    if inlet.x != 1 or outlet_p >= pressure:
        return inlet.h, inlet.h, 0.0
    fast = _fast()
    found = fast.expansion_wet(outlet_p, inlet.h, inlet.s, efficiency) if fast is not None else None
    if found is not None:
        return found
    _, hf, hg, _, _, _, _, sf, sg = saturated(outlet_p)
    if sf <= inlet.s <= sg:
        hs = hf + (inlet.s - sf) / (sg - sf) * (hg - hf)
    else:
        hs = IAPWS97(P=outlet_p, s=inlet.s).h
    work = max(0.0, efficiency * (inlet.h - hs))
    return inlet.h, inlet.h - work, work


def pump_current(flow_th, pressure_mpa, cfg, wear=0.0):
    """Three-phase motor current. Head is derived from differential pressure.

    No equipment pump curve is claimed. Flow remains the existing actuator
    model. Feed and spray share the modelled pump's electrical demand.
    """
    if flow_th <= 0:
        return 0.0
    fast = fast_function('pump_current')
    if fast is not None:
        found = fast(flow_th, pressure_mpa, [cfg[k] for k in ('pump_suction_mpa', 'pump_suction_c', 'pump_margin_mpa',
                                  'pump_efficiency', 'motor_voltage_v', 'motor_power_factor', 'motor_efficiency')], wear)
        if found is not None:
            return found
    # Pump precedes the external feedwater heater. Its suction liquid must
    # not be assigned the 250 C boiler-inlet temperature at 0.5 MPa.
    suction = state_pt(cfg['pump_suction_mpa'], cfg['pump_suction_c'])
    if suction.x != 0:
        raise ValueError('Feed pump suction must be liquid water')
    rho = suction.rho
    delta_pa = max(0.0, (pressure_mpa + cfg['pump_margin_mpa'] - cfg['pump_suction_mpa']) * 1e6)
    head_m = delta_pa / (rho * 9.80665)
    volume_flow = kg_s(flow_th) / rho
    eta = cfg['pump_efficiency'] * (1 - 0.2 * wear)  # assumed degradation
    shaft_w = rho * 9.80665 * volume_flow * head_m / eta
    return shaft_w / (math.sqrt(3) * cfg['motor_voltage_v'] * cfg['motor_power_factor'] * cfg['motor_efficiency'])
