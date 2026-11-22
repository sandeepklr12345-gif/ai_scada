"""Tests for the Unit 1 audit using small synthetic TEST FIXTURES (not plant data)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_audit.unit1_audit import (  # noqa: E402
    audit_frame,
    longest_flat_runs,
    parse_headers,
    render_markdown,
    time_report,
)


def labels(n, skip_at=None):
    base = pd.Timestamp("2000-09-01")
    steps = np.arange(n) * 2
    if skip_at is not None:
        steps[skip_at:] += 6  # one 8-minute gap before row `skip_at`
    return [f" {t.month}/{t.day}  {t.hour}:{t.minute:02d}:00"
            for t in (base + pd.to_timedelta(steps, unit="min"))]


def make_frame(n=200, seed=0, skip_at=None):
    rng = np.random.default_rng(seed)
    a = np.cumsum(rng.normal(size=n))
    frame = pd.DataFrame({
        "Time": labels(n, skip_at),
        "Power output\n（MW）": 400 + a,
        "Power copy\n(MW)": 400 + a,                       # exact duplicate values
        "Scaled power\n(kW)": (400 + a) * 1000.0,           # near duplicate (perfect correlation)
        "Pressure\n（MPa)": rng.normal(size=n),
        "Stuck sensor\n(%)": np.r_[rng.normal(size=n - 50), np.full(50, 7.0)],
        "pressure\n(bar)": rng.normal(size=n),              # same name as 'Pressure' ignoring case
        "Constant\n(-)": np.full(n, 3.0),
    })
    return frame


def test_parse_headers_handles_full_width_brackets_and_missing_units():
    cols = pd.Index(["Feed water flow rate\n（t/h）", "Fresh steam pressure\n(MPa)", "Plain tag"])
    out = parse_headers(cols)
    assert out["name"].tolist() == ["Feed water flow rate", "Fresh steam pressure", "Plain tag"]
    assert out["unit"].tolist() == ["t/h", "MPa", ""]


def test_longest_flat_runs_matches_a_simple_loop():
    rng = np.random.default_rng(3)
    x = rng.integers(0, 3, size=(300, 6)).astype(float)
    x[100:140, 2] = 5.0                                   # forced 40-sample run
    expected = []
    for col in x.T:
        best = run = 1
        for i in range(1, len(col)):
            run = run + 1 if col[i] == col[i - 1] else 1
            best = max(best, run)
        expected.append(best)
    lengths, ends = longest_flat_runs(x)
    assert lengths.tolist() == expected
    assert ends[2] == 139 and x[ends[2], 2] == 5.0   # run is rows 100..139


def test_time_report_regular_and_irregular_clock():
    regular = time_report(pd.Series(labels(50)))
    assert regular["step_seconds"] == {120: 49} and regular["irregular_steps"] == 0
    assert regular["has_year"] is False and regular["has_time_zone"] is False
    gap = time_report(pd.Series(labels(50, skip_at=20)))
    assert gap["irregular_steps"] == 1 and gap["irregular_at_rows"] == [20]
    assert gap["step_seconds"] == {120: 48, 480: 1}


def test_audit_finds_duplicates_flat_runs_and_names():
    report = audit_frame(make_frame())
    assert report["shape"] == {"rows": 200, "columns": 8, "numeric_tags": 7}
    assert report["missing_cells"] == 0 and report["duplicate_rows"] == 0
    assert report["constant_tags"] == ["Constant"]
    assert ["Power output", "Power copy"] in report["exact_duplicate_groups"]
    pairs = {(d["a"], d["b"]): d for d in report["near_duplicate_pairs"]}
    assert ("Power output", "Scaled power") in pairs
    assert pairs[("Power output", "Power copy")]["exact"] is True
    assert pairs[("Power output", "Scaled power")]["exact"] is False
    assert report["same_name_different_column"] == ["pressure"]
    flat = {d["tag"]: d for d in report["flat_runs_over_1h"]}
    assert flat["Stuck sensor"]["samples"] >= 50 and flat["Stuck sensor"]["value"] == 7.0
    assert flat["Constant"]["samples"] == 200 and flat["Constant"]["value"] == 3.0
    assert set(report["units"]) == {"MW", "kW", "MPa", "%", "-", "bar"}


def test_missing_values_are_counted_and_duplicates_still_found():
    frame = make_frame()
    frame.loc[5, "Pressure\n（MPa)"] = np.nan
    report = audit_frame(frame)
    assert report["missing_cells"] == 1
    assert ["Power output", "Power copy"] in report["exact_duplicate_groups"]
    assert ("Power output", "Scaled power") in {(d["a"], d["b"]) for d in report["near_duplicate_pairs"]}


def test_markdown_renders_without_error():
    report = audit_frame(make_frame())
    report.update(file="x.xlsx", sha256="0" * 64, power=None, run_id="r", distinct_series=5)
    text = render_markdown(report)
    assert "Unit 1 workbook audit" in text and "Near-duplicate pairs" in text
