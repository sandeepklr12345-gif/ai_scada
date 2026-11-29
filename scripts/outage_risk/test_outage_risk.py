"""Tests for the Elia forced-outage risk module.

Every fixture below is a tiny hand-built TEST FIXTURE that exercises one rule
(publication time, merging, labels, splits). None of it is plant data and none
of it is used for a reported result.

Run from the repository root:
    python -m pytest scripts/outage_risk -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.outage_risk.elia_data import (  # noqa: E402
    FOREVER,
    SnapshotMismatch,
    add_pub_next,
    load_message_versions,
    sha256_file,
    verify_snapshot,
)
from scripts.outage_risk.episodes import merge_intervals  # noqa: E402
from scripts.outage_risk.evaluate import (  # noqa: E402
    FoldSpec,
    auc_rank,
    calibration_summary,
    clustered_bootstrap,
    make_split,
)
from scripts.outage_risk.panel import (  # noqa: E402
    NS_DAY,
    PanelConfig,
    _features_at,
    build_panel,
    build_unit_arrays,
    features_as_of,
)

T0 = pd.Timestamp("2024-01-01", tz="UTC")


def ts(day: float) -> pd.Timestamp:
    return T0 + pd.Timedelta(days=day)


def msg(mrid, version, kind, status, start, end, pub, unit="U1", pmax=100):
    return dict(
        mrid=mrid, version=version, unit_id=unit, unit_name=f"name-{unit}",
        kind=kind, status=status, start=ts(start), end=ts(end), pub=ts(pub),
        pmax=pmax, reason="fixture",
    )


def frame(rows):
    return add_pub_next(pd.DataFrame(rows))


CFG = PanelConfig(
    horizon_days=10, data_start="2024-01-01", entry_mode="global",
    burn_in_days=0, label_buffer_days=0.0, forced_must_have_begun=True,
)


def day_ns(day: float) -> int:
    return int(ts(day).value)


def one_unit(rows, cfg=CFG):
    return build_unit_arrays(frame(rows), cfg)[0]


# --------------------------------------------------------------------------
# episodes
# --------------------------------------------------------------------------

def test_merge_intervals_gap_boundary_and_overlap():
    s = np.array([0, 20, 100], dtype=np.int64)
    e = np.array([10, 30, 110], dtype=np.int64)
    ms, me = merge_intervals(s, e, max_gap=10)  # 20 - 10 <= 10 -> chained
    assert ms.tolist() == [0, 100] and me.tolist() == [30, 110]
    ms, me = merge_intervals(s, e, max_gap=9)   # 20 - 10 > 9 -> separate
    assert ms.tolist() == [0, 20, 100]
    ms, me = merge_intervals(np.array([0, 5]), np.array([50, 8]), max_gap=0)
    assert ms.tolist() == [0] and me.tolist() == [50]  # nested keeps the max end
    empty_s, empty_e = merge_intervals(np.array([], dtype=np.int64), np.array([], dtype=np.int64), 5)
    assert empty_s.size == 0 and empty_e.size == 0


# --------------------------------------------------------------------------
# loader
# --------------------------------------------------------------------------

CSV_HEADER = (
    "startdatetime;enddatetime;startoutagetstime;endoutagetstime;productionunitname;"
    "uniteic;technicalpmax;availablepowerduringoutage;outagereason;outagestatus;type;"
    "mrid;version;lastupdated\n"
)


def csv_row(start, end, status, kind, mrid, version, updated, pmax=100):
    return (f"{start};{end};{start};{end};Unit A;EIC1;{pmax};0;fixture;{status};{kind};"
            f"{mrid};{version};{updated}\n")


def test_loader_collapses_subperiods_and_orders_versions(tmp_path):
    path = tmp_path / "ods202.csv"
    path.write_text(
        CSV_HEADER
        # version 1: two sub-period rows, different lastupdated
        + csv_row("2024-01-02T00:00:00+00:00", "2024-01-03T00:00:00+00:00", "Active", "Forced", "m1", 1, "2024-01-02T01:00:00+00:00")
        + csv_row("2024-01-02T00:00:00+00:00", "2024-01-04T00:00:00+00:00", "Active", "Forced", "m1", 1, "2024-01-02T03:00:00+00:00")
        # version 2: later, dismissed
        + csv_row("2024-01-02T00:00:00+00:00", "2024-01-04T00:00:00+00:00", "Dismissed", "Forced", "m1", 2, "2024-01-09T00:00:00+00:00"),
        encoding="utf-8-sig",
    )
    mv = load_message_versions(path, verify=False)
    assert len(mv) == 2
    v1, v2 = mv.iloc[0], mv.iloc[1]
    assert v1["version"] == 1 and v2["version"] == 2
    assert v1["end"] == pd.Timestamp("2024-01-04", tz="UTC")           # latest end
    assert v1["pub"] == pd.Timestamp("2024-01-02T03:00:00", tz="UTC")  # latest row
    assert v1["pub_next"] == v2["pub"] and v2["pub_next"] == FOREVER
    assert v1["kind"] == "forced" and v2["status"] == "dismissed"


def test_loader_rejects_unknown_type(tmp_path):
    path = tmp_path / "ods202.csv"
    path.write_text(CSV_HEADER + csv_row("2024-01-02T00:00:00+00:00", "2024-01-03T00:00:00+00:00", "Active", "Weird", "m1", 1, "2024-01-02T01:00:00+00:00"), encoding="utf-8-sig")
    with pytest.raises(ValueError):
        load_message_versions(path, verify=False)


def test_verify_snapshot_detects_wrong_file(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("not the snapshot")
    config = {"files": {"ods202": {"sha256": "0" * 64}}}
    with pytest.raises(SnapshotMismatch):
        verify_snapshot(path, "ods202", config=config)
    config["files"]["ods202"]["sha256"] = sha256_file(path)
    assert verify_snapshot(path, "ods202", config=config) == sha256_file(path)


# --------------------------------------------------------------------------
# point-in-time rules
# --------------------------------------------------------------------------

def test_later_version_is_invisible_until_it_is_published():
    ua = one_unit([
        msg("A", 1, "forced", "active", start=4, end=8, pub=5.5),
        msg("A", 2, "forced", "active", start=4, end=20, pub=10.5),
    ])
    at = lambda d: _features_at(ua, day_ns(d), CFG, day_ns(0))
    assert at(5)["n_forced_30d"] == 0               # published after midnight of day 5
    assert at(9)["in_forced_now"] == 0.0            # v1 says the outage ended day 8
    assert at(9)["n_forced_30d"] == 1
    assert at(11)["in_forced_now"] == 1.0           # v2 (published day 10.5) extends it


def test_dismissal_is_not_applied_backwards():
    ua = one_unit([
        msg("D", 1, "forced", "active", start=3, end=4, pub=3.25),
        msg("D", 2, "forced", "dismissed", start=3, end=4, pub=20),
    ])
    assert _features_at(ua, day_ns(10), CFG, day_ns(0))["n_forced_30d"] == 1
    assert _features_at(ua, day_ns(25), CFG, day_ns(0))["n_forced_30d"] == 0


def test_forced_message_must_have_begun():
    # Announced on day 2 for an outage that starts on day 6 (a pre-announced "forced" message).
    rows = [msg("E", 1, "forced", "active", start=6, end=7, pub=2)]
    for must_begin in (True, False):
        cfg = PanelConfig(**{**CFG.as_dict(), "forced_must_have_begun": must_begin})
        ua = one_unit(rows, cfg)
        f = _features_at(ua, day_ns(4), cfg, day_ns(0))
        assert f["n_forced_30d"] == 0 and f["in_forced_now"] == 0.0
        assert f["no_prior_forced"] == 1.0


def test_features_do_not_change_when_future_versions_are_removed():
    """Leakage guard: features at t equal features computed from data published before t."""
    rows = []
    rng = np.random.default_rng(7)
    for i in range(14):
        kind = "forced" if i % 2 == 0 else "planned"
        start = float(rng.integers(2, 55))
        end = start + float(rng.integers(1, 6))
        pub0 = max(start - float(rng.integers(0, 3)) + (0.1 if kind == "forced" else -4), 0.5)
        rows.append(msg(f"M{i}", 1, kind, "active", start, end, pub0))
        if i % 3 == 0:  # a later revision that changes the end and sometimes dismisses
            rows.append(msg(f"M{i}", 2, kind, "dismissed" if i % 6 == 0 else "active",
                            start, end + 3, pub0 + float(rng.integers(2, 20))))
    rows.append(msg("LATE", 1, "planned", "active", 70, 71, 66))
    full_versions = frame(rows)
    for must_begin in (True, False):
        cfg = PanelConfig(**{**CFG.as_dict(), "forced_must_have_begun": must_begin})
        ua_full = build_unit_arrays(full_versions, cfg)[0]
        for day in (5, 12, 20, 33, 47, 60):
            t = ts(day)
            truncated = add_pub_next(full_versions[full_versions["pub"] < t])
            if truncated.empty:
                continue
            ua_cut = build_unit_arrays(truncated, cfg)[0]
            a = _features_at(ua_full, int(t.value), cfg, day_ns(0))
            b = _features_at(ua_cut, int(t.value), cfg, day_ns(0))
            assert a == b, f"features at day {day} leak later information: {a} vs {b}"


def test_planned_features():
    ua = one_unit([
        msg("P", 1, "planned", "active", start=15, end=16, pub=1),
        msg("Q", 1, "planned", "dismissed", start=12, end=13, pub=1),
    ])
    assert _features_at(ua, day_ns(10), CFG, day_ns(0))["planned_start_in_h"] == 1.0   # day 15 in (10, 20]
    assert _features_at(ua, day_ns(3), CFG, day_ns(0))["planned_start_in_h"] == 0.0    # day 15 not in (3, 13]
    assert _features_at(ua, day_ns(17), CFG, day_ns(0))["planned_ended_7d"] == 1.0     # ended day 16
    assert _features_at(ua, day_ns(30), CFG, day_ns(0))["planned_ended_7d"] == 0.0


# --------------------------------------------------------------------------
# labels
# --------------------------------------------------------------------------

def label_fixture():
    return frame([
        msg("A", 1, "forced", "active", start=10, end=11, pub=10.04),
        msg("B", 1, "forced", "active", start=11.5, end=12, pub=11.54),   # 12 h after A ends -> same episode
        msg("C", 1, "forced", "active", start=30, end=30.5, pub=30.04),
        msg("X", 1, "forced", "active", start=3, end=4, pub=3.25),         # later dismissed
        msg("X", 2, "forced", "dismissed", start=3, end=4, pub=40),
        msg("END", 1, "planned", "active", start=80, end=81, pub=60),      # moves the snapshot to day 60
    ])


def test_label_ignores_a_message_that_was_later_dismissed():
    rows = [
        msg("X", 1, "forced", "active", start=3, end=4, pub=3.25),
        msg("X", 2, "forced", "dismissed", start=3, end=4, pub=40),
        msg("END", 1, "planned", "active", start=80, end=81, pub=60),
    ]
    panel, _ = build_panel(frame(rows), CFG)
    assert panel["y"].sum() == 0   # the only forced message was dismissed: no event ever happened


def test_labels_explicit_days():
    panel, _ = build_panel(label_fixture(), CFG)
    y = {int((t - T0).days): v for t, v in zip(panel["t"], panel["y"])}
    assert y[1] == 1     # (1, 11] contains the episode start on day 10 (the dismissed day-3 message does not count)
    assert y[2] == 1
    assert y[10] == 0    # an episode starting exactly at t is not in (t, t + H]
    assert y[11] == 0    # B starts on day 11.5 but is merged into A's episode: no new start
    assert y[22] == 1    # (22, 32] contains C on day 30
    assert y[40] == 0


def test_label_complete_flag_respects_buffer():
    cfg = PanelConfig(**{**CFG.as_dict(), "label_buffer_days": 2.0})
    panel, meta = build_panel(label_fixture(), cfg)
    snapshot = pd.Timestamp(meta["snapshot_ts"])
    cut = snapshot - pd.Timedelta(days=cfg.label_buffer_days)
    last_ok = panel.loc[panel["label_complete"], "t"].max()
    first_bad = panel.loc[~panel["label_complete"], "t"].min()
    assert last_ok + pd.Timedelta(days=cfg.horizon_days) <= cut
    assert first_bad + pd.Timedelta(days=cfg.horizon_days) > cut


def test_first_seen_entry_and_burn_in():
    rows = [
        msg("OLD", 1, "forced", "active", start=5, end=6, pub=5.04, unit="OLD"),
        msg("NEW", 1, "forced", "active", start=40, end=41, pub=40.04, unit="NEW"),
        msg("END", 1, "planned", "active", start=90, end=91, pub=70, unit="OLD"),
    ]
    cfg = PanelConfig(**{**CFG.as_dict(), "entry_mode": "first_seen", "burn_in_days": 5})
    panel, _ = build_panel(frame(rows), cfg)
    first = panel.groupby("unit_id")["t"].min()
    assert first["OLD"] == ts(5) + pd.Timedelta(days=5)   # entry = day of first publication, + burn-in
    assert first["NEW"] == ts(40) + pd.Timedelta(days=5)
    gl = PanelConfig(**{**CFG.as_dict(), "entry_mode": "global", "burn_in_days": 0})
    panel_g, _ = build_panel(frame(rows), gl)
    assert panel_g.groupby("unit_id")["t"].min()["NEW"] == T0


def test_features_as_of_matches_panel_row():
    rows = label_fixture()
    panel, _ = build_panel(rows, CFG)
    t = ts(35)
    from_panel = panel[(panel["t"] == t)].iloc[0]
    as_of = features_as_of(rows, CFG, t).iloc[0]
    for name in ("n_forced_7d", "n_forced_30d", "n_forced_90d", "in_forced_now",
                 "log_days_since_forced", "past_forced_rate"):
        assert as_of[name] == pytest.approx(from_panel[name])


# --------------------------------------------------------------------------
# splits
# --------------------------------------------------------------------------

def test_split_purges_label_windows_and_embargo():
    days = pd.date_range("2024-06-01", "2026-06-01", freq="D", tz="UTC")
    panel = pd.DataFrame({"t": days, "unit_id": "U1", "y": 0, "label_complete": True,
                          "fuel": "NG"})
    fold = FoldSpec("test_2025", "2025-01-01", "2025-12-31")
    horizon, embargo = 30, 7
    train, test = make_split(panel, fold, horizon, embargo)
    assert train["t"].max() + pd.Timedelta(days=horizon + embargo) <= pd.Timestamp("2025-01-01", tz="UTC")
    assert test["t"].min() == pd.Timestamp("2025-01-01", tz="UTC")
    assert test["t"].max() == pd.Timestamp("2025-12-31", tz="UTC")
    assert train["t"].max() < test["t"].min()


def test_split_excludes_incomplete_labels():
    days = pd.date_range("2025-06-01", "2026-03-01", freq="D", tz="UTC")
    panel = pd.DataFrame({"t": days, "unit_id": "U1", "y": 0,
                          "label_complete": days < pd.Timestamp("2026-02-01", tz="UTC"),
                          "fuel": "NG"})
    _, test = make_split(panel, FoldSpec("t", "2026-01-01", None), 30, 0)
    assert test["t"].max() < pd.Timestamp("2026-02-01", tz="UTC")


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------

def test_auc_rank_matches_sklearn_with_ties():
    from sklearn.metrics import roc_auc_score
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 500)
    score = np.round(rng.random(500) + 0.3 * y, 1)   # many ties
    assert auc_rank(y, score) == pytest.approx(roc_auc_score(y, score))
    assert np.isnan(auc_rank(np.zeros(5, dtype=int), np.arange(5)))


def test_bootstrap_is_seeded_and_resamples_units_not_rows():
    rng = np.random.default_rng(3)
    units = np.repeat(np.arange(12), 40)
    y = (rng.random(len(units)) < 0.3).astype(int)
    scores = {"B1": rng.random(len(units)), "B2": rng.random(len(units)),
              "M1": np.clip(y * 0.4 + rng.random(len(units)) * 0.6, 0, 1)}
    a = clustered_bootstrap(y, scores, units, n_boot=60, seed=5)
    b = clustered_bootstrap(y, scores, units, n_boot=60, seed=5)
    assert a == b
    lo, hi = a["ci95"]["auc_M1"]
    assert lo < auc_rank(y, scores["M1"]) < hi
    lo, hi = a["ci95"]["d_auc_M1_B1"]
    assert hi > 0 and lo < hi


def test_calibration_summary_perfectly_calibrated_has_small_ece():
    rng = np.random.default_rng(2)
    p = rng.random(20000)
    y = (rng.random(20000) < p).astype(int)
    cal = calibration_summary(y, p)
    assert cal["ece"] < 0.03
    assert cal["slope"] == pytest.approx(1.0, abs=0.1)
