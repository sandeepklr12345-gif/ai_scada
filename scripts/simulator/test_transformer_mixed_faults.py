"""Combined transformer faults across loss and spill monitoring."""

import pytest

from scripts.simulator.engine import Engine


@pytest.mark.parametrize("power", [350, 550])
def test_spill_alarm_survives_stale_meter_and_electrical_recovery(power):
    engine = Engine(power=power, seed=5)
    engine.step(60)
    last_export = engine.tags["gt_export_mw"]
    for fault in ("gt_export_meter_stale", "gt_export_meter_bias", "gt_oil_leak"):
        engine.command("fault", {"fault": fault, "on": True})

    engine.step(300)
    assert engine.tags["gt_export_mw"] == last_export
    assert engine.tags["gt_export_age_s"] == 300
    for alarm in ("gt_meter_stale", "gt_oil_in_tray", "gt_access_area_spill"):
        assert engine.alarms[alarm]["state"] == "ACTIVE"
    assert "gt_loss_unexplained" not in engine.alarms
    spill = engine.tags["gt_access_area_oil_kg"]
    assert spill > 0

    for fault in ("gt_oil_leak", "gt_export_meter_stale"):
        engine.command("fault", {"fault": fault, "on": False})
    engine.step(1)
    assert engine.tags["gt_export_age_s"] == 0
    assert "gt_loss_unexplained" not in engine.alarms
    engine.step(90)
    assert engine.alarms["gt_meter_stale"]["state"] == "CLEARED"
    assert engine.alarms["gt_loss_unexplained"]["state"] == "ACTIVE"

    engine.command("fault", {"fault": "gt_export_meter_bias", "on": False})
    engine.step(90)
    assert engine.alarms["gt_loss_unexplained"]["state"] == "CLEARED"
    assert engine.alarms["gt_access_area_spill"]["state"] == "ACTIVE"
    assert engine.tags["gt_access_area_oil_kg"] == spill
