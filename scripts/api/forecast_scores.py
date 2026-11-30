"""Read-only scoring of the stored 600 MW power forecasts against the power measured later.

``GET /runtime/forecast-scores?last=720`` (see ``docs/API_CONTRACT.md``). It reads the same window as
``GET /runtime/series`` (``series.read``: newest replay only, one table per query) and, per horizon ``h``, compares
on the same moments:

* the forecast for ``t``, issued ``h`` minutes before ``t``, with the power measured at ``t``;
* persistence (the power measured at ``t - h``, held) with the same measured power.

A moment counts only when both the forecast and the persistence value exist, so both are scored on the same pairs.
The scores are mean absolute error, root mean square error and bias (mean of measured minus predicted), in MW, and the
RMSE skill ``1 - RMSE_forecast / RMSE_persistence`` (positive: the forecast is closer than persistence).

This is a descriptive comparison over one window of replayed history, not a declared test with a pass mark: the replay
is the stored week of the real unit, consecutive points overlap, and a window of a day holds at most 720 moments.
Below ``MIN_PAIRS`` moments no comparison is stated.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from scripts.api import series

MIN_PAIRS = 30  # one hour of two-minute steps
DEFAULT_LAST = series.MAX_LAST

LOWER = "LOWER_RMSE_THAN_PERSISTENCE"
NOT_LOWER = "NOT_LOWER_RMSE_THAN_PERSISTENCE"
TOO_FEW = "TOO_FEW_PAIRS"

READING = ("Scores of the stored forecasts against the power measured later, over this window of the newest replay, next "
           "to persistence (the last measured value held) on the same moments. Descriptive only: one window of "
           "replayed history, overlapping moments, no declared pass mark.")


def _errors(pairs: Sequence[Tuple[float, float]]) -> Dict[str, float]:
    """MAE, RMSE and bias (mean of measured minus predicted) of (measured, predicted) pairs."""
    residuals = [measured - predicted for measured, predicted in pairs]
    n = len(residuals)
    return {"mae": sum(abs(r) for r in residuals) / n,
            "rmse": math.sqrt(sum(r * r for r in residuals) / n),
            "bias": sum(residuals) / n}


def score_points(points: Sequence[Dict[str, Any]], horizons: Sequence[int] = series.HORIZONS_MINUTES,
                 min_pairs: int = MIN_PAIRS) -> List[Dict[str, Any]]:
    """Per horizon: the number of scored moments, the errors of forecast and persistence, the skill and the comparison.

    ``points`` are those of ``series.read`` (one replay, oldest first)."""
    measured_at = {p["timestamp"]: float(p["measured"]) for p in points if p["measured"] is not None}
    scores: List[Dict[str, Any]] = []
    for h in horizons:
        forecast_pairs: List[Tuple[float, float]] = []
        held_pairs: List[Tuple[float, float]] = []
        for p in points:
            forecast = p.get(series.column("forecast", h))
            held = measured_at.get(p["timestamp"] - timedelta(minutes=h))
            if forecast is None or held is None or p["measured"] is None:
                continue
            measured = float(p["measured"])
            forecast_pairs.append((measured, float(forecast)))
            held_pairs.append((measured, held))
        n = len(forecast_pairs)
        entry: Dict[str, Any] = {"horizon_minutes": h, "n_pairs": n, "forecast": None, "persistence": None,
                                 "rmse_skill": None, "comparison": TOO_FEW}
        if n >= min_pairs:
            model, held = _errors(forecast_pairs), _errors(held_pairs)
            skill: Optional[float] = None if held["rmse"] == 0 else 1 - model["rmse"] / held["rmse"]
            entry.update(forecast=model, persistence=held, rmse_skill=skill,
                         comparison=LOWER if model["rmse"] < held["rmse"] else NOT_LOWER)
        scores.append(entry)
    return scores


def flags(scores: Sequence[Dict[str, Any]]) -> List[str]:
    """Quality flags for the contract block: one per horizon that was not compared or did not beat persistence."""
    out: List[str] = []
    for entry in scores:
        h = entry["horizon_minutes"]
        if entry["comparison"] == TOO_FEW:
            out.append(f"TOO_FEW_SCORED_PAIRS_{h}MIN")
        elif entry["comparison"] == NOT_LOWER:
            out.append(f"STORED_FORECASTS_NOT_BETTER_THAN_PERSISTENCE_{h}MIN")
    return out


def read(storage: Any, last: int = DEFAULT_LAST) -> Tuple[series.Series, List[Dict[str, Any]]]:
    """The series window and its scores. ValueError for a ``last`` out of range (from ``series.read``)."""
    window = series.read(storage, "power", last)
    return window, score_points(window.points)
