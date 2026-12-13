"""Conservation checks for every outage combination and live plant transitions."""

from itertools import product

import pytest

from scripts.simulator.grid import DEMAND_MW, FAULTS, Grid, OVERLOAD_SECONDS


@pytest.mark.parametrize("export", [0, 100, 300, 400, 600])
def test_all_network_topologies_conserve_power(export):
    for mask in product((False, True), repeat=len(FAULTS)):
        faults = {fault for fault, down in zip(FAULTS, mask) if down}
        grid = Grid()
        grid.update(export, faults)
        data = grid.view
        losses = sum(data[key] for key in ("line_loss_mw", "station_loss_mw", "feeder_loss_mw"))
        assert export == pytest.approx(data["other_grid_mw"] + losses + data["delivered_mw"])
        assert data["delivered_mw"] + data["unserved_mw"] == pytest.approx(DEMAND_MW)
        for zone in data["zones"]:
            assert 0 <= zone["delivered_mw"] <= zone["demand_mw"] + 1e-9
            if not zone["connected"]:
                assert zone["delivered_mw"] == 0
        if "grid_station" in faults or not any(data["circuits"]) or not export:
            assert data["sent_mw"] == data["delivered_mw"] == losses == 0


def test_load_relief_prevents_trip_and_restoring_both_circuits_resets_it():
    grid = Grid()
    outage = {"grid_line_a"}
    grid.update(420, outage, OVERLOAD_SECONDS - 1)
    assert grid.view["trip_in_s"] == 1
    assert 0 < grid.view["receiving_kv"] < 400
    assert all(0 < zone["end_kv"] < 11 for zone in grid.view["zones"])
    grid.update(420, outage | {"grid_industrial"})
    assert grid.view["trip_in_s"] is None
    assert grid.view["unserved_mw"] == pytest.approx(150)
    for _ in range(OVERLOAD_SECONDS):
        grid.update(420, outage)
    assert grid.tripped and grid.view["sent_mw"] == 0
    grid.update(420, outage, 60)
    assert grid.tripped
    assert grid.view["receiving_kv"] is None
    assert grid.unserved_mwh == pytest.approx((150 + 360 * 60) / 3600)
    energy = grid.unserved_mwh
    grid.update(420, set())
    assert not grid.tripped
    assert grid.view["delivered_mw"] == pytest.approx(360)
    assert grid.unserved_mwh == pytest.approx(energy)


def test_instructor_faults_meter_independence_and_shutdown():
    from scripts.simulator.engine import Engine

    engine = Engine(power=550)
    for fault in ("gt_export_meter_stale", "gt_export_meter_bias", "grid_line_b"):
        engine.command("fault", {"fault": fault, "on": True})
    engine.step(29)
    grid = engine.snapshot()["grid"]
    assert grid["trip_in_s"] == 1
    assert grid["export_mw"] == engine.gt.elec.export_mw
    assert grid["delivered_mw"] == pytest.approx(360)
    engine.step()
    assert engine.snapshot()["grid"]["tripped"]
    engine.command("fault", {"fault": "grid_line_b", "on": False})
    assert engine.snapshot()["grid"]["delivered_mw"] == pytest.approx(360)
    engine.command("emergency_stop", {})
    assert engine.snapshot()["grid"]["export_mw"] == 0
    before = engine.grid.unserved_mwh
    engine.step(10)
    assert engine.grid.unserved_mwh - before == pytest.approx(1)
