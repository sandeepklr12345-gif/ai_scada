"""Tests for the NETL EDX detection study. Synthetic data only: the real files are never read here."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.fault_detection import netl_edx_detection as nd

REPO = Path(__file__).resolve().parents[2]
TAGS = ["A", "B", "C", "D"]
H = 3600


def minutes(n):
    return np.arange(n, dtype=np.int64) * 60


# --------------------------------------------------------------------------- alarms
def test_latch_alarms_starts_a_new_alarm_only_when_the_window_has_closed():
    flags = np.array([0, 600, 20 * H - 60, 20 * H, 20 * H + 60, 45 * H])
    assert nd.latch_alarms(flags, 20 * H).tolist() == [0, 3, 5]


def test_latch_alarms_empty_and_single():
    assert nd.latch_alarms(np.array([], dtype=np.int64), 20 * H).size == 0
    assert nd.latch_alarms(np.array([5]), 20 * H).tolist() == [0]


def test_alarms_for_returns_row_positions_of_the_first_flags():
    times = minutes(10)
    score = np.array([0, 0, 9, 9, 0, 9, 0, 0, 9, 0], float)
    alarms, flagged = nd.alarms_for(times, score, 5.0, 3 / 60)  # 3-minute latch
    assert flagged.tolist() == [2, 3, 5, 8]
    assert alarms.tolist() == [2, 5, 8]


def test_match_incident_window_is_inclusive_and_late_is_separate():
    event = 100 * H
    lead = 10
    alarms = np.array([event - lead * H - 1, event - lead * H, event, event + 1, event + 24 * H, event + 24 * H + 1])
    m = nd.match_incident(alarms[:1], event, lead)
    assert not m["detected"] and m["hours_from_last_alarm_start_to_event"] == pytest.approx(10 + 1 / 3600)
    assert nd.match_incident(alarms[1:2], event, lead)["detected"]          # lower edge in
    assert nd.match_incident(alarms[2:3], event, lead)["detected"]          # event minute in
    after = nd.match_incident(alarms[3:4], event, lead)
    assert not after["detected"] and after["late_alarm"] and after["hours_from_last_alarm_start_to_event"] is None
    assert nd.match_incident(alarms[4:5], event, lead)["late_alarm"]        # +24 h in
    assert not nd.match_incident(alarms[5:6], event, lead)["late_alarm"]    # +24 h and 1 s out
    both = nd.match_incident(alarms[1:4], event, lead)
    assert both["alarm_starts_in_lead_window"] == 2 and both["late_alarm"]


def test_unconfirmed_alarms_are_those_in_no_incident_window():
    events = [100 * H, 300 * H]
    alarms = np.array([0, 95 * H - 1, 95 * H, 110 * H, 124 * H, 124 * H + 1, 297 * H, 400 * H])
    # with a 5 h lead the windows are [95 h, 124 h] and [295 h, 324 h] (the event plus 24 h is the upper edge)
    assert nd.unconfirmed_count(alarms, events, 5) == 4  # 0, 95 h - 1 s, 124 h + 1 s and 400 h


def test_unconfirmed_count_is_zero_without_alarms():
    assert nd.unconfirmed_count(np.array([], dtype=np.int64), [5 * H], 2) == 0


# --------------------------------------------------------------------------- chance context
def brute_hits(alarm_pos, n, windows, shifts):
    out = []
    for s in shifts:
        moved = {(int(p) + int(s)) % n for p in alarm_pos}
        out.append(sum(any(lo <= q <= hi for q in moved) for lo, hi in windows))
    return np.array(out)


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
def test_chance_hits_matches_a_brute_force_circular_shift(seed):
    rng = np.random.default_rng(seed)
    n = 50
    alarms = np.sort(rng.choice(n, size=int(rng.integers(0, 7)), replace=False)).astype(np.int64)
    windows = [(3, 10), (45, 49), (0, 2), (20, 20), (30, 48)]
    shifts = np.arange(n)
    assert nd.chance_hits(alarms, n, windows, shifts).tolist() == brute_hits(alarms, n, windows, shifts).tolist()


def test_chance_hits_shift_zero_is_the_observed_arrangement():
    n, alarms = 100, np.array([10, 60], dtype=np.int64)
    windows = [(5, 12), (55, 58), (90, 99)]
    assert nd.chance_hits(alarms, n, windows, np.array([0]))[0] == 1


def test_chance_hits_skips_empty_windows():
    assert nd.chance_hits(np.array([3], dtype=np.int64), 10, [(5, 4)], np.arange(10)).sum() == 0


def test_chance_p_counts_the_observed_arrangement_itself():
    assert nd.chance_p(3, np.array([0, 3, 4, 2])) == pytest.approx(3 / 5)
    assert nd.chance_p(5, np.zeros(9)) == pytest.approx(1 / 10)


# --------------------------------------------------------------------------- decision
def test_decide_needs_all_three_conditions():
    assert nd.decide(3, 0.01, 0.02)["detection_shown"]
    assert nd.decide(4, 0.05, 0.10)["detection_shown"]                 # both limits are inclusive
    assert not nd.decide(2, 0.001, 0.02)["detection_shown"]            # too few hits
    assert not nd.decide(3, 0.0501, 0.02)["detection_shown"]           # not unlikely enough by chance
    drift = nd.decide(4, 0.0001, 0.1001)
    assert not drift["detection_shown"] and drift["drift_check_failed"] and "drift" in drift["verdict"]
    assert nd.decide(0, 1.0, 0.0)["verdict"].startswith("no demonstrated detection")


# --------------------------------------------------------------------------- detectors
def correlated(n=600, seed=1):
    rng = np.random.default_rng(seed)
    return rng.normal(size=(n, 4)) @ rng.normal(size=(4, 4)) + 3.0


def test_detector_a_residual_equals_the_residual_of_regressing_each_tag_on_the_others():
    x = correlated()
    model = nd.fit_detectors(x, 0.0)
    res = nd.standardised_residuals(model, x)
    z = (x - model["mu"]) / model["sd"]
    for j in range(4):
        others = np.delete(z, j, axis=1)
        coef = np.linalg.lstsq(others, z[:, j], rcond=None)[0]
        r = z[:, j] - others @ coef
        assert np.allclose(res[:, j], r / r.std())


def test_training_scores_average_one_for_both_detectors():
    x = correlated()
    model = nd.fit_detectors(x, 0.001)
    s = nd.scores(model, x)
    assert s["A"].mean() == pytest.approx(1.0, abs=1e-9)
    assert s["B"].mean() == pytest.approx(1.0, abs=1e-12)
    assert np.allclose(nd.standardised_residuals(model, x).std(axis=0), 1.0)


def test_detector_b_is_the_mean_squared_standardised_value():
    x = correlated()
    model = nd.fit_detectors(x, 0.001)
    row = x[:1] + np.array([[0.0, 0.0, 0.0, 10.0]]) * model["sd"]
    z = (row - model["mu"]) / model["sd"]
    assert nd.scores(model, row)["B"][0] == pytest.approx(float((z ** 2).mean()))


def test_detector_a_sees_a_broken_relation_that_b_barely_notices():
    rng = np.random.default_rng(3)
    f = rng.normal(size=2000)
    x = np.column_stack([f, f, -f, 0.5 * f]) + rng.normal(scale=0.05, size=(2000, 4))
    model = nd.fit_detectors(x, 0.001)
    # tag 0 moves against its partners while staying inside its own usual range
    odd = np.array([[1.0, -1.0, 1.0, -0.5]])
    s = nd.scores(model, odd)
    assert s["A"][0] > 50 * s["B"][0]


def test_fit_stops_on_a_constant_training_tag():
    x = correlated()
    x[:, 2] = 0.5
    with pytest.raises(ValueError, match="constant"):
        nd.fit_detectors(x, 0.001)


def test_threshold_is_mean_plus_a_std():
    s = np.array([1.0, 2.0, 3.0, 4.0])
    assert nd.threshold(s, 2.0) == pytest.approx(2.5 + 2 * s.std())


# --------------------------------------------------------------------------- rows
def test_scored_rows_drops_blank_rows_and_stops_on_partly_missing_ones():
    frame = pd.DataFrame({"Timestamp": pd.date_range("2019-01-01", periods=4, freq="min"),
                          "A": [1.0, np.nan, 3.0, 4.0], "B": [1.0, np.nan, 3.0, 4.0]})
    times, x, blank, keep = nd.scored_rows(frame)
    assert blank == 1 and keep.tolist() == [True, False, True, True] and x.shape == (3, 2) and times.size == 3
    frame.loc[2, "B"] = np.nan
    with pytest.raises(ValueError, match="some but not all"):
        nd.scored_rows(frame)


def test_scored_rows_stops_when_time_goes_backwards():
    frame = pd.DataFrame({"Timestamp": pd.to_datetime(["2019-01-01 00:02", "2019-01-01 00:01"]), "A": [1.0, 2.0]})
    with pytest.raises(ValueError, match="time order"):
        nd.scored_rows(frame)


def test_has_data_on_event_day():
    stamps = pd.date_range("2019-01-05", periods=3 * 1440, freq="min")
    t = stamps.to_numpy("datetime64[s]").astype(np.int64)
    t = t[(stamps.date != date(2019, 1, 6))]
    ev = lambda s: int(np.datetime64(s, "s").astype(np.int64))  # noqa: E731
    assert nd.has_data_on_event_day(t, ev("2019-01-05T10:05"))
    assert not nd.has_data_on_event_day(t, ev("2019-01-06T06:30"))
    assert nd.has_data_on_event_day(t, ev("2019-01-07T00:00"))


# --------------------------------------------------------------------------- the whole study on a synthetic plant
PROTOCOL = {
    "declared_utc": "2026-01-01T00:00:00Z",
    "detectors": {"A_cross_tag_residual": {"ridge": 0.001}},
    "threshold": {"a_primary": 4.5, "a_grid": [3.0, 4.5, 6.0]},
    "alarm_rule": {"latching_hours": 1},
    "matching": {"lead_hours_primary": 2, "lead_hours_grid": [1, 2, 3]},
    "sensitivity_grid": {"detectors": ["A", "B"], "a": [3.0, 4.5, 6.0], "lead_hours": [1, 2, 3]},
    "chance_context": {"draws": 500, "seed": 7},
}


# Gaussian noise gives a few chance flags at a = 4.5, which would make "this stretch is quiet" depend on the random stream.
# The tests that need a quiet stretch use a much higher multiplier; the anomalies below sit hundreds of standard deviations out.
QUIET = {**PROTOCOL, "threshold": {"a_primary": 10.0, "a_grid": [8.0, 10.0, 12.0]},
         "sensitivity_grid": {**PROTOCOL["sensitivity_grid"], "a": [8.0, 10.0, 12.0]}}


def world(anomalies=(), blank_day=True, seed=11):
    """A 4-tag plant with one shared signal; the test file is 6000 minutes starting 2019-01-04 11:20."""
    rng = np.random.default_rng(seed)
    m = np.arange(5000 + 6000)
    f = np.sin(2 * np.pi * m / 1440) + 0.5 * np.sin(2 * np.pi * m / 317 + 1)
    x = f[:, None] * np.array([1.0, 0.8, -0.6, 0.5]) + rng.normal(scale=0.05, size=(m.size, 4))
    frame = pd.DataFrame(x, columns=TAGS)
    frame.insert(0, "Timestamp", pd.date_range("2019-01-01", periods=m.size, freq="min"))
    train, test = frame.iloc[:5000].copy(), frame.iloc[5000:].reset_index(drop=True)
    for start, stop, kind in anomalies:
        if kind == "held":       # two tags stuck at a value far from normal
            test.loc[start:stop, ["A", "B"]] = 2.0
        else:                    # one tag jumps
            test.loc[start:stop, "C"] += 3.0
    if blank_day:
        test.loc[test["Timestamp"].dt.date == date(2019, 1, 6), TAGS] = np.nan
    return train, test


def stamp(test, row):
    return str(test.loc[row, "Timestamp"])[:16].replace(" ", "T")


def study(anomalies, rows, extra=(), protocol=QUIET):
    train, test = world(anomalies)
    incidents = [{"observation_id": f"i{k}", "event_time": stamp(test, r)} for k, r in enumerate(rows)] + list(extra)
    return nd.run_study(train, test, incidents, protocol), test


def primary(report):
    p = report["primary"]
    return next(c for c in report["cells"] if (c["detector"], c["a"], c["lead_hours"]) == (p["detector"], p["a"], p["lead_hours"]))


def test_study_detects_an_anomaly_before_an_incident_and_not_a_quiet_one_or_a_late_one():
    report, test = study([(4040, 4110, "held"), (5430, 5445, "jump")], [4120, 1500, 5400],
                         extra=[{"observation_id": "blank", "event_time": "2019-01-06T06:30"}])
    cell = primary(report)
    by_id = {i["observation_id"]: i for i in cell["incidents"]}
    assert by_id["i0"]["detected"] and by_id["i0"]["alarm_starts_in_lead_window"] == 2
    assert not by_id["i1"]["detected"]                                # quiet
    assert not by_id["i2"]["detected"] and by_id["i2"]["late_alarm"]  # the anomaly starts 30 minutes after the event
    assert not by_id["blank"]["detected"] and not by_id["blank"]["data_on_event_day"]
    assert cell["hits_of_4"] == 1 and cell["hits_of_incidents_with_data"] == 1 and cell["incidents_with_data"] == 3
    # the second anomaly starts 21 h 50 min after i0 as well, so i0 also has a late alarm (it is detected and has one)
    assert by_id["i0"]["late_alarm"] and not by_id["i1"]["late_alarm"] and not by_id["blank"]["late_alarm"]
    assert cell["late_alarms"] == 2 and cell["unconfirmed_alarms"] == 0 and cell["test"]["alarms"] == 3
    assert not report["decision"]["detection_shown"]
    assert report["data"]["blank_rows_dropped"] == {"train": 0, "test": 1440}
    assert report["data"]["test_minutes_scored"] == 6000 - 1440


def test_study_reports_every_cell_and_marks_the_primary():
    report, _ = study([(4040, 4110, "held")], [4120], protocol=PROTOCOL)
    cells = report["cells"]
    assert len(cells) == 18
    assert {(c["detector"], c["a"], c["lead_hours"]) for c in cells} == {(d, a, h) for d in "AB" for a in (3.0, 4.5, 6.0) for h in (1, 2, 3)}
    assert report["primary"] == {"detector": "A", "a": 4.5, "lead_hours": 2}
    assert set(report["thresholds"]) == {"A", "B"}
    # a larger multiplier never flags more minutes, and a longer lead never detects fewer incidents
    for det in "AB":
        for h in (1, 2, 3):
            shares = [c["test"]["flagged_minutes"] for a in (3.0, 4.5, 6.0) for c in cells if (c["detector"], c["a"], c["lead_hours"]) == (det, a, h)]
            assert shares == sorted(shares, reverse=True)
        for a in (3.0, 4.5, 6.0):
            hits = [c["hits_of_4"] for h in (1, 2, 3) for c in cells if (c["detector"], c["a"], c["lead_hours"]) == (det, a, h)]
            assert hits == sorted(hits)


def test_study_names_the_tags_that_drive_the_alarm_and_the_flat_share():
    report, _ = study([(4040, 4110, "held")], [4120])
    tags = report["primary_alarm_tags"][0]
    assert tags["alarms_in_window"] == 2 and tags["listed_last"] == 2
    top = {t["tag"] for a in tags["alarms"] for t in a["top_tags"]}
    assert top <= set(TAGS) and all(len(a["top_tags"]) == 3 for a in tags["alarms"])
    share = primary(report)["test"]["share_of_flagged_minutes_with_a_quarter_of_tags_flat"]
    assert share is not None and share > 0       # 71 minutes with two of four tags held


def test_study_can_show_detection_when_every_incident_is_preceded_by_an_alarm():
    rows = [1000, 2000, 4300, 5200]
    anomalies = [(r - 80, r - 20, "jump") for r in rows]
    report, _ = study(anomalies, rows)
    cell = primary(report)
    assert cell["hits_of_4"] == 4 and cell["chance"]["p"] <= 0.05
    assert report["decision"]["detection_shown"] and report["decision"]["verdict"].startswith("detection shown")


def test_study_flags_drift_when_the_test_period_moves_away_from_training():
    train, test = world()
    test[TAGS] = test[TAGS] + 5.0           # the whole test file sits far from training
    report = nd.run_study(train, test, [{"observation_id": "x", "event_time": stamp(test, 3000)}], PROTOCOL)
    assert report["decision"]["drift_check_failed"] and not report["decision"]["detection_shown"]
    assert "drift" in report["decision"]["verdict"]


def test_study_is_deterministic_and_json_serialisable():
    a, _ = study([(4040, 4110, "held")], [4120, 1500])
    b, _ = study([(4040, 4110, "held")], [4120, 1500])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_study_without_any_flag_still_reports_cleanly():
    train, test = world(blank_day=False)
    huge = [1000.0, 2000.0, 3000.0]
    protocol = {**PROTOCOL, "threshold": {"a_primary": 1000.0, "a_grid": huge}, "sensitivity_grid": {**PROTOCOL["sensitivity_grid"], "a": huge}}
    report = nd.run_study(train, test, [{"observation_id": "x", "event_time": stamp(test, 3000)}], protocol)
    for c in report["cells"]:
        assert c["test"]["alarms"] == 0 and c["test"]["flagged_minutes"] == 0 and c["hits_of_4"] == 0
        assert c["test"]["share_of_flagged_minutes_with_a_quarter_of_tags_flat"] is None
        assert c["incidents"][0]["hours_from_last_alarm_start_to_event"] is None and c["unconfirmed_alarms"] == 0
    assert report["primary_alarm_tags"][0]["alarms"] == [] and "drift" not in report["decision"]["verdict"]


# --------------------------------------------------------------------------- the report and the files
def test_markdown_names_the_verdict_each_incident_and_all_cells():
    report, _ = study([(4040, 4110, "held")], [4120, 1500])
    report = {"run_id": "20260101T000000Z-abcdef12", "protocol": {"file": "config/netl_edx_protocol.json", "sha256": "0" * 64, "declared_utc": "x"}, **report}
    md = nd.render_markdown(report)
    assert report["decision"]["verdict"] in md and "i0" in md and "i1" in md
    assert md.count("\n| A | ") + md.count("\n| B | ") == 18
    assert "unconfirmed" in md.lower() and "count out of four" in md


def build_files(tmp_path):
    """Write a miniature copy of the layout the protocol describes and a protocol with matching hashes."""
    folder, root = tmp_path / "unzipped", tmp_path / "repo"
    (folder / "plant_data").mkdir(parents=True)
    (root / "config").mkdir(parents=True)
    (root / "reports" / "data_audit").mkdir(parents=True)
    train, test = world(anomalies=[(4040, 4110, "held")])
    train.to_csv(folder / "plant_data" / "train_data_round.csv", index=False)
    test.to_csv(folder / "plant_data" / "test_data_round.csv", index=False)
    (folder / "plant_data" / "tags.csv").write_text("tag,description\nA,x\n", encoding="utf-8")
    incidents = {"incidents": [{"observation_id": "i0", "event_time": stamp(test, 4120)}]}
    (root / "config" / "netl_edx_incidents.json").write_text(json.dumps(incidents), encoding="utf-8")
    (root / "reports" / "data_audit" / "netl_edx_audit.json").write_text("{}", encoding="utf-8")

    def spec(path):
        raw = path.read_bytes()
        return {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    inputs = {
        "train": {"file": "plant_data/train_data_round.csv", **spec(folder / "plant_data" / "train_data_round.csv")},
        "test": {"file": "plant_data/test_data_round.csv", **spec(folder / "plant_data" / "test_data_round.csv")},
        "tags": {"file": "plant_data/tags.csv", **spec(folder / "plant_data" / "tags.csv")},
        "incidents": {"file": "config/netl_edx_incidents.json", "sha256": spec(root / "config" / "netl_edx_incidents.json")["sha256"]},
        "audit": {"file": "reports/data_audit/netl_edx_audit.json", "sha256": spec(root / "reports" / "data_audit" / "netl_edx_audit.json")["sha256"]},
    }
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps({**PROTOCOL, "inputs": inputs}), encoding="utf-8")
    return folder, root, protocol_path


def test_main_writes_exactly_two_reports_with_no_local_path(tmp_path):
    folder, root, protocol_path = build_files(tmp_path)
    out = tmp_path / "out"
    assert nd.main(["--folder", str(folder), "--protocol", str(protocol_path), "--root", str(root), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["netl_edx_detection.json", "netl_edx_detection.md"]
    raw = (out / "netl_edx_detection.json").read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["protocol"]["sha256"] == hashlib.sha256(protocol_path.read_bytes()).hexdigest()
    assert report["run_id"].endswith(hashlib.sha256(Path(nd.__file__).read_bytes()).hexdigest()[:8])
    assert len(report["cells"]) == 18 and set(report["inputs_verified"]) >= {"plant_data/train_data_round.csv", "config/netl_edx_incidents.json"}
    for text in (raw, (out / "netl_edx_detection.md").read_text(encoding="utf-8")):
        assert str(tmp_path) not in text and "\\Users\\" not in text and "unzipped" not in text


def test_main_stops_when_an_input_differs_from_the_protocol(tmp_path):
    folder, root, protocol_path = build_files(tmp_path)
    train = folder / "plant_data" / "train_data_round.csv"
    train.write_bytes(train.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="train_data_round.csv differs"):
        nd.main(["--folder", str(folder), "--protocol", str(protocol_path), "--root", str(root), "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()


def test_verify_inputs_stops_on_a_changed_incident_file(tmp_path):
    folder, root, protocol_path = build_files(tmp_path)
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    assert set(nd.verify_inputs(protocol, folder, root)) == {"plant_data/train_data_round.csv", "plant_data/test_data_round.csv",
                                                             "plant_data/tags.csv", "config/netl_edx_incidents.json",
                                                             "reports/data_audit/netl_edx_audit.json"}
    (root / "config" / "netl_edx_incidents.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="netl_edx_incidents.json differs"):
        nd.verify_inputs(protocol, folder, root)


# --------------------------------------------------------------------------- the declared protocol
@pytest.fixture(scope="module")
def declared():
    return json.loads((REPO / "config" / "netl_edx_protocol.json").read_text(encoding="utf-8"))


def test_hard_coded_numbers_are_the_ones_the_declared_protocol_states_in_words(declared):
    assert nd.LATE_HOURS == 24 and "event time + 24 hours" in declared["matching"]["late"]
    assert nd.QUORUM == 3 and "at least 3 of the 4" in declared["decision"]["detection_shown_if"]
    assert nd.CHANCE_P == 0.05 and "0.05 or less" in declared["decision"]["detection_shown_if"]
    assert nd.DRIFT_SHARE == 0.10 and "more than 10%" in declared["decision"]["drift_check"]
    flat_line = next(s for s in declared["descriptive"] if "flat run" in s)
    assert nd.FLAT_TOGETHER == 0.25 and "a quarter of the tags" in flat_line
    top_line = next(s for s in declared["descriptive"] if "largest squared standardised residual" in s)
    assert nd.TOP_TAGS == 3 and "three tags" in top_line


def test_declared_protocol_has_the_shape_the_study_reads(declared):
    grid = declared["sensitivity_grid"]
    assert (grid["detectors"], grid["a"], grid["lead_hours"]) == (["A", "B"], [3.0, 4.5, 6.0], [24, 72, 168])
    assert declared["threshold"]["a_primary"] == 4.5 and declared["threshold"]["a_grid"] == grid["a"]
    assert declared["matching"]["lead_hours_primary"] == 72 and declared["matching"]["lead_hours_grid"] == grid["lead_hours"]
    assert declared["alarm_rule"]["latching_hours"] == 20
    assert declared["detectors"]["A_cross_tag_residual"]["ridge"] == 0.001
    assert (declared["chance_context"]["draws"], declared["chance_context"]["seed"]) == (10000, 20261122)
    assert declared["primary"] == "detector A, a = 4.5, lead 72 hours"
    assert len(grid["detectors"]) * len(grid["a"]) * len(grid["lead_hours"]) == 18


def test_the_incident_file_is_read_without_its_provider_alarms():
    source = Path(nd.__file__).read_text(encoding="utf-8")
    assert "provider_alarms" not in source.replace("provider_alarms_note", "")
