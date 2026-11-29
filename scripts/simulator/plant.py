"""Lumped, non-reheat condensing cycle with IF97 steam properties.

Mass in kg, stored energy in kJ, heat rates in kW. Existing tag interfaces use
MPa, Celsius, t/h and MW. No extraction stages or real-unit calibration are
claimed. See docs/simulator_physics.md for boundaries and assumptions.
"""
from __future__ import annotations
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from scripts.simulator import thermodynamics as T

COAL_MAX, AIR_MAX, STEAM_VALVE, FEED_MAX, SPRAY_MAX = 360.0, 560.0, 115.0, 2200.0, 500.0
RATED_MW = 600.0

# What Plant.advance hands to the Rust module (rust/steam, plant_advance) and reads back, in its order.
FAST_STATE = ('pressure', 'pressure_rate', 'steam_temperature', 'free_temperature', 'steam', 'spray', 'feed', 'coal',
              'heat', 'air', 'mass', 'drum_u', 'superheater_u', 'level_mass', 'swell', 'evaporation', 'bypass',
              'relief', 'blowdown', 'overflow', 'leak', 'cooling', 'cw_in', 'cw_out', 'condenser_pressure',
              'condenser_temperature', 'speed', 'power', 'electrical_mw', 'bearing', 'winding')
FAST_VALVES = ('coal', 'damper', 'feedwater', 'spray', 'governor', 'cooling')
FAST_CFG = ('feedwater_c', 'free_steam_c', 'boiler_efficiency', 'fuel_lhv_kj_kg', 'maximum_spray_mass_fraction',
            'minimum_inventory_kg', 'superheater_capacity_kj_k', 'boiler_loss_kw_k', 'ambient_c', 'drum_volume_m3',
            'overflow_volume_fraction', 'drum_wall_capacity_kj_k', 'initial_water_mass_kg', 'inventory_kg_per_mm',
            'turbine_isentropic_efficiency', 'generator_efficiency', 'cooling_flow_m3_s', 'cooling_density_kg_m3',
            'cooling_cp_kj_kg_k', 'condenser_ua_kw_k', 'condenser_capacity_kj_k')
FAST_BALANCE = ('mass_in_kg_s', 'mass_out_kg_s', 'mass_residual_kg', 'energy_net_kw', 'energy_residual_kj',
                'useful_heat_kw', 'boiler_loss_kw', 'furnace_storage_kw', 'condenser_in_kw', 'condenser_out_kw',
                'condenser_storage_kw', 'shaft_kw')

@lru_cache(maxsize=1)
def physics_defaults():
    return json.loads((Path(__file__).resolve().parents[2] / 'config/simulated_plant.json').read_text(encoding='utf-8'))['physics']


def feed_state(pressure, cfg=None):
    cfg = cfg or physics_defaults()
    # External heater outlet is subcooled even during low-pressure startup.
    return T.state_pt(pressure, min(cfg['feedwater_c'], T.boiling_c(pressure * 1000) - 5))


def steam_for(power, pressure=None, temperature=538.0, condenser=6.5, cfg=None, wear=0.0):
    cfg = cfg or physics_defaults()
    if power <= 0:
        return 0.0
    pressure = pressure if pressure is not None else pressure_curve(power)
    fast = T.fast_function('steam_for')
    if fast is not None:
        found = fast(power, pressure, temperature, condenser, cfg['turbine_isentropic_efficiency'],
                               cfg['generator_efficiency'], wear)
        if found is not None:
            return found
    work = T.expansion(pressure, temperature, condenser, cfg['turbine_isentropic_efficiency']*(1-0.04*wear))[2]
    return T.tonnes_hour(power * 1000 / (cfg['generator_efficiency'] * work)) if work > 0 else 0.0


def power_from(steam, pressure=13.568, temperature=538.0, condenser=6.5, cfg=None, wear=0.0):
    cfg = cfg or physics_defaults()
    work = T.expansion(pressure, temperature, condenser, cfg['turbine_isentropic_efficiency']*(1-0.04*wear))[2]
    return T.kg_s(max(0.0, steam)) * work * cfg['generator_efficiency'] / 1000


def coal_for(steam, pressure=13.568, temperature=538.0, cfg=None):
    cfg = cfg or physics_defaults()
    fast = T.fast_function('coal_for')
    if fast is not None:
        found = fast(steam, pressure, temperature, cfg['feedwater_c'], cfg['boiler_efficiency'], cfg['fuel_lhv_kj_kg'])
        if found is not None:
            return found
    dh = T.state_pt(pressure, temperature).h - feed_state(pressure,cfg).h
    return max(0.0, steam) * max(0.0, dh) / (cfg['boiler_efficiency']*cfg['fuel_lhv_kj_kg'])


def spray_for(steam, pressure, temperature, cfg=None):
    cfg = cfg or physics_defaults()
    fast = T.fast_function('spray_for')
    if fast is not None:
        found = fast(steam, pressure, temperature, cfg['free_steam_c'], cfg['feedwater_c'])
        if found is not None:
            return found
    hot = T.state_pt(pressure, cfg['free_steam_c']).h
    target = T.state_pt(pressure, temperature).h
    cold = feed_state(pressure,cfg).h
    return max(0.0, steam * (hot-target)/(hot-cold))


saturation_kpa = T.saturation_kpa

def pressure_curve(power: float) -> float:
    """Sliding pressure (MPa), the line of the real week, held at 17."""
    return min(17.0, 0.0292 * power + 0.72)


def oxygen_curve(power: float) -> float:
    return min(8.2, max(3.6, 13.35 - 0.0167 * power))


def lambda_of(oxygen: float) -> float:
    return 21.0 / (21.0 - min(20.0, oxygen))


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
    """True values; instrumentation and protective logic remain in the engine."""

    def __init__(self, power: float, cfg=None) -> None:
        self.cfg = dict(cfg or physics_defaults())
        c = self.cfg
        for key in ('boiler_efficiency','turbine_isentropic_efficiency','generator_efficiency',
                    'pump_efficiency','motor_efficiency','motor_power_factor'):
            if not 0 < c[key] <= 1:
                raise ValueError(f'{key} must be in (0, 1]')
        for key in ('drum_volume_m3','initial_water_mass_kg','drum_wall_capacity_kj_k',
                    'superheater_capacity_kj_k','condenser_capacity_kj_k',
                    'condenser_ua_kw_k','fuel_lhv_kj_kg','motor_voltage_v'):
            if not math.isfinite(c[key]) or c[key] <= 0:
                raise ValueError(f'{key} must be finite and positive')
        self.pressure = pressure_curve(power)
        self.pressure_rate = 0.0
        self.steam_temperature = 538.0
        self.free_temperature = c['free_steam_c']
        self.steam = steam_for(power, cfg=c)
        self.spray = spray_for(self.steam, self.pressure, 538, c)
        self.feed = self.steam - self.spray
        self.coal = coal_for(self.steam, self.pressure, cfg=c)
        self.heat = self.coal  # t/h fuel-equivalent furnace heat delivery state
        self.air = self.coal * lambda_of(oxygen_curve(power))
        self.mass = c['initial_water_mass_kg']
        self.drum_u = T.drum_energy(self.pressure,self.mass,c['drum_volume_m3'],c['drum_wall_capacity_kj_k'])
        self.superheater_u = c['superheater_capacity_kj_k'] * self.free_temperature
        self.level_mass = self.swell = 0.0
        self.evaporation = self.steam - self.spray
        self.bypass = self.relief = self.blowdown = self.overflow = self.leak = 0.0
        self.cooling, self.cw_in, self.cw_out = 70.0, 18.0, 28.0
        self.condenser_pressure = 6.5
        self.condenser_temperature = T.boiling_c(6.5)
        self.cooling_temperature = 28.0
        self.speed, self.power = 3000.0, power
        self.electrical_mw = power
        self.breaker = self.turbine_latched = self.fuel = True
        self.bearing, self.winding = 78.0, 92.0
        self.balance = {}

    @property
    def oxygen(self):
        if self.coal < 5.0:
            return 20.9
        return min(20.9,max(0.0,21*(1-self.coal/max(self.air,1))))

    @property
    def level(self):
        return self.level_mass + self.swell

    def advance(self, valves, effects, dt, clock_s):
        if not math.isfinite(dt) or not 0 < dt <= 1:
            raise ValueError('Plant step must be finite and in (0, 1] seconds')
        if any(not math.isfinite(v) or not 0 <= v <= 100 for v in valves.values()):
            raise ValueError('Valve positions must be finite percentages')
        fast = T.fast_function('plant_advance')
        if fast is not None:
            c, e = self.cfg, effects
            found = fast([getattr(self, k) for k in FAST_STATE], bool(self.breaker), bool(self.turbine_latched),
                                       bool(self.fuel), [valves[k] for k in FAST_VALVES],
                                       [e.leak, e.fouling, e.turbine, e.generator, e.pump, e.mill, e.mill_blockage],
                                       dt, clock_s, [c[k] for k in FAST_CFG])
            if found is not None:
                state, balance = found
                for key, value in zip(FAST_STATE, state):
                    setattr(self, key, value)
                self.exhaust_h = state[-1]
                self.balance = dict(zip(FAST_BALANCE, balance))
                return
        self._advance_python(valves, effects, dt, clock_s)

    def _advance_python(self, valves, effects, dt, clock_s):
        """The same step in Python: without the Rust module, or where it hands a state back."""
        c = self.cfg
        before_m, before_u = self.mass, self.drum_u + self.superheater_u
        old_pressure = self.pressure
        sat = T.saturated(self.pressure)
        ts, hf, hg = sat[0]-273.15, sat[1], sat[2]
        fw = feed_state(self.pressure,c).h
        # Actuator and furnace lags retained. E_furnace = Q_delivered * 30 s;
        # dE_furnace/dt = Q_useful - Q_delivered (explicit Euler).
        mill_limit = max(0.0,1-0.15*effects.mill-effects.mill_blockage)
        command = valves['coal']/100*COAL_MAX*mill_limit if self.fuel else 0.0
        self.coal += (command-self.coal)*dt/(40 if self.fuel else 8)
        self.air += (valves['damper']/100*AIR_MAX-self.air)*dt/15
        burn = min(1.0,max(0.0,self.oxygen/1.5))
        excess = max(0.0,1-0.006*max(0.0,self.oxygen-oxygen_curve(self.power)))
        q_scale = c['boiler_efficiency']*c['fuel_lhv_kj_kg']/3.6
        q = self.heat*q_scale
        self.heat += (self.coal*burn*excess-self.heat)*dt/30
        self.feed += (valves['feedwater']/100*FEED_MAX*(1-.25*effects.pump)-self.feed)*dt/6
        self.spray += (valves['spray']/100*SPRAY_MAX-self.spray)*dt/8
        # No spray is admitted with no outlet steam; the valve state itself
        # is retained, but actual injection is bounded by flow (no flooding SH).
        turbine = STEAM_VALVE*valves['governor']/100*self.pressure if self.turbine_latched else 0.0
        bypass = 0.0 if self.breaker else min(900.0,max(0.0,self.pressure-6.2)*400)
        relief = max(0.0,self.pressure-18.8)*3000
        leak = max(0.0,effects.leak)
        out = turbine+bypass+relief+leak
        self.spray = min(self.spray,c['maximum_spray_mass_fraction']*out)
        drum_out = max(0.0,out-self.spray)
        # Available inventory bound: no creation of water at empty-drum limits.
        available = max(0.0,self.mass-c['minimum_inventory_kg'])/dt + T.kg_s(self.feed)
        scale = min(1.0, available/max(T.kg_s(drum_out),1e-12))
        turbine, bypass, relief, leak = (v*scale for v in (turbine,bypass,relief,leak))
        self.spray *= scale
        out = turbine+bypass+relief+leak
        drum_out = out-self.spray
        self.steam,self.bypass,self.relief,self.leak = turbine,bypass,relief,leak
        self.blowdown = 60.0 if self.level_mass > 100 and not self.breaker else 0.0
        self.blowdown = min(self.blowdown, max(0.0,(available-T.kg_s(drum_out))*3.6))
        # Fraction of useful furnace heat going to the superheater, determined
        # by the assumed dry outlet design temperature and IF97 enthalpies.
        design_h = T.state_pt(self.pressure,c['free_steam_c']).h
        fraction = max(0.0,min(1.0,(design_h-hg)/(design_h-fw)))
        q_sh = q*fraction
        free_h = T.state_pt(self.pressure,max(ts+0.01,self.free_temperature)).h
        sh_to_steam = T.kg_s(drum_out)*(free_h-hg)
        self.superheater_u += (q_sh-sh_to_steam)*dt
        self.free_temperature = self.superheater_u/c['superheater_capacity_kj_k']
        # At shutdown the wall can be colder than saturated steam: it absorbs
        # heat until saturation, rather than admitting liquid to the turbine.
        if self.free_temperature < ts+0.01:
            correction = c['superheater_capacity_kj_k']*(ts+0.01-self.free_temperature)
            self.superheater_u += correction
            q_sh += correction/dt  # drawn from drum; no energy is created
            self.free_temperature = ts+0.01
        if out > 1e-9:
            mixed_h = (drum_out*free_h+self.spray*fw)/out
            self.steam_temperature = T.state_ph(self.pressure,mixed_h).T-273.15
        else:
            mixed_h = free_h
            self.steam_temperature = self.free_temperature
        loss = c['boiler_loss_kw_k']*max(0.0,ts-c['ambient_c'])
        self.mass += T.kg_s(self.feed-drum_out-self.blowdown)*dt
        self.drum_u += (q-q_sh-loss+T.kg_s(self.feed)*fw-T.kg_s(drum_out)*hg-T.kg_s(self.blowdown)*hf)*dt
        self.overflow = 0.0
        # Explicit liquid overflow boundary in a grossly flooded vessel, not
        # a clamp of the level reading or an unreported inventory deletion.
        max_mass = c['overflow_volume_fraction']*c['drum_volume_m3']/sat[5]
        if self.mass > max_mass:
            spill = self.mass-max_mass
            self.mass -= spill
            self.drum_u -= spill*hf
            self.overflow = spill/dt*3.6
        self.pressure = T.drum_pressure(self.drum_u,self.mass,c['drum_volume_m3'],c['drum_wall_capacity_kj_k'])
        rate = (self.pressure-old_pressure)/dt
        self.pressure_rate += (rate-self.pressure_rate)*dt/10
        self.level_mass = (self.mass-c['initial_water_mass_kg'])/c['inventory_kg_per_mm']
        self.swell = -4000*self.pressure_rate
        drain_heat = T.kg_s(self.blowdown+self.overflow)*(hf-fw)
        self.evaporation = max(0.0,q-loss-drain_heat)/max(1.0,mixed_h-fw)*3.6  # steady potential only
        mass_net = T.kg_s(self.feed+self.spray-out-self.blowdown-self.overflow)
        energy_net = q-loss+T.kg_s(self.feed+self.spray)*fw-T.kg_s(out)*mixed_h-T.kg_s(self.blowdown+self.overflow)*hf
        self.balance = {'mass_in_kg_s':T.kg_s(self.feed+self.spray),
                        'mass_out_kg_s':T.kg_s(out+self.blowdown+self.overflow),
                        'mass_residual_kg':self.mass-before_m-mass_net*dt,
                        'energy_net_kw':energy_net,'energy_residual_kj':self.drum_u+self.superheater_u-before_u-energy_net*dt,
                        'useful_heat_kw':q,'boiler_loss_kw':loss,
                        'furnace_storage_kw':self.coal*burn*excess*q_scale-q}
        # Turbine uses the same inlet state as the exported steam, no second eta.
        hin,hout,work = T.expansion(old_pressure,self.steam_temperature,self.condenser_pressure,c['turbine_isentropic_efficiency']*(1-.04*effects.turbine), enthalpy=mixed_h)
        self.exhaust_h = hout
        gross = T.kg_s(turbine)*work*c['generator_efficiency']/1000
        self.electrical_mw = gross if self.breaker else 0.0  # open breaker exports no electricity
        # Condenser: one thermal store and finite UA. The hotwell is saturated,
        # no inventory accumulation is assumed (condensate out equals steam in).
        hc = T.saturated(self.condenser_pressure/1000)[1]
        rejected = T.kg_s(turbine)*(hout-hc)+T.kg_s(bypass)*(hin-hc)
        ambient = 18+3*math.sin(2*math.pi*clock_s/86400)
        self.cw_in += (ambient-self.cw_in)*dt/600
        self.cooling += (valves['cooling']-self.cooling)*dt/10
        flow = max(0.0,self.cooling/100)*c['cooling_flow_m3_s']*c['cooling_density_kg_m3']
        capacity_flow = flow*c['cooling_cp_kj_kg_k']
        ua = c['condenser_ua_kw_k']/(1+3.5*effects.fouling)
        conductance = capacity_flow*(-math.expm1(-ua/capacity_flow)) if capacity_flow > 1e-9 else 0.0
        removed = conductance*max(0.0,self.condenser_temperature-self.cw_in)
        self.cw_out = self.cw_in+removed/capacity_flow if capacity_flow > 1e-9 else self.cw_in
        self.condenser_temperature += (rejected-removed)*dt/c['condenser_capacity_kj_k']
        self.condenser_pressure = T.saturation_kpa(self.condenser_temperature)
        self.balance.update(condenser_in_kw=rejected,condenser_out_kw=removed,
                            condenser_storage_kw=rejected-removed,shaft_kw=T.kg_s(turbine)*work)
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
