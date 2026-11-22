"""Point-in-time unit-day panel for forced-outage risk.

One row per generating unit and day t (00:00 UTC). Every feature is computed
from the message versions that had been PUBLISHED STRICTLY BEFORE t; the label
uses the final record: "a forced-outage episode starts in (t, t + H]".

Design rules (each has a unit test in test_outage_risk.py):
* a version is known at t iff pub < t <= pub_next (never a later revision);
* a forced message only counts once it has begun (start < t), so an outage
  announced a few minutes early cannot leak into the label it defines;
* dismissed messages are ignored, but a message that was Active when t was
  scored stays counted for that t even if it was dismissed later;
* back-to-back forced messages are merged into episodes (gap <= merge_gap);
* rows whose label window is not fully observed are flagged, never used.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from scripts.outage_risk.elia_data import FOREVER
from scripts.outage_risk.episodes import merge_intervals

NS_DAY = 86_400 * 10**9
FOREVER_NS = int(FOREVER.value)

FEATURES: List[str] = [
    "log_days_since_forced",
    "no_prior_forced",
    "n_forced_7d",
    "n_forced_30d",
    "n_forced_90d",
    "in_forced_now",
    "planned_start_in_h",
    "planned_ended_7d",
    "log_pmax",
    "past_forced_rate",
]
RECENCY_FEATURES: List[str] = ["log_days_since_forced", "no_prior_forced"]


@dataclass(frozen=True)
class PanelConfig:
    horizon_days: int = 30
    merge_gap_hours: float = 24.0
    data_start: str = "2024-01-01"
    # 'first_seen': a unit enters the panel on the day its first message was
    # published (no invented exposure before it existed in the data);
    # 'global': every unit is at risk from data_start (the project's earlier
    # experiment).
    entry_mode: str = "first_seen"
    burn_in_days: int = 90
    # Forced outages can be published up to ~a day after they start, so the
    # last days before the snapshot are incompletely observed.
    label_buffer_days: float = 2.0
    forced_must_have_begun: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class UnitArrays:
    unit_id: str
    unit_name: str
    pub: np.ndarray
    pub_next: np.ndarray
    start: np.ndarray
    end: np.ndarray
    forced: np.ndarray
    active: np.ndarray
    pmax_pub_sorted: np.ndarray
    pmax_sorted: np.ndarray
    first_pub: int
    final_ep_start: np.ndarray


def _ns(series: pd.Series) -> np.ndarray:
    """tz-aware datetime Series -> int64 nanoseconds since the epoch."""
    return (
        series.dt.tz_convert("UTC").dt.tz_localize(None).astype("datetime64[ns]")
        .astype("int64")
        .to_numpy()
    )


def build_unit_arrays(versions: pd.DataFrame, cfg: PanelConfig) -> List[UnitArrays]:
    """Pre-compute per-unit numpy arrays (the inner loop is pure numpy)."""
    gap = int(cfg.merge_gap_hours * 3600 * 10**9)
    units: List[UnitArrays] = []
    for unit_id, group in versions.groupby("unit_id", sort=True):
        pub = _ns(group["pub"])
        pub_next = _ns(group["pub_next"])
        start = _ns(group["start"])
        end = _ns(group["end"])
        forced = (group["kind"] == "forced").to_numpy()
        active = (group["status"] == "active").to_numpy()
        pmax = group["pmax"].to_numpy(dtype=float)

        order = np.argsort(pub, kind="stable")
        final = (pub_next == FOREVER_NS) & forced & active
        ep_start, _ = merge_intervals(start[final], end[final], gap)

        units.append(
            UnitArrays(
                unit_id=str(unit_id),
                unit_name=str(group["unit_name"].iloc[0]),
                pub=pub,
                pub_next=pub_next,
                start=start,
                end=end,
                forced=forced,
                active=active,
                pmax_pub_sorted=pub[order],
                pmax_sorted=pmax[order],
                first_pub=int(pub.min()),
                final_ep_start=ep_start,
            )
        )
    return units


def _features_at(
    ua: UnitArrays, t: int, cfg: PanelConfig, entry_ns: int
) -> Dict[str, float]:
    gap = int(cfg.merge_gap_hours * 3600 * 10**9)
    horizon = cfg.horizon_days * NS_DAY

    known = (ua.pub < t) & (ua.pub_next >= t)

    forced_mask = known & ua.forced & ua.active
    if cfg.forced_must_have_begun:
        forced_mask &= ua.start < t
    ep_start, ep_end = merge_intervals(ua.start[forced_mask], ua.end[forced_mask], gap)
    if ep_start.size and not cfg.forced_must_have_begun:
        keep = ep_start < t
        ep_start, ep_end = ep_start[keep], ep_end[keep]

    total = int(ep_start.size)
    if total:
        days_since = (t - int(ep_start.max())) / NS_DAY
        no_prior = 0.0
        in_now = float(bool(np.any(ep_end > t)))
    else:
        days_since = max((t - entry_ns) / NS_DAY, 0.0)
        no_prior = 1.0
        in_now = 0.0

    planned = known & ~ua.forced & ua.active
    planned_start_in_h = float(
        bool(np.any(planned & (ua.start > t) & (ua.start <= t + horizon)))
    )
    planned_ended_7d = float(
        bool(np.any(planned & (ua.end > t - 7 * NS_DAY) & (ua.end <= t)))
    )

    idx = int(np.searchsorted(ua.pmax_pub_sorted, t, side="left")) - 1
    pmax = float(ua.pmax_sorted[idx if idx >= 0 else 0])

    observed_days = max((t - entry_ns) / NS_DAY, 30.0)
    return {
        "log_days_since_forced": float(np.log1p(days_since)),
        "no_prior_forced": no_prior,
        "n_forced_7d": float(np.count_nonzero(ep_start >= t - 7 * NS_DAY)),
        "n_forced_30d": float(np.count_nonzero(ep_start >= t - 30 * NS_DAY)),
        "n_forced_90d": float(np.count_nonzero(ep_start >= t - 90 * NS_DAY)),
        "in_forced_now": in_now,
        "planned_start_in_h": planned_start_in_h,
        "planned_ended_7d": planned_ended_7d,
        "log_pmax": float(np.log1p(pmax)),
        "past_forced_rate": total / observed_days,
    }


def _entry_ns(ua: UnitArrays, cfg: PanelConfig, data_start_ns: int) -> int:
    if cfg.entry_mode == "global":
        return data_start_ns
    if cfg.entry_mode != "first_seen":
        raise ValueError(f"unknown entry_mode: {cfg.entry_mode}")
    first_day = (ua.first_pub // NS_DAY) * NS_DAY
    return max(first_day, data_start_ns)


def snapshot_time(versions: pd.DataFrame) -> pd.Timestamp:
    """Latest publication time in the snapshot (the snapshot's own clock)."""
    return versions.loc[versions["pub"] < FOREVER, "pub"].max()


def build_panel(
    versions: pd.DataFrame,
    cfg: PanelConfig,
    fuel: Optional[Dict[str, str]] = None,
    snapshot_ts: Optional[pd.Timestamp] = None,
) -> Tuple[pd.DataFrame, dict]:
    """Daily unit panel from data_start (+entry, +burn-in) to the snapshot day.

    ``snapshot_ts`` fixes the snapshot clock when ``versions`` is a filtered
    subset, so dropping the newest rows does not move the label window.
    """
    fuel = fuel or {}
    snap_ts = snapshot_time(versions) if snapshot_ts is None else snapshot_ts
    snap_ns = int(snap_ts.value)
    snap_day_ns = (snap_ns // NS_DAY) * NS_DAY
    label_end_ns = snap_ns - int(cfg.label_buffer_days * NS_DAY)
    horizon = cfg.horizon_days * NS_DAY
    data_start_ns = int(pd.Timestamp(cfg.data_start, tz="UTC").value)

    rows = []
    for ua in build_unit_arrays(versions, cfg):
        entry = _entry_ns(ua, cfg, data_start_ns)
        first_t = entry + cfg.burn_in_days * NS_DAY
        for t in range(first_t, snap_day_ns + 1, NS_DAY):
            feats = _features_at(ua, t, cfg, entry)
            lo = int(np.searchsorted(ua.final_ep_start, t, side="right"))
            hi = int(np.searchsorted(ua.final_ep_start, t + horizon, side="right"))
            feats.update(
                unit_id=ua.unit_id,
                unit_name=ua.unit_name,
                fuel=fuel.get(ua.unit_name, "UNMAPPED"),
                t_ns=t,
                y=int(hi > lo),
                label_complete=bool(t + horizon <= label_end_ns),
            )
            rows.append(feats)

    panel = pd.DataFrame(rows)
    panel["t"] = pd.to_datetime(panel["t_ns"], unit="ns", utc=True)
    meta = {
        "snapshot_ts": snap_ts.isoformat(),
        "label_end": pd.Timestamp(label_end_ns, unit="ns", tz="UTC").isoformat(),
        "n_units": int(panel["unit_id"].nunique()),
        "n_rows": int(len(panel)),
        "config": cfg.as_dict(),
    }
    return panel.drop(columns=["t_ns"]), meta


def features_as_of(
    versions: pd.DataFrame,
    cfg: PanelConfig,
    as_of: pd.Timestamp,
    fuel: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """Features for every unit already in the data at ``as_of`` (no label)."""
    fuel = fuel or {}
    t = int(pd.Timestamp(as_of).tz_convert("UTC").value)
    data_start_ns = int(pd.Timestamp(cfg.data_start, tz="UTC").value)
    rows = []
    for ua in build_unit_arrays(versions, cfg):
        entry = _entry_ns(ua, cfg, data_start_ns)
        if t < entry + cfg.burn_in_days * NS_DAY:
            continue
        feats = _features_at(ua, t, cfg, entry)
        feats.update(
            unit_id=ua.unit_id,
            unit_name=ua.unit_name,
            fuel=fuel.get(ua.unit_name, "UNMAPPED"),
        )
        rows.append(feats)
    return pd.DataFrame(rows)
