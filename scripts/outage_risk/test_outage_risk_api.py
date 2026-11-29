"""Tests for the read-only outage-risk router.

The report below is a hand-built TEST FIXTURE, not a real evaluation result.
Run from the repository root:
    python -m pytest scripts/outage_risk -q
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

from scripts.api.outage_risk import ENV_VAR, REPORT_NAME, ROBUSTNESS_NAME, router  # noqa: E402


def _row(mode, fold, horizon, subset):
    return {
        "mode": mode, "fold": fold, "horizon_days": horizon, "subset": subset,
        "status": "ok", "n_test": 100, "n_test_positive": 10, "n_test_units": 5,
        "n_test_units_with_positive": 4,
        "models": {n: {"auc": 0.5 + i / 100, "brier": 0.1, "brier_skill_vs_B1": 0.01}
                   for i, n in enumerate(("B0", "B1", "B2", "M1", "M2"))},
        "calibration_M1": {"slope": 0.9, "ece": 0.02, "bins": [{"n": 1}]},
        "bootstrap": {"ci95": {"d_auc_M1_B1": [-0.01, 0.02],
                               "d_auc_M1_B2": [0.0, 0.03],
                               "bss_M1_vs_B1": [-0.1, 0.1]}},
    }


@pytest.fixture()
def report_dir(tmp_path, monkeypatch):
    report = {
        "run_id": "TEST-FIXTURE", "created_utc": "2026-11-19T00:00:00+00:00",
        "scope": "test fixture scope", "origin": "DERIVED",
        "data": {"ods202": {"sha256": "aa", "expected_sha256": "aa"},
                 "licence": "test licence", "attribution": "test attribution"},
        "snapshot": {"snapshot_ts": "2026-10-06T15:47:00+00:00"},
        "protocol": {"primary": {"mode": "strict", "subset": "all", "horizon_days": 30}},
        "paper_reference": {"M1_auc": 0.821},
        "modes": {
            "strict": {"results": [_row("strict", "test_2025", 30, "all"),
                                   _row("strict", "test_2025", 7, "all"),
                                   _row("strict", "test_2025", 30, "NG_refit")]},
            "paper_like": {"results": [_row("paper_like", "test_2026", 30, "all"),
                                       {"mode": "paper_like", "fold": "test_2026",
                                        "horizon_days": 30, "subset": "x",
                                        "status": "not_evaluable", "reason": "r"}]},
        },
        "notes": ["note"],
        "latest_scores": {
            "as_of_utc": "2026-10-07T00:00:00+00:00", "model": "M1", "note": "n",
            "units": [{"unit_id": "U1", "fuel": "NG", "p_30d": 0.3},
                      {"unit_id": "U2", "fuel": "NU", "p_30d": 0.2},
                      {"unit_id": "U3", "fuel": "NG", "p_30d": 0.1}],
        },
    }
    (tmp_path / REPORT_NAME).write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    return tmp_path


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_summary_envelope_and_headline(client, report_dir):
    body = client.get("/outage-risk/summary").json()
    assert body["status"] == "success"
    assert body["origin"] == "DERIVED"
    assert body["historical_snapshot"] is True
    assert body["data_matches_expected_snapshot"] is True
    assert body["scope"] == "test fixture scope"
    rows = body["headline"]
    # only all-unit, 30-day rows (the 7-day and gas-only rows are excluded)
    assert {(r["mode"], r["fold"], r["subset"], r["horizon_days"]) for r in rows} == {
        ("strict", "test_2025", "all", 30),
        ("paper_like", "test_2026", "all", 30),
    }
    primary = {r["mode"]: r["is_primary_comparison"] for r in rows}
    assert primary == {"strict": True, "paper_like": False}
    assert "bins" not in json.dumps(rows)
    assert rows[0]["delta_auc_m1_vs_b1"] == [-0.01, 0.02]
    assert body["n_results_total"] == 5


def test_summary_flags_a_snapshot_hash_mismatch(client, report_dir):
    path = report_dir / REPORT_NAME
    report = json.loads(path.read_text(encoding="utf-8"))
    report["data"]["ods202"]["sha256"] = "bb"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert client.get("/outage-risk/summary").json()["data_matches_expected_snapshot"] is False


def test_units_limit_and_fuel_filter(client, report_dir):
    body = client.get("/outage-risk/units", params={"limit": 1}).json()
    assert body["n_units_total"] == 3 and body["n_units_returned"] == 1
    assert body["units"][0]["unit_id"] == "U1"
    ng = client.get("/outage-risk/units", params={"fuel": "ng"}).json()
    assert [u["unit_id"] for u in ng["units"]] == ["U1", "U3"]
    assert client.get("/outage-risk/units", params={"limit": 0}).status_code == 422
    assert client.get("/outage-risk/units", params={"limit": 201}).status_code == 422


def test_missing_report_is_404_without_leaking_paths(client, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(tmp_path / "does_not_exist"))
    response = client.get("/outage-risk/summary")
    assert response.status_code == 404
    assert str(tmp_path) not in response.text


def test_unreadable_report_is_500_without_details(client, tmp_path, monkeypatch):
    (tmp_path / REPORT_NAME).write_text("{ not json", encoding="utf-8")
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    response = client.get("/outage-risk/units")
    assert response.status_code == 500
    assert str(tmp_path) not in response.text


def _robustness_fixture():
    models = {n: {"auc": 0.6 + i / 100, "brier": 0.1} for i, n in enumerate(("B1", "B2", "M1", "M2"))}
    models["M1"]["brier_skill_vs_B1"] = 0.02
    fuel_row = {"fuel": "NG", "status": "ok", "n_units": 3, "n_units_with_event": 3, "n_rows": 90,
                "n_positive": 20, "auc": {"B1": 0.6, "M1": 0.62}, "d_auc_M1_B1": 0.02,
                "d_auc_M1_B1_ci": [-0.05, 0.09]}
    cell = {"key": "H30_gap24h_with-tests_all-reasons", "horizon_days": 30, "merge_gap_hours": 24.0,
            "exclude_tests": False, "exclude_uninformative": False,
            "folds": {"test_2025": {"d_auc_M1_B1": 0.01, "d_auc_M1_B1_ci": [-0.04, 0.06]},
                      "test_2026": None}}
    return {
        "run_id": "TEST-ROBUSTNESS", "created_utc": "2026-11-19T00:00:00+00:00", "origin": "DERIVED",
        "scope": "test fixture scope",
        "protocol": {"file": "p.json", "sha256": "ab" * 32, "declared_utc": "2026-11-19T12:00:38Z",
                     "content": {"primary": {"mode": "strict", "horizon_days": 30}}},
        "data": {"ods202_sha256": "aa", "expected_ods202_sha256": "aa", "licence": "test licence"},
        "results": {
            "panel_meta": {"snapshot_ts": "2026-10-06T15:47:00+00:00"},
            "windows": [
                {"window": "2024Q4", "status": "ok", "n_test": 50, "n_test_positive": 9, "models": models,
                 "bootstrap": {"ci95": {"d_auc_M1_B1": [-0.1, 0.1]}}, "capture": {"M1": {"recall": 0.2}}},
                {"window": "2026Q3", "status": "not_evaluable"}],
            "pooled": {"n_rows": 50, "n_positive": 9, "n_windows": 1, "windows_M1_beats_B1": 1,
                       "windows_M1_beats_B2": 0, "models": models,
                       "bootstrap": {"ci95": {"d_auc_M1_B1": [-0.02, 0.07], "d_auc_M1_B2": [0.0, 0.05],
                                              "bss_M1_vs_B1": [-0.1, 0.1]}},
                       "calibration_M1": {"slope": 0.95, "ece": 0.03, "bins": [{"n": 1}]},
                       "capture": {"M1": {"recall": 0.3, "lift": 1.4}},
                       "evidence_of_gain": False, "evidence_rule": "interval must exclude zero"},
            "by_fuel_pooled": [fuel_row],
            "units": [{"unit_id": "U1", "within_auc_M1": 0.7}],
            "strict_folds": {"test_2026": {
                "auc": {"B1": 0.7, "M1": 0.8}, "by_fuel": [fuel_row], "units": [{"unit_id": "U1"}],
                "ablation": {"coefficients_standardised": {"x": 1.0}, "subsets": {"all": {
                    "n_test": 90, "n_positive": 20, "auc_full": 0.8,
                    "without_group": {"recency": {"auc_without": 0.7, "delta": 0.1}}}}}}},
            "grid": {"summary": {"n_cells": 1, "folds": {"test_2025": {"M1_above_B1": 1}}}, "cells": [cell]},
        },
    }


@pytest.fixture()
def robustness_dir(tmp_path, monkeypatch):
    (tmp_path / ROBUSTNESS_NAME).write_text(json.dumps(_robustness_fixture()), encoding="utf-8")
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    return tmp_path


def test_robustness_view_is_trimmed_and_labelled(client, robustness_dir):
    body = client.get("/outage-risk/robustness").json()
    assert body["status"] == "success" and body["origin"] == "DERIVED" and body["historical_snapshot"] is True
    assert body["data_matches_expected_snapshot"] is True
    assert body["snapshot_ts"] == "2026-10-06T15:47:00+00:00" and body["run_id"] == "TEST-ROBUSTNESS"
    primary = body["primary_rolling_windows"]
    assert primary["delta_auc_m1_vs_b1_ci95"] == [-0.02, 0.07] and primary["evidence_of_gain"] is False
    assert primary["windows_m1_beats_b1"] == 1 and primary["calibration_slope_m1"] == 0.95
    assert [w["status"] for w in body["windows"]] == ["ok", "not_evaluable"]
    assert body["windows"][0]["delta_auc_m1_vs_b1_ci95"] == [-0.1, 0.1]
    fold = body["strict_folds"]["test_2026"]
    assert fold["feature_group_ablation"]["all"]["auc_drop_without_group"] == {"recency": 0.1}
    assert body["protocol"]["sha256"] == "ab" * 32 and "pre-registration" in body["protocol"]["note"]
    text = json.dumps(body)
    assert "bins" not in text and '"units"' not in text and "grid_cells" not in body


def test_robustness_grid_is_opt_in(client, robustness_dir):
    body = client.get("/outage-risk/robustness", params={"include_grid": "true"}).json()
    cell = body["grid_cells"][0]
    assert cell["setting"].startswith("H30") and cell["folds"]["test_2026"] is None
    assert cell["folds"]["test_2025"]["delta_auc_m1_vs_b1_ci95"] == [-0.04, 0.06]
    assert body["grid_summary"]["n_cells"] == 1


def test_missing_robustness_report_is_404_without_leaking_paths(client, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(tmp_path / "nowhere"))
    response = client.get("/outage-risk/robustness")
    assert response.status_code == 404 and "robustness" in response.text
    assert str(tmp_path) not in response.text


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/outage-risk/summary", "/outage-risk/units", "/outage-risk/robustness"])
def test_router_is_get_only(client, report_dir, method, path):
    assert getattr(client, method)(path).status_code == 405
    assert {m for route in router.routes for m in route.methods} <= {"GET", "HEAD"}
