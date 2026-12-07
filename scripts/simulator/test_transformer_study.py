"""The cooling study's machinery (plan step 4): runs made again from their keys, the replay held to the monitor, the
scoring definitions, and the tune, freeze and read-once test stages on a small protocol with its own seed.

None of these runs is a tuning or test run of the declared protocol: they use the seed 'unit-test'."""

from __future__ import annotations

import copy
import json
import math

import numpy as np
import pytest

from scripts.simulator import transformer as X
from scripts.simulator import transformer_monitor as M
from scripts.simulator import transformer_runs as R
from scripts.simulator import transformer_study as S


def small(protocol=None):
    """The declared protocol's design, shortened: 18-day runs, the fault on day 16, one run per fault level."""
    p = copy.deepcopy(protocol or R.load_protocol())
    p["seed"] = "unit-test"
    p["runs"]["days"] = 18
    p["runs"]["fault_start_day"] = [15.0, 15.5]
    p["runs"]["stops"] = {**p["runs"]["stops"], "count": [1, 1], "days": [3, 12]}
    p["faults"] = {"radiator_fouling": {"levels": [0.3], "sets": "", "ramp_days": [0.5, 0.5]},
                   "cooler_blocked": {"levels": [0.9], "sets": "", "ramp_days": [0, 0]},
                   "top_oil_sensor_drift": {"levels": [10], "sets": "", "ramp_days": [0.1, 0.1]},
                   "cooler_fails": {"levels": [1], "sets": "", "ramp_days": [0, 0]}}
    p["sets"] = {"tuning": {"healthy": 1, "per_fault_level": 1}, "test": {"healthy": 1, "per_fault_level": 1}}
    p["demo"] = {**p["demo"], "key": "unit-test:demo", "fault_start_day": 15.5, "hours_from_day": 15, "hours_to_day": 17}
    return p


def test_the_declared_design_has_the_planned_counts_and_levels():
    p = R.load_protocol()
    assert p["sets"]["tuning"] == {"healthy": 40, "per_fault_level": 10} and p["sets"]["test"] == {"healthy": 60, "per_fault_level": 20}
    assert R.kinds(p) == [("radiator_fouling", 0.1), ("radiator_fouling", 0.2), ("radiator_fouling", 0.3),
                          ("cooler_blocked", 0.5), ("cooler_blocked", 0.7), ("cooler_blocked", 0.9),
                          ("top_oil_sensor_drift", 3.0), ("top_oil_sensor_drift", 6.0), ("top_oil_sensor_drift", 10.0),
                          ("cooler_fails", 1.0)]
    assert [r["id"] for r in p["pass_rules"]] == [1, 2, 3, 4] and p["monitor"]["cusum_k"] == 0.5
    tuning, test = R.specs(p, "tuning"), R.specs(p, "test")
    assert len(tuning) == 140 and len(test) == 260 and not {s.key for s in tuning} & {s.key for s in test}
    for s in tuning + test:
        assert 0 <= s.start_day <= 365 and 1 <= len(s.stops) <= 2
        if s.fault is None:
            assert s.fault_start_s is None
        else:
            assert 16 * R.DAY_S <= s.fault_start_s <= 33 * R.DAY_S and s.fault_start_s % 60 == 0
            low, high = p["faults"][s.fault]["ramp_days"]
            assert low * R.DAY_S <= s.ramp_s <= high * R.DAY_S
            assert s.fault_start_s + s.ramp_s < p["runs"]["days"] * R.DAY_S


def test_a_run_is_made_again_from_its_key_and_gives_the_monitor_readings_only():
    p = small()
    s = R.specs(p, "test")[2]
    a, truth = R.make(s, p)
    b, _ = R.make(s, p)
    assert R.digest(a) == R.digest(b) and len(a) == 18 * 1440
    assert all(set(r) <= M.INPUT_KEYS for r in a)
    assert truth.fault_start_s == s.fault_start_s and np.all(np.diff(truth.aged_hours) >= 0)


def test_a_fault_run_and_its_healthy_twin_agree_until_the_fault_starts():
    p = small()
    s = R.spec(p, "twin", "cooler_blocked", 0.9)
    twin = R.Spec(s.key, None, 0.0, s.start_day, s.stops, None, 0.0)
    faulty, _ = R.make(s, p)
    healthy, _ = R.make(twin, p)
    i = int(s.fault_start_s // 60)
    assert faulty[:i] == healthy[:i]
    assert np.mean([r["gt_top_oil_c"] for r in faulty[i + 600:]]) > np.mean([r["gt_top_oil_c"] for r in healthy[i + 600:]]) + 2.0


def test_the_fault_levels_set_the_transformer():
    base = X.load_settings()
    for fault, level, check in (("radiator_fouling", 0.2, lambda c: c["faults"]["radiator_fouling"]["loss"] == 0.2),
                                ("cooler_blocked", 0.9, lambda c: c["faults"]["cooler_blocked"]["effectiveness"] == pytest.approx(0.1)),
                                ("top_oil_sensor_drift", 6.0, lambda c: c["faults"]["top_oil_sensor_drift"]["k"] == 6.0)):
        cfg = R.settings_for(base, R.Spec("k", fault, level, 100.0, (), 0.0, 0.0))
        assert check(cfg) and cfg["air"]["start_day"] == 100.0
    assert base["faults"]["cooler_blocked"]["effectiveness"] == 0.3  # the settings themselves are untouched


@pytest.mark.parametrize("fault,level", [("cooler_blocked", 0.9), ("top_oil_sensor_drift", 10.0), ("cooler_fails", 1.0)])
def test_the_replay_gives_what_the_monitor_gives_at_those_thresholds(fault, level):
    """One pass with thresholds out of reach, replayed, equals a monitor run with the thresholds, minute by minute."""
    p = small()
    s = R.spec(p, f"replay:{fault}", fault, level)
    records, _ = R.make(s, p)
    settings = {"cusum_k": 0.5, "sensor_k": 0.5, "cusum_cap": 1.1, "cusum_h": 150.0, "sensor_h": 40.0,
                "lowered_top_oil_c": 62.0, "lowered_winding_c": 80.0}
    cfg = X.load_settings()
    cfg["monitor"] = {**cfg["monitor"], **{k: v for k, v in settings.items() if k != "cusum_cap"}}
    live = M.Monitor(None, cfg)
    views = [live.update(r) for r in records]
    out_of_reach = copy.deepcopy(cfg)
    out_of_reach["monitor"].update(cusum_h=math.inf, sensor_h=math.inf, lowered_top_oil_c=math.inf, lowered_winding_c=math.inf)
    once = M.Monitor(None, out_of_reach)
    replayed = M.replay(M.trace([once.update(r) for r in records]), settings, live.plate)
    assert list(replayed["status"]) == [v["status"] for v in views]
    for d in M.DETECTORS:
        assert list(replayed[d]) == [v["detectors"][d] is not None for v in views], d
    assert replayed["D2"].any() or replayed["sensor"].any() or replayed["D1"].any()


def test_episodes_false_alarms_and_detection_follow_the_definitions():
    o = S.Observed.__new__(S.Observed)
    o.t = np.arange(1, 601) * 60.0
    o.healthy = o.t <= 300 * 60.0
    o.spec = R.Spec("k", "cooler_blocked", 0.9, 0.0, (), 300 * 60.0, 0.0)
    on = np.zeros(600, dtype=bool)
    on[[10, 11, 50, 150, 290, 295, 299]] = True  # 10, 11 and 50 are one episode (gaps under an hour); 150; 290 to 299
    on[[320, 500]] = True  # 320 is within an hour of 299, so it is not new; 500 is the detection
    false, detect = o.score(on)
    assert list(o.episodes(on) / 60) == [11.0, 151.0, 291.0, 501.0]
    assert false == 3 and detect == 501 * 60.0


def test_the_bounds():
    assert S.upper95(0, 1860) == pytest.approx(2.9957 / 1860, rel=1e-3)  # about 1 in 620 days
    low, high = S.clopper_pearson(16, 20)
    assert 0.56 < low < 0.57 and 0.94 < high < 0.95 and S.clopper_pearson(0, 20)[0] == 0.0 and S.clopper_pearson(20, 20)[1] == 1.0


def test_tune_freezes_then_the_test_reads_once_and_refuses_changes(tmp_path):
    p = small()
    protocol = tmp_path / "protocol.json"
    protocol.write_text(json.dumps(p), encoding="utf-8")
    frozen, report = tmp_path / "frozen.json", tmp_path / "report.json"
    card = S.tune(protocol, frozen, processes=1)
    c = card["chosen"]
    assert c["cusum_h"] in S.grids(p)["d2"] and c["sensor_h"] in S.grids(p)["sensor"]
    assert c["lowered_top_oil_c"] == 90 - c["lowered_k"] and card["hashes"]["protocol"] == S.sha256(protocol)
    assert len(card["runs"]) == 5 and all(len(r["digest"]) == 64 for r in card["runs"])
    with pytest.raises(SystemExit):
        S.tune(protocol, frozen, processes=1)  # frozen once
    result = S.test(protocol, frozen, report, processes=1)
    assert [r["id"] for r in result["pass_rules"]] == [1, 2, 3, 4] and result["claim"] in ("PASSED", "FAILED", "A LOWERED FIXED ALARM DOES AS WELL")
    assert result["sanity_D1_fails_within_a_minute"] is True
    assert report.exists() and report.with_suffix(".md").exists() and len(result["runs"]) == 5
    assert {"healthy", "blocked"} == set(result["demo"]) and len(result["demo"]["blocked"]["hours"]) == 48
    with pytest.raises(SystemExit):
        S.test(protocol, frozen, report, processes=1)  # read once
    report.unlink()
    protocol.write_text(json.dumps({**p, "name": "changed"}), encoding="utf-8")
    with pytest.raises(SystemExit):
        S.test(protocol, frozen, report, processes=1)  # changed since the freeze
