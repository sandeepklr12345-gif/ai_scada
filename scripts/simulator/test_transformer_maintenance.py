"""Prediction uses only the oil estimate. Compare against later engine alarms."""

import pytest

from scripts.simulator.engine import Engine
from scripts.simulator.transformer_live import Cooling
from scripts.simulator.transformer_maintenance import SpillForecast


@pytest.mark.parametrize("power", [350, 550])
@pytest.mark.parametrize("seed", [17, 23, 31])
def test_forecast_precedes_spill_with_stale_export(power, seed):
    engine = Engine(power=power, seed=seed)
    live = Cooling(engine, seed, enabled=False)

    def advance(seconds):
        for _ in range(seconds):
            engine.step()
            live.watch(engine)
        return live.show(engine)["spill_forecast"]

    assert advance(90)["status"] == "steady"
    assert live.show(engine)["spill_forecast"]["seconds_to_limit"] is None
    engine.command("fault", {"fault": "gt_export_meter_stale", "on": True})
    engine.command("fault", {"fault": "gt_oil_leak", "on": True})
    assert advance(30)["seconds_to_limit"] is None
    prediction = advance(30)
    assert prediction["status"] == "rising"
    assert prediction["rate_kg_h"] == pytest.approx(3.6)
    assert prediction["seconds_to_limit"] == 190
    assert "gt_access_area_spill" not in engine.alarms
    assert advance(189)["seconds_to_limit"] == 1
    assert advance(1)["status"] == "reached"
    assert engine.alarms["gt_access_area_spill"]["state"] == "ACTIVE"
    engine.command("fault", {"fault": "gt_oil_leak", "on": False})
    assert advance(1)["status"] == "reached"


def test_stop_restart_and_data_gaps_cancel_countdown():
    forecast = SpillForecast(0.5)
    for second in range(61):
        forecast.update(second, second * 0.002)
    assert forecast.view()["seconds_to_limit"] == 190
    forecast.update(61, 0.12)
    assert forecast.view()["status"] == "steady"
    forecast.update(62, 0.122)
    assert forecast.view()["seconds_to_limit"] is None
    forecast.update(65, 0.128)
    assert forecast.view()["status"] == "collecting"
    for invalid in (None, float("nan"), -1, float("inf")):
        forecast.update(66, invalid)
        assert forecast.view()["status"] == "missing"
