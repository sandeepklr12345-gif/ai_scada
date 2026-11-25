"""Tests for ``GET /virtual-sensors/unit1`` (the Unit 1 exploratory virtual-sensor card, ``scripts/api/lineage.py``).

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

The report below is a hand-built TEST FIXTURE with distinct numbers per candidate (so a value read from the wrong place
shows up), not a result. One test reads the real report when it is present.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import lineage  # noqa: E402

RUN1 = "20261123T202000Z-82eae56d"
SHA = "7c75e799ab6f41bc43d9f9a422910d6ef69192884e6bf4a6db31404c152d3b6b"
DATA_SHA = "5f03b0d08665bfa6777bdaa09a821c9e7bf8edb213d22783144c39cfe605c9a8"
PATH = "/virtual-sensors/unit1"
SENSORS = (
    ("power", "Steam side to generator power", "power", ("P0", "P1", "P2")),
    ("oxygen", "Flue gas oxygen, mean of both sides", "o2_mean", ("O0", "O1", "O2")),
    ("air_preheater", "A-side air preheater outlet flue gas temperature", "a_flue_out_temp", ("H0", "H1", "H2")),
)
PARTS = ("test", "first_half", "second_half")


def _metrics(k: float, n: int = 100) -> dict:
    return {"n": n, "rmse": 10 + k, "mae": 5 + k, "bias": k / 10, "r2": 0.5 + k / 100}


def _ci(point: float) -> dict:
    return {"point": point, "ci95": [point - 0.1, point + 0.1]}


def unit1_report(passing=(("air_preheater", "H2", "ridge"),), not_ready: float = 0.18) -> dict:
    """A report in the shape of reports/virtual_sensors/unit1_sensor_card.json; each candidate has its own numbers."""
    results, summary, ordinal = {}, {"passes": [], "S1_only": [], "S2_only": [], "neither": []}, 0
    for sensor, title, target, tiers in SENSORS:
        blocks = {}
        for tier in tiers:
            series = {"B0": {"metrics": {p: _metrics(100 + ordinal) for p in PARTS}},
                      "B1": {"metrics": {p: _metrics(50 + ordinal) for p in PARTS}}}
            for model in ("ridge", "hgb"):
                ordinal += 1
                ok = (sensor, tier, model) in passing
                series[model] = {
                    "metrics": {p: _metrics(ordinal + i / 10, 100 + i) for i, p in enumerate(PARTS)},  # parts differ, so a wrong part shows
                    "ratio_vs_B1": {p: _ci(0.3 + ordinal / 100) for p in PARTS},
                    "ratio_vs_B0": {p: _ci(0.2) for p in PARTS},
                    "rmse_inside_envelope": {"n": 80, "rmse": 20 + ordinal}, "rmse_outside_envelope": {"n": 20, "rmse": 30 + ordinal},
                    "by_regime": {}, "interval": {"half_width": 2.5, "nominal": 0.9, "coverage": {p: _ci(0.9 + ordinal / 1000) for p in PARTS}},
                    "criteria": {"S1_accuracy": ok, "S2_interval": ok, "passes": ok}}
                summary["passes" if ok else "neither"].append(f"{sensor}/{tier}/{model}")
            blocks[tier] = {
                "inputs": ["power", f"input_{tier}"], "b1": {"input": f"input_{tier}", "slope": 1.0, "intercept": 0.0},
                "envelope": {"not_ready_share": {p: not_ready * (1 + i / 4) for i, p in enumerate(PARTS)}, "share_outside_range_by_input": {},
                             "share_flagged_by_range": not_ready, "share_flagged_by_joint_distance_only": 0.0},
                "series": series}
        results[sensor] = {"title": title, "target": target, "n_fit": 3404, "n_calibration": 1134, "n_test": 1016,
                           "regime_cuts": [1.5, 2.5], "tiers": blocks}
    summary["candidates"] = ordinal
    return {
        "run_id": RUN1, "created_utc": "2026-11-23T20:20:00+00:00", "origin": "DERIVED",
        "scope": "Unit 1 fixture scope: a consistency check on the target tag, not a forecast and not a diagnosis.",
        "protocol": {"file": "unit1_sensor_protocol.json", "sha256": SHA, "declared_utc": "2026-11-23T20:15:50+00:00",
                     "content": {"split": {"gap_rows": 60}}},
        "code": {"git_head": "5846901", "git_branch": "test", "module_sha256": "82eae56d" + "0" * 56},
        "data": {"file": "600 MW unit one-week operating data.xlsx", "sha256": DATA_SHA, "rows": 5674,
                 "blocks": {"fit": [0, 3404], "calibration": [3464, 4598], "test": [4658, 5674]}},
        "results": results, "summary": summary}


def add_unit1_card(root: Path, report: dict = None) -> Path:
    path = root / "reports" / "virtual_sensors" / "unit1_sensor_card.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report or unit1_report()), encoding="utf-8")
    return path


@pytest.fixture()
def world(tmp_path, monkeypatch):
    path = add_unit1_card(tmp_path)
    monkeypatch.setenv(lineage.REPORTS_ENV, str(tmp_path / "reports"))
    return SimpleWorld(tmp_path, path)


class SimpleWorld:
    def __init__(self, root, path):
        self.root, self.path = root, path

    def client(self):
        app = FastAPI()
        C.install_contract(app)
        return TestClient(app)


def sensor(body, key):
    return next(s for s in body["sensors"] if s["sensor"] == key)


# --------------------------------------------------------------------------
# the reply
# --------------------------------------------------------------------------

def test_the_reply_has_exactly_the_registered_keys_headers_and_a_valid_derived_block(world):
    route = C.route_lookup()[("GET", PATH)]
    response = world.client().get(PATH)
    body = response.json()
    assert response.status_code == 200 and set(body) == {name.split(".")[0] for name in route.fields}
    assert response.headers["x-lane"] == "plant_signals" and response.headers["x-control-path"] == "none"
    assert set(response.headers["x-value-origin"].split(",")) == {"CONTEXT", "DERIVED", "STATUS"}
    assert all(C.origin_of(route, key) is not None for key in body)
    for s in body["sensors"]:
        assert all(C.origin_of(route, f"sensors.{key}") is not None for key in s)
    block = body["contract"]
    assert C.validate_stamp(block) == [] and block["value_origin"] == "DERIVED" and block["run_id"] == RUN1
    assert block["lane"] == "plant_signals" and block["unit_id"].startswith("Unit 1")
    assert "readiness" not in block  # readiness is per sensor: the three sensors differ
    assert "not a live feed" in block["source_id"] and "no year or time zone" in block["time_basis"]
    lin = block["lineage"]
    assert lin["report"] == "virtual_sensors/unit1_sensor_card.json" and lin["protocol_sha256"] == SHA
    assert lin["data_sha256"] == DATA_SHA and lin["code_git_head"] == "5846901" and lin["register_claims"] == ["U1-02", "U1-03", "U1-04"]
    assert body["estimate_available"] is False


def test_each_sensor_has_its_own_readiness_candidates_baselines_and_unit(world):
    body = world.client().get(PATH).json()
    assert [s["sensor"] for s in body["sensors"]] == ["power", "oxygen", "air_preheater"]
    assert [(s["readiness"], s["passing"]) for s in body["sensors"]] == [("NOT_READY", []), ("NOT_READY", []), ("READY", ["H2/ridge"])]
    assert [s["unit"] for s in body["sensors"]] == ["MW", "%", "°C"]
    for s in body["sensors"]:
        assert s["n_candidates"] == len(s["candidates"]) == 6 and len(s["baselines"]) == 6
        assert {(c["tier"], c["model"]) for c in s["candidates"]} == {(t, m) for t in s["envelope"] for m in ("ridge", "hgb")}
        assert {b["baseline"] for b in s["baselines"]} == {"B0", "B1"} and (s["n_fit"], s["n_calibration"], s["n_test"]) == (3404, 1134, 1016)
    ap = sensor(body, "air_preheater")
    assert ap["title"].startswith("A-side air preheater") and ap["target"] == "a_flue_out_temp" and ap["regime_cuts"] == [1.5, 2.5]
    assert [(b["tier"], b["baseline"], b["input"]) for b in ap["baselines"]][:2] == [("H0", "B0", None), ("H0", "B1", "input_H0")]


def test_candidate_numbers_come_from_the_right_places_of_the_report(world):
    report = unit1_report()
    body = world.client().get(PATH).json()
    first = sensor(body, "power")["candidates"][0]  # P0 ridge, ordinal 1
    series = report["results"]["power"]["tiers"]["P0"]["series"]["ridge"]
    assert (first["tier"], first["model"], first["inputs"]) == ("P0", "ridge", ["power", "input_P0"])
    assert (first["rmse"], first["mae"], first["bias"], first["r2"]) == tuple(series["metrics"]["test"][k] for k in ("rmse", "mae", "bias", "r2"))
    assert first["ratio_vs_b1"] == series["ratio_vs_B1"] and set(first["ratio_vs_b1"]) == set(PARTS)
    assert first["interval_coverage"] == series["interval"]["coverage"] and first["interval_nominal"] == 0.9
    assert first["rmse_inside_envelope"] == 21 and first["rmse_outside_envelope"] == 31 and first["not_ready_share"] == 0.18
    assert (first["S1_accuracy"], first["S2_interval"], first["passes"]) == (False, False, False)
    base = sensor(body, "power")["baselines"][0]
    assert (base["tier"], base["baseline"], base["rmse"], base["r2"]) == ("P0", "B0", 110.0, 1.5)  # _metrics(100): 10 + 100, 0.5 + 100 / 100
    winner = next(c for c in sensor(body, "air_preheater")["candidates"] if c["passes"])
    assert (winner["tier"], winner["model"], winner["S1_accuracy"], winner["S2_interval"]) == ("H2", "ridge", True, True)


def test_summary_design_protocol_and_limits(world):
    body = world.client().get(PATH).json()
    report = unit1_report()
    assert body["summary"] == {k: report["summary"][k] for k in ("candidates", "passes", "S1_only", "S2_only", "neither")}
    assert body["summary"]["candidates"] == 18 and body["summary"]["passes"] == ["air_preheater/H2/ridge"]
    assert body["design"] == {"rows": 5674, "blocks": report["data"]["blocks"], "gap_rows": 60}
    assert body["protocol"]["sha256"] == SHA and "not a registered pre-registration" in body["protocol"]["note"]
    assert body["scope"] == report["scope"] and len(body["limits"]) == len(lineage.UNIT1_LIMITS) == 6
    text = " ".join(body["limits"])
    assert "post hoc" in text and "U1-03" in text and "U1-04" in text and "multiplicity" in text and "not a forecast" in text


def test_quality_flags_and_reason_follow_the_result(world):
    body = world.client().get(PATH).json()
    quality = body["contract"]["quality"]
    assert {"ONE_WEEK_OF_DATA", "EXPLORATORY_NO_MULTIPLICITY_CORRECTION", "NO_YEAR_OR_TIME_ZONE_IN_SOURCE",
            "SOME_TEST_ROWS_OUTSIDE_INPUT_ENVELOPE", "PASS_IS_A_CONSISTENCY_CHECK_NOT_INDEPENDENT_EVIDENCE"} <= set(quality)
    assert "NO_CANDIDATE_PASSES" not in quality and "consistency check" in body["reason"] and body["estimate_available"] is False
    # A person reads this under "No estimate is computed.": it names the real count and the passing candidate, and no API field name.
    assert body["reason"].startswith("1 of 18 candidates passed both declared criteria: air_preheater/H2/ridge.")
    assert "sensors[]" not in body["reason"] and "live" not in body["reason"].lower()

    add_unit1_card(world.root, unit1_report(passing=(), not_ready=0.0))
    none = world.client().get(PATH).json()
    assert [s["readiness"] for s in none["sensors"]] == ["NOT_READY"] * 3 and none["summary"]["passes"] == []
    assert "NO_CANDIDATE_PASSES" in none["contract"]["quality"]
    assert not {"SOME_TEST_ROWS_OUTSIDE_INPUT_ENVELOPE", "PASS_IS_A_CONSISTENCY_CHECK_NOT_INDEPENDENT_EVIDENCE"} & set(none["contract"]["quality"])
    assert none["reason"].startswith("No candidate passed") and none["estimate_available"] is False


def test_a_sensor_is_ready_when_any_of_its_candidates_passes_and_not_otherwise(world):
    add_unit1_card(world.root, unit1_report(passing=(("power", "P0", "hgb"), ("oxygen", "O2", "ridge"), ("oxygen", "O1", "hgb"))))
    body = world.client().get(PATH).json()
    assert [(s["sensor"], s["readiness"], s["passing"]) for s in body["sensors"]] == [
        ("power", "READY", ["P0/hgb"]), ("oxygen", "READY", ["O1/hgb", "O2/ridge"]), ("air_preheater", "NOT_READY", [])]


def test_an_edited_report_is_followed(world):
    client = world.client()
    assert sensor(client.get(PATH).json(), "air_preheater")["readiness"] == "READY"
    add_unit1_card(world.root, unit1_report(passing=()))
    assert sensor(client.get(PATH).json(), "air_preheater")["readiness"] == "NOT_READY"


# --------------------------------------------------------------------------
# failure modes
# --------------------------------------------------------------------------

def test_a_missing_report_is_404_and_names_the_command_but_no_path(world):
    world.path.unlink()
    response = world.client().get(PATH)
    assert response.status_code == 404 and "unit1_sensor_eval" in response.text and str(world.root) not in response.text


def _break(report, how):
    if how == "criteria":
        del report["results"]["power"]["tiers"]["P1"]["series"]["hgb"]["criteria"]
    elif how == "summary":
        del report["summary"]
    elif how == "run_id":
        del report["run_id"]
    elif how == "results":
        report["results"] = []
    elif how == "title":
        del report["results"]["oxygen"]["title"]


@pytest.mark.parametrize("how", ["criteria", "summary", "run_id", "results", "title"])
def test_a_malformed_report_is_500_without_a_path_or_a_partial_reply(world, how):
    report = unit1_report()
    _break(report, how)
    add_unit1_card(world.root, report)
    response = world.client().get(PATH)
    assert response.status_code == 500 and "could not be read" in response.text and str(world.root) not in response.text
    assert "sensors" not in response.json()


def test_unreadable_json_is_500(world):
    world.path.write_text("{ not json", encoding="utf-8")
    assert world.client().get(PATH).status_code == 500


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_the_route_has_no_write_path(world, method):
    response = getattr(world.client(), method)(PATH)
    assert response.status_code == 405 and response.headers["x-control-path"] == "none"


# --------------------------------------------------------------------------
# registry and real data
# --------------------------------------------------------------------------

def test_the_route_is_registered_in_the_plant_lane_and_marks_nothing_as_measured():
    route = C.route_lookup()[("GET", PATH)]
    assert route.lanes == (C.Lane.PLANT,) and route.writes == () and route.module == "lineage"
    assert C.Origin.MEASURED not in set(route.fields.values())
    assert C.origin_of(route, "sensors.readiness") is C.Origin.STATUS and C.origin_of(route, "sensors.candidates") is C.Origin.DERIVED
    assert C.origin_of(route, "sensors.a_field_added_later") is C.Origin.DERIVED  # unlisted fields default to the stricter label


def test_target_units_agree_with_the_data_audit():
    audit_path = PROJECT_ROOT / "reports" / "data_audit" / "unit1_audit.json"
    if not audit_path.is_file():
        pytest.skip("the Unit 1 data audit is not present")
    tags = {t["name"]: t["unit"] for t in json.loads(audit_path.read_text(encoding="utf-8"))["tags"]}
    source = {"power": ["Power output"], "oxygen": ["A-side flue gas oxygen content", "B-side flue gas oxygen content"],
              "air_preheater": ["A-side air preheater outlet flue gas temperature"]}
    for key, names in source.items():
        for name in names:
            assert tags[name].replace("℃", "°C") == lineage.UNIT1_TARGET_UNITS[key], name


def test_the_real_report_gives_a_reply_that_agrees_with_it():
    path = PROJECT_ROOT / "reports" / "virtual_sensors" / "unit1_sensor_card.json"
    if not path.is_file():
        pytest.skip("the Unit 1 sensor card is not present")
    report = json.loads(path.read_text(encoding="utf-8"))
    app = FastAPI()
    C.install_contract(app)
    body = TestClient(app).get(PATH).json()
    assert body["contract"]["run_id"] == report["run_id"] and C.validate_stamp(body["contract"]) == []
    assert body["summary"]["passes"] == report["summary"]["passes"] and body["summary"]["candidates"] == 18
    passing = [f"{s['sensor']}/{p}" for s in body["sensors"] for p in s["passing"]]
    assert sorted(passing) == sorted(report["summary"]["passes"])
    assert all(s["n_candidates"] == 6 for s in body["sensors"]) and set(lineage.UNIT1_TARGET_UNITS) == set(report["results"])
    assert body["estimate_available"] is False
