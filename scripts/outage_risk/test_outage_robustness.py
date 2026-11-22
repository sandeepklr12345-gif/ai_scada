"""Tests for the Elia robustness module (synthetic TEST FIXTURES, not Elia data).

    python -m pytest scripts/outage_risk -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk.elia_data import add_pub_next  # noqa: E402
from scripts.outage_risk.evaluate import MODES, _clean  # noqa: E402
from scripts.outage_risk.panel import FEATURES, PanelConfig, build_panel  # noqa: E402
from scripts.outage_risk import robustness as rb  # noqa: E402

T0 = pd.Timestamp("2024-01-01", tz="UTC")


def synthetic_versions(seed: int = 0, end_day: int = 900) -> pd.DataFrame:
    """Six units with very different forced-outage rates, one version per message."""
    rng = np.random.default_rng(seed)
    rates = [0.004, 0.008, 0.015, 0.025, 0.04, 0.06]
    reasons = ["Test", "Awaiting information", "Technical failure", "Fuel supply failure"]
    rows = []
    for u, rate in enumerate(rates):
        day, n = float(rng.exponential(1 / rate)), 0
        while day < end_day:
            length = float(rng.uniform(0.5, 2.0))
            rows.append(dict(mrid=f"F{u}-{n}", version=1, unit_id=f"U{u}", unit_name=f"unit-{u}",
                             kind="forced", status="active", start=T0 + pd.Timedelta(days=day),
                             end=T0 + pd.Timedelta(days=day + length),
                             pub=T0 + pd.Timedelta(days=day + 0.05), pmax=100.0 + 50 * u,
                             reason=str(rng.choice(reasons, p=[0.1, 0.5, 0.3, 0.1]))))
            day += length + float(rng.exponential(1 / rate))
            n += 1
        for k in range(8):
            s = float(rng.uniform(0, end_day - 5))
            rows.append(dict(mrid=f"P{u}-{k}", version=1, unit_id=f"U{u}", unit_name=f"unit-{u}",
                             kind="planned", status="active", start=T0 + pd.Timedelta(days=s),
                             end=T0 + pd.Timedelta(days=s + 3), pub=T0 + pd.Timedelta(days=max(s - 20, 0)),
                             pmax=100.0 + 50 * u, reason="Overhaul"))
    return add_pub_next(pd.DataFrame(rows))


FUEL = {f"unit-{u}": ("NG" if u % 2 == 0 else "WA") for u in range(6)}


@pytest.fixture(scope="module")
def versions() -> pd.DataFrame:
    return synthetic_versions()


# ---- protocol -------------------------------------------------------------

def test_protocol_file_is_complete_and_the_grid_is_36_distinct_settings():
    p = rb.load_protocol()
    specs = rb.grid_specs(p)
    assert len(specs) == 36 and len({s.key() for s in specs}) == 36
    assert p["bootstrap"]["seed"] == 20261119 and p["no_multiplicity_correction"] is True
    flat = [f for fs in p["ablation_groups"].values() for f in fs]
    assert sorted(flat) == sorted(FEATURES), "every feature belongs to exactly one ablation group"
    assert p["primary"]["mode"] in MODES and p["capture"]["top_fraction"] == 0.10


# ---- filters --------------------------------------------------------------

def test_filter_versions_drops_only_forced_versions_by_their_own_reason():
    filters = rb.load_protocol()["reason_filters"]
    v = pd.DataFrame({
        "kind": ["forced", "forced", "forced", "forced", "planned", "forced", "forced"],
        "reason": ["Test", "BESS TEST commissioning", "Awaiting information", "Technical failure",
                   "Test", None, "Contest of wills"],
    })
    v["pub_next"] = range(len(v))
    kept = lambda t, u: rb.filter_versions(v, t, u, filters)["reason"].tolist()
    assert kept(False, False) == v["reason"].tolist()
    assert kept(True, False) == ["Awaiting information", "Technical failure", "Test", None, "Contest of wills"]
    assert kept(False, True) == ["Test", "BESS TEST commissioning", "Technical failure", "Test", "Contest of wills"]
    assert kept(True, True) == ["Technical failure", "Test", "Contest of wills"]    # planned 'Test' stays
    assert rb.filter_versions(v, True, True, filters)["pub_next"].tolist() == [3, 4, 6]   # untouched


def test_build_panel_snapshot_override_keeps_the_label_window_fixed(versions):
    cfg = PanelConfig(horizon_days=30, **MODES["strict"].panel)
    full, meta_full = build_panel(versions, cfg, FUEL)
    snap = pd.Timestamp(meta_full["snapshot_ts"])
    dropped = versions[versions["pub"] < snap - pd.Timedelta(days=60)]         # newest rows removed
    same, meta_same = build_panel(dropped, cfg, FUEL, snapshot_ts=snap)
    own, meta_own = build_panel(dropped, cfg, FUEL)
    assert meta_same["label_end"] == meta_full["label_end"] != meta_own["label_end"]
    assert same["t"].max() == full["t"].max() > own["t"].max()


# ---- windows and metrics --------------------------------------------------

def test_rolling_folds_are_calendar_quarters_and_short_tails_are_dropped():
    last = pd.Timestamp("2026-09-03", tz="UTC")
    folds = rb.rolling_folds("2024-10-01", last, 30)
    assert [f.name for f in folds][:3] == ["2024Q4", "2025Q1", "2025Q2"] and folds[-1].name == "2026Q3"
    assert folds[0].test_start == "2024-10-01" and folds[0].test_end == "2024-12-31"
    assert folds[-1].test_end is None and len(folds) == 8
    short = rb.rolling_folds("2024-10-01", pd.Timestamp("2026-07-10", tz="UTC"), 30)
    assert short[-1].name == "2026Q2"                                           # 10-day 2026Q3 tail dropped


def test_capture_at_top_hand_example():
    t = np.array([1] * 5 + [2] * 5)
    y = np.array([1, 0, 0, 0, 1, 0, 0, 0, 0, 1])
    score = np.array([5, 4, 3, 2, 1, 1, 2, 3, 4, 5], dtype=float)
    c = rb.capture_at_top(t, y, score, 0.2)             # ceil(0.2 * 5) = 1 unit flagged per day
    assert c["flagged_unit_days"] == 2 and c["recall"] == pytest.approx(2 / 3)
    assert c["precision"] == 1.0 and c["lift"] == pytest.approx(1.0 / 0.3)
    flat = rb.capture_at_top(t, np.zeros(10, dtype=int), score, 0.2)
    assert np.isnan(flat["recall"])


def test_unit_table_gives_a_constant_score_a_within_unit_auc_of_one_half():
    rng = np.random.default_rng(1)
    rows = []
    for unit, pos_rate in (("A", 0.3), ("B", 0.0)):
        y = (rng.random(200) < pos_rate).astype(int)
        rows.append(pd.DataFrame({"unit_id": unit, "unit_name": unit, "fuel": "NG", "y": y,
                                  "B1": 0.2, "B2": rng.random(200), "M1": y + rng.normal(0, 0.5, 200),
                                  "M2": rng.random(200)}))
    table = rb.unit_table(pd.concat(rows)).set_index("unit_id")
    assert table.loc["A", "within_auc_B1"] == pytest.approx(0.5)
    assert table.loc["A", "within_auc_M1"] > 0.9
    assert np.isnan(table.loc["B", "within_auc_M1"])                           # one class only


def test_group_ablation_credits_the_group_that_carries_the_signal():
    rng = np.random.default_rng(2)
    make = lambda n: pd.DataFrame(rng.normal(size=(n, len(FEATURES))), columns=FEATURES)
    train, test = make(3000), make(3000)
    for frame in (train, test):
        frame["y"] = (frame["n_forced_30d"] + 0.5 * rng.normal(size=len(frame)) > 0).astype(int)
        frame["fuel"] = np.where(rng.random(len(frame)) < 0.5, "NG", "WA")
    out = rb.group_ablation(train, test, rb.load_protocol()["ablation_groups"])
    drops = {g: v["delta"] for g, v in out["subsets"]["all"]["without_group"].items()}
    assert drops["counts"] > 0.2 and max(drops[g] for g in drops if g != "counts") < 0.02
    assert set(out["subsets"]) == {"all", "NG", "non_NG"}


# ---- whole run ------------------------------------------------------------

def small_protocol() -> dict:
    p = json.loads(json.dumps(rb.load_protocol()))
    p["grid"].update(horizon_days=[7, 30], merge_gap_hours=[24],
                     exclude_test_messages=[False, True], exclude_uninformative_reasons=[False])
    p["bootstrap"].update(n_boot_pooled=30, n_boot_window=20, n_boot_grid=20, n_boot_fuel=20)
    return p


@pytest.fixture(scope="module")
def result(versions) -> dict:
    return rb.run_robustness(versions, FUEL, small_protocol(), workers=1, log=lambda *_: None)


def test_run_structure_and_pooled_numbers_are_consistent(result):
    ok = [w for w in result["windows"] if w["status"] == "ok"]
    assert len(ok) >= 4 and result["pooled"]["n_windows"] == len(ok)
    assert result["pooled"]["n_rows"] == sum(w["n_test"] for w in ok)
    won = sum(w["models"]["M1"]["auc"] > w["models"]["B1"]["auc"] for w in ok)
    assert result["pooled"]["windows_M1_beats_B1"] == won
    for w in ok:                                                                # unit scores never use the test period
        assert w["n_train"] > 0 and set(w["capture"]) == set(rb.SCORED_MODELS)
    fold = pd.DataFrame(result["strict_folds"]["test_2026"]["units"]).dropna(subset=["within_auc_B1"])
    assert len(fold) > 0 and np.allclose(fold["within_auc_B1"], 0.5)           # B1 is constant per unit in one period
    assert len(result["units"]) == 6
    json.dumps(_clean(result))                                                  # JSON-safe


def test_grid_cells_cover_the_declared_settings_and_filters_change_the_data(result, versions):
    cells = result["grid"]["cells"]
    assert [c["key"] for c in cells] == [s.key() for s in rb.grid_specs(small_protocol())]
    plain = next(c for c in cells if c["horizon_days"] == 30 and not c["exclude_tests"])
    no_tests = next(c for c in cells if c["horizon_days"] == 30 and c["exclude_tests"])
    assert plain["n_versions"] == len(versions) and no_tests["n_versions"] < len(versions)
    assert set(plain["folds"]) == {"test_2025", "test_2026"}
    s = result["grid"]["summary"]["folds"]["test_2026"]
    assert s["n_evaluated"] == len(cells) and s["d_auc_min"] <= s["d_auc_median"] <= s["d_auc_max"]


def test_post_hoc_checks_use_the_subsets_they_claim(result, versions):
    block = result["post_hoc_checks"]["test_2026"]
    assert 0.0 <= block["share_test_rows_in_forced_now"] <= 1.0
    assert 0.0 <= block["share_test_rows_unit_unseen_in_training"] <= 1.0
    full = result["strict_folds"]["test_2026"]
    for name in ("available_only", "seen_units_only"):
        sub = block[name]
        assert sub is not None and sub["n_test"] <= full["n_test"]
        assert set(sub["auc"]) == set(rb.SCORED_MODELS)
    # the synthetic units all appear in training, so nothing is unseen and the subset is the whole test set
    assert block["share_test_rows_unit_unseen_in_training"] == 0.0
    assert block["seen_units_only"]["n_test"] == full["n_test"]
    # a unit already in an outage is dropped from the available-only test set
    assert block["available_only"]["n_test"] == pytest.approx(
        full["n_test"] * (1 - block["share_test_rows_in_forced_now"]), abs=1)


def test_primary_cell_of_the_grid_matches_the_primary_strict_evaluation(result):
    prim = next(c for c in result["grid"]["cells"]
                if c["horizon_days"] == 30 and c["merge_gap_hours"] == 24 and not c["exclude_tests"])
    strict = result["strict_folds"]["test_2026"]["auc"]
    assert prim["folds"]["test_2026"]["auc"]["M1"] == pytest.approx(strict["M1"])
    assert prim["folds"]["test_2026"]["auc"]["B1"] == pytest.approx(strict["B1"])


def test_markdown_report_has_every_section(result):
    report = {"run_id": "t", "protocol": {"file": "p.json", "sha256": "0" * 64, "declared_utc": "x",
                                          "content": small_protocol()}, "results": _clean(result)}
    text = rb.render_markdown(report)
    for heading in ("## Primary", "### Windows", "Decision metric", "## Where the gain sits",
                    "Feature-group ablation", "## Post-hoc checks (NOT declared in advance)",
                    "## Sensitivity grid", "## Limits"):
        assert heading in text
