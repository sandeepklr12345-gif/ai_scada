"""Engineering invariants independent of the superseded empirical fit."""
import math
import time

import pytest
from iapws import IAPWS97

from scripts.simulator import thermodynamics as T
from scripts.simulator import plant as P
from scripts.simulator.engine import Engine


@pytest.mark.parametrize('pressure,kelvin,h,s', [
    (3.0, 300.0, 115.331273, .392294792),
    (.0035, 700.0, 3335.68375, 10.1749996),
])
def test_if97_release_reference_values(pressure, kelvin, h, s):
    state = T.state_pt(pressure, kelvin-273.15)
    assert state.h == pytest.approx(h, rel=2e-8)
    assert state.s == pytest.approx(s, rel=2e-8)


def test_saturation_and_table_accuracy():
    assert T.saturation_kpa(100) == pytest.approx(101.4179779, rel=1e-8)
    for p in (.001, .0065, .1, 6, 13.568, 17, 20):
        tab = T.saturated(p)
        liquid, vapour = IAPWS97(P=p,x=0), IAPWS97(P=p,x=1)
        assert tab[:3] == pytest.approx([liquid.T,liquid.h,vapour.h], rel=3e-5)
        assert tab[5:7] == pytest.approx([liquid.v,vapour.v], rel=3e-5)
        assert T.boiling_c(T.saturation_kpa(liquid.T-273.15)) == pytest.approx(liquid.T-273.15, abs=1e-7)


def test_enthalpy_inversion_and_explicit_invalid_inventory():
    for pressure in (.1,6,13.568,17):
        for celsius in (400,500,538,620):
            reference = IAPWS97(P=pressure,T=celsius+273.15)
            assert T.state_ph(pressure,reference.h).T == pytest.approx(reference.T,abs=1e-5)
    sat = T.saturated(6)
    assert T.state_ph(6,sat[2]).s == pytest.approx(sat[8])
    assert T.expansion(6,sat[0]-273.15,6.5,.87,enthalpy=sat[2])[2] > 0
    with pytest.raises(ValueError,match='inventory'):
        T.drum_pressure(1,-1,400,150000)
    with pytest.raises(ValueError,match='envelope'):
        T.drum_pressure(1e15,180000,400,150000)


def test_units_inverse_and_single_turbine_efficiency():
    assert T.kg_s(3600) == 1000
    assert T.tonnes_hour(1000) == 3600
    cfg = P.physics_defaults()
    inlet = IAPWS97(P=17,T=811.15)
    ideal = IAPWS97(P=.0065,s=inlet.s)
    hin,hout,work = T.expansion(17,538,6.5,.87)
    assert hin == pytest.approx(inlet.h)
    assert hout == pytest.approx(inlet.h-.87*(inlet.h-ideal.h),abs=.01)
    assert work == pytest.approx(hin-hout)
    for power in (280,440,600):
        pressure = P.pressure_curve(power)
        steam = P.steam_for(power)
        assert P.power_from(steam,pressure) == pytest.approx(power)
        coal = P.coal_for(steam,pressure)
        useful = T.kg_s(coal)*cfg['fuel_lhv_kj_kg']*cfg['boiler_efficiency']
        assert useful == pytest.approx(T.kg_s(steam)*(T.state_pt(pressure,538).h-P.feed_state(pressure).h))


def test_pump_current_uses_pressure_head_and_motor_efficiency():
    c = P.physics_defaults()
    expected = (100*(14+1-.5)*1e6/IAPWS97(P=.5,T=413.15).rho/.8
                /(math.sqrt(3)*6600*.9*.96))
    assert T.pump_current(360,14,c) == pytest.approx(expected)
    assert T.pump_current(0,14,c) == 0


def test_balances_with_spray_leak_bypass_and_blowdown():
    p = P.Plant(440)
    p.breaker = False
    p.level_mass = 110
    valves = dict(coal=50,damper=60,governor=50,feedwater=60,spray=20,cooling=60)
    for n in range(120):
        old_c = p.condenser_temperature
        p.advance(valves,P.Effects(leak=50,fouling=.2),.5,n*.5)
        assert abs(p.balance['mass_residual_kg']) < 1e-7
        assert abs(p.balance['energy_residual_kj']) < 1e-5
        assert p.cfg['condenser_capacity_kj_k']*(p.condenser_temperature-old_c)/.5 == pytest.approx(p.balance['condenser_storage_kw'],abs=1e-6)
        cw = p.cooling/100*p.cfg['cooling_flow_m3_s']*p.cfg['cooling_density_kg_m3']*p.cfg['cooling_cp_kj_kg_k']*(p.cw_out-p.cw_in)
        assert cw == pytest.approx(p.balance['condenser_out_kw'])
    assert p.spray > 0 and p.bypass > 0 and p.leak > 0


def test_zero_flow_and_invalid_inputs():
    p = P.Plant(0)
    p.breaker = p.turbine_latched = p.fuel = False
    for n in range(120):
        p.advance(dict.fromkeys(['coal','damper','governor','feedwater','spray','cooling'],0),P.Effects(),1,n)
    assert p.power == p.electrical_mw == p.steam == p.bypass == p.spray == 0
    assert math.isfinite(p.pressure) and math.isfinite(p.condenser_pressure)
    assert T.expansion(1,100,6.5,.87)[2] == 0  # cold water cannot drive turbine
    for args in ((0,538),(17,float('nan')),(101,538),(17,900)):
        with pytest.raises(ValueError):
            T.state_pt(*args)
    with pytest.raises(ValueError):
        p.advance({},P.Effects(),0,0)


@pytest.mark.parametrize('power',[280,300,440,600])
def test_supported_load_range(power):
    e = Engine(power=power)
    started = time.perf_counter()
    e.step(3600)
    assert e.state == 'RUNNING', e.first_out
    assert abs(e.plant.power-power) < 4
    assert abs(e.plant.level) < 40
    assert 517 < e.plant.steam_temperature < 546
    assert all(math.isfinite(v) for v in e.tags.values())
    assert time.perf_counter()-started < 60  # at least 60x real time


def test_load_changes_without_old_coal_fit_assumption():
    e = Engine()
    for target in (300,460,600,300):
        e.command('setpoint',dict(loop='load',value=target))
        for _ in range(3600):
            e.step()
            assert e.state == 'RUNNING',e.first_out
            assert 290 < e.tags['power'] < 611
            assert 0 < e.plant.coal < P.COAL_MAX
            assert 2.4 < e.tags['oxygen'] < 8.9
            assert 8.5 < e.tags['steam_pressure'] < 18
            assert 517 < e.tags['steam_temperature'] < 546
            assert abs(e.tags['drum_level']) < 40
        assert abs(e.plant.power-target) < 2
