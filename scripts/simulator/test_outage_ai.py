"""The declared rows, measures and pass rules of the outage AI, and the model file that is served."""

import json

import numpy as np
import pytest

from scripts.simulator import outage_ai as A
from scripts.simulator.advice import Oracle, level_of
from scripts.simulator.engine import TAGS
from scripts.simulator.lives import INPUTS, columns, load_protocol
from scripts.simulator.wear import MACHINES

P = load_protocol()


def data_set(tmp_path, left, ended, hours):
    c = columns()
    rows = np.ones((len(left), len(c)), dtype=np.float32)
    rows[:, c.index("pump_remaining")], rows[:, c.index("pump_ended")], rows[:, c.index("pump_hours")] = left, ended, hours
    np.savez_compressed(tmp_path / "x.npz", rows=rows, columns=np.array(c))
    return A.Rows("x", P, tmp_path)


def test_only_rows_whose_answer_is_known_are_used(tmp_path):
    d = data_set(tmp_path, left=[100, 100, 9000, 9000, 700], ended=[1, 0, 1, 0, 0], hours=[0] * 5)
    left, known = d.remaining("pump")
    assert left.tolist() == [100, 100, 8760, 8760, 700] and known.tolist() == [True, False, True, True, False]
    ends, seen = d.outage("pump", 168)
    assert ends.tolist() == [True, False, False, False, False] and seen.tolist() == [True, False, True, True, True]
    assert d.outage("pump", 720)[1].tolist() == [True, False, True, True, False]


def test_inputs_are_readings_and_the_baseline_reads_hours_only(tmp_path):
    d = data_set(tmp_path, [1], [1], [1234])
    assert d.readings.shape == (1, len(INPUTS)) and set(INPUTS) == set(TAGS) - {"load_target"}
    assert d.hours("pump").tolist() == [[1234.0]]


def test_average_life_is_the_mean_minus_the_hours_and_a_share_per_tenth(tmp_path):
    d = data_set(tmp_path, left=[50, 50, 9000, 9000], ended=[1, 0, 1, 0], hours=[10_000, 10_000, 0, 0])
    b = A.AverageLife(9000.0, 8760.0).fit(d, "pump", [168])
    assert b.remaining(d.hours("pump")).tolist() == [0, 0, 8760, 8760]
    assert b.outage(np.array([[10_000.0], [0.0]]))[:, 0].tolist() == [1.0, 0.0]  # the row cut short at 50 h is left out


class Fixed:
    def __init__(self, value):
        self.value = value

    def predict(self, x):
        return np.full(len(x), float(self.value))

    def predict_proba(self, x):
        return np.tile([1 - self.value, self.value], (len(x), 1))


def test_a_range_is_ordered_and_capped_and_a_longer_horizon_is_never_less_likely():
    m = A.Model(8760, [168, 720])
    m.hours, m.chance, m.stretch = [Fixed(900), Fixed(800), Fixed(9000)], [Fixed(0.4), Fixed(0.1)], 3.0
    low, mid, high = m.remaining(np.zeros((1, 1)))[0]
    assert low <= mid <= high == 8760
    assert m.outage(np.zeros((1, 1)))[0].tolist() == [0.4, 0.4]


def test_the_range_is_stretched_to_cover_80_percent_below_the_cap(tmp_path):
    left = np.linspace(1, 2001, 400)
    d = data_set(tmp_path, left, np.ones(400), np.zeros(400))
    m = A.Model(8760, [168])
    m.hours = [Fixed(700), Fixed(1000), Fixed(1300)]
    m.calibrate(d, "pump", d.hours("pump"))
    band = m.remaining(d.hours("pump"))
    assert np.mean((band[:, 0] <= left) & (left <= band[:, 2])) == pytest.approx(0.8, abs=0.02)


def scores(mae=1.0, b168=0.1, b720=0.1, cover=0.8):
    return {"ai": {"mae_hours": mae, "brier_168": b168, "brier_720": b720, "range_coverage": cover},
            "hours": {"mae_hours": 2.0, "brier_168": 0.2, "brier_720": 0.2}, "average_life": {"mae_hours": 3.0, "brier_168": 0.15, "brier_720": 0.3}}


@pytest.mark.parametrize("change,passes", [({}, True), ({"mae": 2.0}, False), ({"b168": 0.15}, False), ({"b720": 0.25}, False), ({"cover": 0.69}, False), ({"cover": 0.91}, False)])
def test_a_machine_passes_only_if_it_beats_both_baselines_on_everything(change, passes):
    j = A.judge(scores(**change), [168, 720])
    assert (A.verdict(j, j) != "FAILED") is passes


def test_the_out_of_range_set_is_judged_as_strictly():
    good, narrow, worse = (A.judge(scores(**c), [168, 720]) for c in ({}, {"cover": 0.3}, {"mae": 2.5}))
    assert A.verdict(good, good) == "PASSED" and {A.verdict(good, narrow), A.verdict(good, worse)} == {"PASSED_INSIDE_RANGE"} and A.verdict(narrow, good) == "FAILED"


def test_the_test_sets_are_read_once(tmp_path):
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="read once"):
        A.test(report_path=tmp_path / "report.json")


def test_proposal_levels():
    def found(mid, week, month):
        return {"chance": {"168": week, "720": month}, "remaining": {"middle": mid}}
    assert [level_of(found(*f)) for f in ((5000, 0.0, 0.1), (5000, 0.0, 0.5), (700, 0.0, 0.0), (5000, 0.5, 0.9), (100, 0.0, 0.0))] == ["NONE", "SOON", "SOON", "NOW", "NOW"]


@pytest.mark.skipif(not A.REPORT.exists(), reason="the model is not tested yet")
class TestServedModel:
    def test_report_model_and_protocol_belong_together(self):
        report, card = (json.loads(p.read_text(encoding="utf-8")) for p in (A.REPORT, A.CARD))
        assert report["model_sha256"] == card["model_sha256"] == A.sha256(A.MODEL)
        assert report["protocol_sha256"] == card["protocol_sha256"] == A.sha256(A.PROTOCOL)
        assert "says nothing about a real plant" in report["note"] and "says nothing about a real plant" in card["note"]
        for m in MACHINES:
            checks = [A.judge(report["machines"][m][n]["scores"], P["targets"]["outage_hours"]) for n in A.TEST_SETS]
            assert report["machines"][m]["verdict"] == A.verdict(*checks)

    def test_a_worn_machine_is_seen_and_a_failed_one_falls_back_to_its_hours(self):
        from scripts.simulator.lives import steady
        from scripts.simulator.wear import symptoms
        o = Oracle()
        assert o.missing is None
        hours = {m: 100.0 for m in MACHINES}
        new = o.assess(steady(440.0, symptoms({m: 0.05 for m in MACHINES})), hours)
        worn = o.assess(steady(440.0, symptoms({**{m: 0.05 for m in MACHINES}, "turbine": 0.99})), hours)
        assert new["turbine"]["remaining"]["middle"] > 8000 and worn["turbine"]["remaining"]["middle"] < 2000
        assert "turbine" in " ".join(r["tag"] for r in worn["turbine"]["reasons"])
        o.verdicts["turbine"] = "FAILED"
        again = o.assess(steady(440.0, symptoms({**{m: 0.05 for m in MACHINES}, "turbine": 0.99})), hours)["turbine"]
        assert again["basis"] == "HOURS" and again["reasons"] == [] and again["remaining"]["middle"] > 8000
