"""Tests for the Unit 1 exploratory sensor study (synthetic data, plus the real workbook for the header check)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.virtual_sensors import unit1_sensor_eval as ev  # noqa: E402


@pytest.fixture(scope="module")
def protocol() -> dict:
    return ev.load_protocol()


def synthetic(protocol: dict, n: int = 1500, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    names = [s["name"] for k, s in protocol["columns"].items() if k != "note"]
    frame = pd.DataFrame({c: rng.normal(size=n) for c in names})
    power = 450 + 100 * np.sin(np.linspace(0, 12, n))
    frame["power"] = power
    frame["feedwater_flow"] = 2.6 * power + rng.normal(scale=3, size=n)
    return ev.add_derived(frame)


def small(protocol: dict) -> dict:
    p = copy.deepcopy(protocol)
    p["bootstrap"].update(n_boot=60, block_rows=20)
    return p


def test_the_declared_protocol_is_valid_and_its_tiers_are_nested(protocol):
    ev.validate_protocol(protocol)
    for cfg in protocol["sensors"].values():
        tiers = list(cfg["tiers"].values())
        assert all(set(a) < set(b) for a, b in zip(tiers, tiers[1:]))


def test_a_forbidden_input_is_refused(protocol):
    bad = copy.deepcopy(protocol)
    bad["sensors"]["power"]["tiers"]["P1"].append("net_power")
    bad["sensors"]["power"]["tiers"]["P2"].append("net_power")
    with pytest.raises(ValueError, match="forbidden"):
        ev.validate_protocol(bad)


def test_the_target_itself_must_be_forbidden(protocol):
    bad = copy.deepcopy(protocol)
    bad["sensors"]["oxygen"]["forbidden"] = ["all_sensors"]
    with pytest.raises(ValueError, match="listed as forbidden"):
        ev.validate_protocol(bad)


def test_tiers_that_do_not_grow_are_refused(protocol):
    bad = copy.deepcopy(protocol)
    bad["sensors"]["oxygen"]["tiers"]["O1"] = ["coal_total"]
    with pytest.raises(ValueError, match="each tier must contain"):
        ev.validate_protocol(bad)


def test_split_has_gaps_no_overlap_and_two_halves_that_cover_the_test_block(protocol):
    n = 5674
    b = ev.split_blocks(n, protocol["split"])
    gap = protocol["split"]["gap_rows"]
    assert (b["fit"].start, b["fit"].stop) == (0, 3404)
    assert b["calibration"].start == b["fit"].stop + gap and b["test"].start == b["calibration"].stop + gap
    assert b["test"].stop == n
    assert b["first_half"].start == b["test"].start and b["first_half"].stop == b["second_half"].start
    assert b["second_half"].stop == n
    sizes = (b["first_half"].stop - b["first_half"].start, b["second_half"].stop - b["second_half"].start)
    assert 0 <= sizes[0] - sizes[1] <= 1


def test_a_split_with_no_test_rows_is_refused(protocol):
    with pytest.raises(ValueError, match="no test rows"):
        ev.split_blocks(100, protocol["split"])


def test_derived_columns_are_the_sum_of_the_mills_and_the_mean_of_the_two_oxygen_tags(protocol):
    frame = synthetic(protocol, n=20)
    assert np.allclose(frame["coal_total"], frame[ev.MILLS].sum(axis=1))
    assert np.allclose(frame["o2_mean"], (frame["o2_a"] + frame["o2_b"]) / 2)


def test_a_workbook_with_another_hash_is_refused(protocol, tmp_path):
    other = tmp_path / "other.xlsx"
    other.write_bytes(b"not the workbook")
    with pytest.raises(ValueError, match="differs from the hash"):
        ev.load_unit1(other, protocol)


def test_the_real_workbook_matches_the_declared_column_positions(protocol):
    if not ev.DEFAULT_XLSX.is_file() or ev.DEFAULT_XLSX.stat().st_size < 1_000_000:
        pytest.skip("the 600 MW workbook is not present (Git LFS pointer)")
    data, identity = ev.load_unit1(ev.DEFAULT_XLSX, protocol)
    assert identity["rows"] == 5674 == len(data)
    assert 291 < data["power"].min() < 292 and 611 < data["power"].max() < 612
    assert data["coal_total"].min() > 0 and data["o2_mean"].between(1, 10).all()


def test_a_sensor_run_reports_every_candidate_with_valid_criteria(protocol):
    p = small(protocol)
    data = synthetic(p)
    blocks = ev.split_blocks(len(data), p["split"])
    out = ev.run_sensor("power", p["sensors"]["power"], data, p, blocks, np.random.default_rng(0), log=lambda *_: None)
    assert list(out["tiers"]) == ["P0", "P1", "P2"] and out["n_test"] == blocks["test"].stop - blocks["test"].start
    for tier in out["tiers"].values():
        assert set(tier["series"]) == {"B0", "B1", "ridge", "hgb"}
        for model in ("ridge", "hgb"):
            s = tier["series"][model]
            assert set(s["criteria"]) == {"S1_accuracy", "S2_interval", "passes"}
            assert s["criteria"]["passes"] == (s["criteria"]["S1_accuracy"] and s["criteria"]["S2_interval"])
            assert 0.0 <= tier["envelope"]["not_ready_share"]["test"] <= 1.0
            lo, hi = s["ratio_vs_B1"]["first_half"]["ci95"]
            assert lo <= s["ratio_vs_B1"]["first_half"]["point"] <= hi or lo > 0
        assert tier["series"]["ridge"]["metrics"]["test"]["rmse"] < tier["series"]["B0"]["metrics"]["test"]["rmse"]


def test_a_sensor_with_no_signal_is_rejected(protocol):
    p = small(protocol)
    data = synthetic(p)
    blocks = ev.split_blocks(len(data), p["split"])
    out = ev.run_sensor("oxygen", p["sensors"]["oxygen"], data, p, blocks, np.random.default_rng(0), log=lambda *_: None)
    assert not any(s["criteria"]["S1_accuracy"] for t in out["tiers"].values() for m, s in t["series"].items() if m in p["models"])


def test_the_markdown_names_the_scope_and_the_pass_count(protocol):
    p = small(protocol)
    data = synthetic(p)
    blocks = ev.split_blocks(len(data), p["split"])
    rng = np.random.default_rng(0)
    results = {k: ev.run_sensor(k, c, data, p, blocks, rng, log=lambda *_: None) for k, c in p["sensors"].items()}
    report = {"run_id": "20261101T000000Z-aaaaaaaa", "created_utc": "2026-11-01T00:00:00+00:00", "scope": ev.SCOPE,
              "protocol": {"file": "x.json", "sha256": "0" * 64, "declared_utc": "2026-11-01T00:00:00+00:00"},
              "code": {"git_head": None}, "data": {"blocks": {k: [v.start, v.stop] for k, v in blocks.items()}},
              "results": results, "summary": ev.summarise(results, p)}
    text = ev.render_markdown(report)
    assert f"of {report['summary']['candidates']} candidates pass" in text and report["summary"]["candidates"] == 18
    assert "not a forecast" in text and "No fault labels" not in text and "no fault labels" in text
