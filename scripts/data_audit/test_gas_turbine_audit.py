"""Tests for the gas-turbine audit (synthetic TEST FIXTURES)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_audit.gas_turbine_audit import audit_year_frames  # noqa: E402


def frames(sizes=(5, 7)):
    rng = np.random.default_rng(0)
    return {2011 + i: pd.DataFrame(rng.normal(size=(n, 3)), columns=["AT", "AP", "TEY"])
            for i, n in enumerate(sizes)}


def test_counts_columns_and_ranges():
    report = audit_year_frames(frames())
    assert report["rows_per_year"] == {2011: 5, 2012: 7} and report["rows_total"] == 12
    assert report["columns"] == ["AT", "AP", "TEY"] and report["same_columns_every_year"] is True
    assert report["missing_cells"] == 0 and report["duplicate_rows"] == 0
    assert report["time_like_columns"] == [] and report["non_numeric_columns"] == []
    assert report["ranges"]["AT"]["min"] <= report["ranges"]["AT"]["mean"] <= report["ranges"]["AT"]["max"]


def test_detects_time_column_missing_cells_and_changed_columns():
    f = frames()
    f[2011]["Timestamp"] = "x"
    f[2011].loc[0, "AT"] = np.nan
    report = audit_year_frames(f)
    assert report["same_columns_every_year"] is False
    assert report["time_like_columns"] == ["Timestamp"] and report["missing_cells"] >= 1


def test_duplicate_rows_are_counted_across_years_only_within_identical_values():
    f = frames()
    f[2012] = pd.concat([f[2012], f[2012].iloc[[0]]], ignore_index=True)
    assert audit_year_frames(f)["duplicate_rows"] == 1
