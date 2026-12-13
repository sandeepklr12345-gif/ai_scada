"""The maintenance outlook must use measured rates and discard unreliable intervals."""

import pytest

from scripts.simulator.transformer import ageing_rate, load_settings
from scripts.simulator.transformer_maintenance import ThermalOutlook


@pytest.mark.parametrize("temperature, hours", [(92, 12), (98, 24), (104, 48)])
def test_constant_winding_temperature(temperature, hours):
    trend = ThermalOutlook()
    rate = ageing_rate(temperature, load_settings())
    for second in range(300):
        trend.update(second, rate, True)
    assert trend.view(299)["equivalent_hours"] == pytest.approx(hours)
    assert trend.view(299)["status"] == ("accelerated" if hours > 24 else "normal")


def test_variable_temperature_invalid_readings_and_recovery():
    trend = ThermalOutlook()
    cfg = load_settings()
    for second in range(300):
        trend.update(second, ageing_rate(92 if second < 150 else 104, cfg), True)
    # Equal time at half and double rate gives 30 hours, despite a mean of 98 C.
    assert trend.view(299)["equivalent_hours"] == pytest.approx(30)
    assert trend.view(300)["status"] == "unavailable"
    trend.update(300, 1.0, False)
    assert trend.view(300)["status"] == "unavailable"
    for second in range(301, 601):
        trend.update(second, 1.0, True)
    assert trend.view(600)["equivalent_hours"] == 24
    trend.update(602, 1.0, True)
    assert trend.view(602)["status"] == "collecting"
    trend.update(603, float("nan"), True)
    assert trend.view(603)["status"] == "unavailable"


def test_live_readings_and_low_inventory():
    from scripts.simulator.engine import Engine
    from scripts.simulator.transformer_live import Cooling

    engine = Engine(seed=9, power=550)
    live = Cooling(engine, seed=9)
    live.ready(live.prepare())
    for _ in range(480):
        engine.step()
        live.watch(engine)
    assert live.show(engine)["thermal_outlook"]["equivalent_hours"] > 0
    engine.step()
    assert live.show(engine)["thermal_outlook"]["status"] == "unavailable"
    assert live.show(engine)["spill_forecast"]["status"] == "missing"
    live.watch(engine)
    engine.gt_oil.mass_kg *= 0.9
    engine.step()
    live.watch(engine)
    assert live.show(engine)["thermal_outlook"]["status"] == "unavailable"
