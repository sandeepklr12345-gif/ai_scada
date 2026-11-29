"""Read-only series for the trend view: the measured 600 MW power with the forecasts made for the same moments.

``GET /runtime/series?tag=power&last=120`` (see ``docs/API_CONTRACT.md``). Plant-signals lane only: the rows are read
under the 600 MW lane key of ``config/lane_keys.json``, one table per query (measurements, then forecasts), never joined.

What a point holds, for the time ``t`` of a stored measurement:

* ``measured``: the stored value at ``t``;
* ``forecast_<h>min``: the forecast that was issued ``h`` minutes before ``t`` (stored under the issue time, with its
  horizon), so it is the forecast *for* ``t``; ``null`` when no such forecast is stored;
* ``residual_<h>min``: ``measured - forecast_<h>min`` (signed; ``null`` when the forecast is).

Only the newest replay is returned. Replay timestamps are the time the replay was started plus the stored week's
offsets, so two replays started within eight days overlap on the clock and cannot be ordered by timestamp. Rows are taken
in the order they were stored, and the series stops at the last restart: a step back in time, a repeat, or a jump of
more than an hour. (A restart that happens to land within an hour after the end of the previous replay looks like one
more step and cannot be told apart.)

The hold-last-value baseline is the measured value one horizon earlier, so it is the ``measured`` column shifted and is
not returned again. Nothing here reads the database itself: it calls two read methods of the storage object.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Dict, List, Optional

from scripts.api import lane_keys

DOMAIN = "600MW"
PLANT_LANE = "plant_signals"
PREDICTION_TYPE = "power_forecast"
HORIZONS_MINUTES = (2, 10, 30)
STEP_MINUTES = 2  # one row of the stored week
DEFAULT_LAST = 120  # four hours
MAX_LAST = 720  # one day
MAX_STEP = timedelta(minutes=60)


@dataclass(frozen=True)
class SeriesTag:
    parameter_id: int
    unit: str


# The replay stores one measured tag, the power output (parameter 1). The other 71 raw tags exist only in the latest
# snapshot (``/runtime/raw``), so they have no history to serve.
TAGS: Dict[str, SeriesTag] = {"power": SeriesTag(parameter_id=1, unit="MW")}


@dataclass
class Series:
    tag: str
    unit: str
    points: List[Dict[str, Any]]
    window: Dict[str, Any]
    flags: List[str]
    source_quality: Optional[str]
    has_forecasts: bool


def _check(tag: Any, last: Any) -> SeriesTag:
    spec = TAGS.get(tag) if isinstance(tag, str) else None
    if spec is None:
        raise ValueError(f"Unknown tag. Available: {', '.join(sorted(TAGS))}.")
    if not isinstance(last, int) or isinstance(last, bool) or not 1 <= last <= MAX_LAST:
        raise ValueError(f"last must be a whole number from 1 to {MAX_LAST}.")
    return spec


def latest_run(rows: List[Dict[str, Any]]) -> tuple:
    """The newest rows that form one replay, and how many older rows were left out.

    ``rows`` are in storage order (oldest first). A step back, a repeat, or a gap above ``MAX_STEP`` starts a new run."""
    start = 0
    for i in range(len(rows) - 1, 0, -1):
        step = rows[i]["timestamp"] - rows[i - 1]["timestamp"]
        if step <= timedelta(0) or step > MAX_STEP:
            start = i
            break
    return rows[start:], start


def column(prefix: str, horizon: int) -> str:
    return f"{prefix}_{horizon}min"


def read(storage: Any, tag: str = "power", last: int = DEFAULT_LAST) -> Series:
    """The series for ``tag``. ValueError for an unknown tag or a ``last`` out of range."""
    spec = _check(tag, last)
    key = lane_keys.key_for(DOMAIN)
    if key.lane != PLANT_LANE:
        raise RuntimeError(f"{DOMAIN} is configured under the {key.lane} lane, not {PLANT_LANE}")

    rows = storage.get_measurement_series(
        source_id=key.source_id, equipment_id=key.equipment_id, parameter_id=spec.parameter_id, limit=last)
    run, left_out = latest_run(rows)

    issued: Dict[tuple, float] = {}
    if run:
        lead = max(HORIZONS_MINUTES)
        forecasts = storage.get_prediction_series(
            source_id=key.source_id, equipment_id=key.equipment_id, prediction_type=PREDICTION_TYPE,
            since=run[0]["timestamp"] - timedelta(minutes=lead), until=run[-1]["timestamp"],
            limit=len(HORIZONS_MINUTES) * (len(run) + lead // STEP_MINUTES))
        for row in forecasts:  # oldest first, so a repeated (time, horizon) keeps the one stored last
            issued[(row["timestamp"], row["prediction_horizon_minutes"])] = row["predicted_value"]

    points: List[Dict[str, Any]] = []
    unpaired = False
    source_quality = None
    for row in run:
        point = {"measurement_id": row["measurement_id"], "timestamp": row["timestamp"], "measured": row["value"],
                 "quality_status": row["quality_status"]}
        for horizon in HORIZONS_MINUTES:
            value = issued.get((row["timestamp"] - timedelta(minutes=horizon), horizon))
            point[column("forecast", horizon)] = value
            point[column("residual", horizon)] = None if value is None else row["value"] - value
            unpaired = unpaired or value is None
        if source_quality is None and str(row["quality_status"]).upper() != "GOOD":
            source_quality = row["quality_status"]
        points.append(point)

    flags = (["WINDOW_CUT_AT_REPLAY_RESTART"] if left_out else []) + (["FORECAST_UNPAIRED_FOR_SOME_POINTS"] if unpaired else [])
    window = {"requested_last": last, "n_points": len(points),
              "first_timestamp": points[0]["timestamp"] if points else None,
              "last_timestamp": points[-1]["timestamp"] if points else None,
              "earlier_rows_left_out": left_out}
    has_forecasts = any(p[column("forecast", h)] is not None for p in points for h in HORIZONS_MINUTES)
    return Series(tag=tag, unit=spec.unit, points=points, window=window, flags=flags,
                  source_quality=source_quality or ("GOOD" if points else None), has_forecasts=has_forecasts)
