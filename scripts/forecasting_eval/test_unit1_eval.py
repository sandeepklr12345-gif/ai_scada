"""Tests for the Unit 1 forecast re-evaluation (synthetic TEST FIXTURES, not plant data)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.forecasting_eval import unit1_eval as ev  # noqa: E402

P = ev.POWER
NAMES = [P, f"{P}_lag_1", f"{P}_lag_5", "tag", "tag_lag_1", "hour", "minute", "day_of_week", "day_of_month"]


def make_raw(power: np.ndarray, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    stamps = pd.date_range("1900-09-01", periods=len(power), freq="2min")
    labels = [f" {t.month}/{t.day}  {t.hour}:{t.minute:02d}:00" for t in stamps]
    return pd.DataFrame({"Time": labels, P: power, "tag": 0.1 * power + rng.normal(size=len(power))})


def random_walk(n: int, seed: int = 0) -> np.ndarray:
    return 300 + np.cumsum(np.random.default_rng(seed).normal(size=n))


def test_build_features_lags_and_calendar():
    raw = make_raw(random_walk(40))
    f = ev.build_features(raw, NAMES)
    assert list(f.columns) == NAMES
    assert f[f"{P}_lag_5"].iloc[:5].isna().all() and f[f"{P}_lag_5"].iloc[7] == raw[P].iloc[2]
    assert f["tag_lag_1"].iloc[3] == raw["tag"].iloc[2]
    assert (f["hour"].iloc[[0, 31]] == [0, 1]).all()          # row 31 is 62 minutes in
    assert f["minute"].iloc[31] == 2 and f["day_of_month"].iloc[0] == 1 and f["day_of_week"].iloc[0] == 5  # 1900-09-01 was a Saturday


def test_horizon_frame_aligns_target_and_drops_edges():
    raw = make_raw(random_walk(40))
    frame, y = ev.horizon_frame(ev.build_features(raw, NAMES), 3)
    assert len(frame) == len(y) == 40 - 5 - 3
    assert frame[P].iloc[0] == raw[P].iloc[5] and y[0] == raw[P].iloc[5 + 3] and y[-1] == raw[P].iloc[-1]


def test_common_tail_gives_every_horizon_the_same_rows():
    raw = make_raw(random_walk(40))
    feats = ev.build_features(raw, NAMES)
    (f1, y1), (f3, y3) = ev.horizon_frame(feats, 1, tail=6), ev.horizon_frame(feats, 3, tail=6)
    assert len(f1) == len(f3) == len(y1) == len(y3) == 40 - 5 - 6 and f1.equals(f3)
    assert y1[0] == raw[P].iloc[5 + 1] and y3[0] == raw[P].iloc[5 + 3]       # same first row, different targets


def test_horizon_frame_rejects_a_hole_in_the_middle():
    raw = make_raw(random_walk(40))
    raw.loc[20, "tag"] = np.nan
    with pytest.raises(ValueError):
        ev.horizon_frame(ev.build_features(raw, NAMES), 3)


def test_splits_and_gap_keep_training_targets_before_the_test_period():
    train, test = ev.readme_split(1000, ("F", 0.6, 0.8))
    assert (train, test) == (slice(0, 600), slice(600, 800))
    assert ev.holdout_split(100, rows=20) == (slice(0, 80), slice(80, 100))
    for steps in (1, 5, 15):
        tr = ev.gapped(train, steps)
        assert (tr.stop - 1) + steps < test.start         # last training target is strictly before the test
        assert (train.stop - 1) + steps >= test.start     # and without the gap it would not be
    assert ev.gapped(slice(0, 3), 10) == slice(0, 0)       # never negative


def test_block_bootstrap_indices_are_valid_contiguous_blocks():
    rng = np.random.default_rng(1)
    idx = ev.block_indices(50, 5, 7, rng)
    assert idx.shape == (7, 50) and idx.min() >= 0 and idx.max() < 50
    assert (np.diff(idx.reshape(7, 10, 5), axis=2) == 1).all()
    assert ev.block_indices(53, 5, 3, rng).shape == (3, 53)
    assert ev.block_indices(4, 10, 2, rng).shape == (2, 4)


def test_skill_definition_and_interval():
    e = np.array([1.0, -2.0, 3.0, -1.0])
    assert ev.skill(e, e) == 0 and ev.skill(np.zeros(4), e) == 1
    idx = ev.block_indices(len(e), 2, 50, np.random.default_rng(0))
    lo, hi = ev.skill_ci((0.8 * e) ** 2, e ** 2, idx)       # exactly 20% smaller errors every draw
    assert lo == pytest.approx(0.2) and hi == pytest.approx(0.2)


def test_models_recover_exact_relations_and_change_target_is_added_back():
    raw = make_raw(random_walk(300, seed=3))
    frame, _ = ev.horizon_frame(ev.build_features(raw, NAMES), 5)
    tr, te = frame.iloc[:200], frame.iloc[200:]
    pred = ev.fit_predict("lr_gap_no_time", tr, 3 * tr[P].to_numpy() + 1, te)
    assert np.allclose(pred, 3 * te[P].to_numpy() + 1)
    pred = ev.fit_predict("ridge_change_gap_no_time", tr, tr[P].to_numpy() + 2, te)   # constant drift of +2
    assert np.allclose(pred, te[P].to_numpy() + 2)


def test_time_features_are_ignored_when_dropped_and_used_otherwise():
    raw = make_raw(random_walk(300, seed=4))
    frame, y = ev.horizon_frame(ev.build_features(raw, NAMES), 5)
    tr, te = frame.iloc[:200], frame.iloc[200:].copy()
    y_tr = y[:200] + np.sin(tr["hour"].to_numpy())             # target depends on the clock
    base = ev.fit_predict("lr_gap_no_time", tr, y_tr, te)
    te[ev.TIME_FEATURES] = 999.0
    assert np.allclose(ev.fit_predict("lr_gap_no_time", tr, y_tr, te), base)
    full = ev.fit_predict("readme_replica", tr, y_tr, frame.iloc[200:])
    te_other = frame.iloc[200:].copy()
    te_other[ev.TIME_FEATURES] = 999.0
    assert not np.allclose(ev.fit_predict("readme_replica", tr, y_tr, te_other), full)


def test_regime_cutoffs_come_from_training_rows_only():
    cols = [P, f"{P}_lag_5"]
    train = pd.DataFrame({P: np.linspace(300, 301, 50), f"{P}_lag_5": 300.0}, columns=cols)
    test = pd.DataFrame({P: [300.0, 400.0], f"{P}_lag_5": [300.0, 300.0]}, columns=cols)
    masks = ev.regime_masks(train, train[P].to_numpy() + 0.5, test, np.array([300.0, 300.0]))
    assert masks["ramp_by_past_change"].tolist() == [False, True]
    assert (masks["steady_by_past_change"] == ~masks["ramp_by_past_change"]).all()
    # realised change = |y - P(t)|: 0 for the first row, 100 for the second, against a training cut-off of 0.5
    assert masks["ramp_by_realised_change"].tolist() == [False, True]


def run_small(power: np.ndarray, **kw):
    return ev.run(make_raw(power), NAMES, n_boot=30, holdout_rows=150, log=lambda *_: None, **kw)


@pytest.fixture(scope="module")
def walk_results():
    return run_small(random_walk(1000, seed=5))        # one boosted-model run shared by two tests


def test_run_structure_and_summary(walk_results):
    results = walk_results
    assert len(results) == len(ev.HORIZONS) * (len(ev.README_FOLDS) + 1)
    folds = [r for r in results if r["horizon"] == "2min" and r["test_set"].startswith("readme_")]
    assert all(set(r["variants"]) == set(ev.VARIANTS) for r in folds)
    hold = next(r for r in results if r["test_set"].startswith("final_"))
    assert "readme_replica" not in hold["variants"] and hold["n_test"] == 150
    s = ev.summarise(results)
    assert set(s) == set(ev.HORIZONS)
    got = s["10min"]["variants"]["lr_gap"]["skill_mean_folds"]
    want = np.mean([r["variants"]["lr_gap"]["skill_vs_persistence"] for r in results
                    if r["horizon"] == "10min" and r["test_set"].startswith("readme_")])
    assert got == pytest.approx(want)
    text = ev.render_markdown({"run_id": "t", "results": results, "summary": s})
    assert "readme_replica" in text and "Final hold-out" in text and "Skill by regime" in text


def test_random_walk_has_no_skill_but_a_smooth_ramp_does(walk_results):
    walk = ev.summarise(walk_results)
    assert walk["30min"]["variants"]["lr_gap_no_time"]["skill_mean_folds"] < 0.1   # nothing to learn beyond persistence
    t = np.arange(1000)
    smooth = ev.summarise(run_small(500 + 150 * np.sin(2 * np.pi * t / 300)))
    assert smooth["30min"]["variants"]["lr_gap_no_time"]["skill_mean_folds"] > 0.5  # extrapolating a ramp beats holding
