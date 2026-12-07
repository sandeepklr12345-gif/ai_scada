import pytest

from scripts.simulator.transformer_losses import LiveTransformer


def test_loss_conserves_power_and_heats_winding_but_meter_error_does_neither():
    normal, faulty, biased = (LiveTransformer() for _ in range(3))
    faulty.resistance_share = biased.meter_bias_share = 1
    for t in range(60, 1201, 60):
        for unit in (normal, faulty, biased):
            unit.advance(60, t, 440, True, True)
    extra = faulty.elec.loss_mw - normal.elec.loss_mw
    assert extra > 0
    assert normal.elec.export_mw - faulty.elec.export_mw == pytest.approx(extra)
    assert faulty.elec.input_mw == pytest.approx(faulty.elec.loss_mw + faulty.elec.export_mw)
    assert faulty.elec.loading == normal.elec.loading
    assert faulty.top_oil_c > normal.top_oil_c and faulty.hot_spot_c > normal.hot_spot_c
    assert biased.elec == normal.elec and biased.top_oil_c == normal.top_oil_c
    assert biased.instruments()["gt_export_mw"] < normal.instruments()["gt_export_mw"]
    faulty.advance(1, 1201, 0, False, False)
    assert faulty.elec.export_mw == faulty.elec.loss_mw == 0


def test_less_oil_accelerates_heating_and_cooling_in_the_live_engine():
    from scripts.simulator.engine import Engine
    from scripts.simulator.transformer_live import Cooling

    full, low = Engine(seed=4), Engine(seed=4)
    monitor = Cooling(low, 4)
    low.gt_oil.mass_kg *= 0.95
    assert not monitor.show(low)["thermal_model_extrapolated"]
    for initial_c, heating in ((25, True), (95, False)):
        for e in (full, low):
            e.gt.top_oil_c = initial_c
            e.step()
        assert full.gt.elec == low.gt.elec
        if heating:
            assert initial_c < full.gt.top_oil_c < low.gt.top_oil_c
        else:
            assert initial_c > full.gt.top_oil_c > low.gt.top_oil_c
    assert low.gt.oil_capacity_ratio == pytest.approx(0.97)
    low.gt_oil.mass_kg = 0
    low.step()
    assert low.gt.oil_capacity_ratio == pytest.approx(0.97)
    assert monitor.show(low)["thermal_model_extrapolated"]
