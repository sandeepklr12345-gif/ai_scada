"""The standard ``contract`` block for the six 600 MW routes.

Routes: ``GET /runtime/latest``, ``GET /runtime/raw``, ``GET /predictions/latest``, ``GET /decision/history``,
``POST /forecast`` and ``POST /decision``, and ``GET /runtime/series`` (B2). Additive: each reply gains one key, ``contract``, and no existing key
changes (see ``docs/API_CONTRACT.md``).

* Measured values (``/runtime/*``) are stamped MEASURED: source, unit, time basis and quality flags. The time
  basis says the clock is the replay's, not the plant's.
* Forecasts and decisions are stamped DERIVED: the recorded run behind them (the evaluation of the frozen
  forecast models, ``reports/forecasting/unit1_forecast_eval.json``) and the lineage (model file hashes, the
  evaluation, the skill against holding the last value). A DERIVED reply is refused with 500 when that run
  cannot be found, the same fail-closed rule as the outage routes: no derived value goes out unlabelled.

Nothing here computes a model, reads the database or writes a file. Hashes are cached by file identity.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from fastapi import HTTPException

from scripts.api import lineage
from scripts.api.contract import Lane, Origin, stamp

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "models" / "forecasting" / "600mw"
MODEL_FILES = (
    "600mw_2min_final.joblib", "600mw_10min_final.joblib", "600mw_30min_final.joblib",
    "600mw_forecasting_feature_manifest.json", "600mw_forecasting_model_metadata.json",
)
DECISION_ENGINE = PROJECT_ROOT / "scripts" / "decision_support" / "decision_engine.py"
EVALUATION_REPORT = ("forecasting", "unit1_forecast_eval.json")
MODEL_CARD = "docs/MODEL_CARD_unit1_forecast.md"
HORIZONS = ("2min", "10min", "30min")
FROZEN_VARIANT = "readme_replica"  # the evaluation's name for the frozen models as shipped

SOURCE_ID = "600 MW unit one-week operating data, historical replay"
UNIT_ID = "Unit 1, 600 MW coal-fired unit"
TIME_BASIS = ("replay clock: the time the replay was started plus the offsets of the stored week (two-minute steps), "
              "not a plant clock; the source file's own time label has no year or time zone")
NO_DETECTOR_STATES = ("UNAVAILABLE", "INSUFFICIENT_HISTORY")
SERIES_PAIRING = (
    "Each point holds the measured value at its time and, per horizon, the forecast issued that many minutes earlier in "
    "the same replay (exact timestamp match); residual is measured minus forecast; a forecast with no stored "
    "counterpart is null. Only the newest replay is returned. The hold-last-value baseline is the measured value one "
    "horizon earlier, so it is the measured column shifted and is not returned again.")


@lru_cache(maxsize=16)
def _sha256(path: str, mtime_ns: int, size: int) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_sha256(path: Path) -> Optional[str]:
    """SHA-256 of a file, cached by (path, modified time, size); None when the file is not there."""
    try:
        st = path.stat()
    except OSError:
        return None
    return _sha256(str(path), st.st_mtime_ns, st.st_size)


def _flag(text: str) -> str:
    return re.sub(r"[^A-Z0-9_]", "_", str(text).upper())[:40]


# --------------------------------------------------------------------------
# MEASURED: the two /runtime routes
# --------------------------------------------------------------------------

def measured_stamp(*, available: bool = True, quality_status: Optional[str] = None) -> Dict[str, Any]:
    """Contract block for a replayed 600 MW measurement. ``quality_status`` is the stored value's own flag."""
    quality = ["REPLAYED_NOT_LIVE", "REPLAY_CLOCK_NOT_PLANT_CLOCK"]
    if not available:
        quality.append("NO_DATA")
    elif quality_status and str(quality_status).upper() != "GOOD":
        quality.append("SOURCE_QUALITY_" + _flag(quality_status))
    return stamp(Origin.MEASURED, Lane.PLANT, source_id=SOURCE_ID, unit_id=UNIT_ID, time_basis=TIME_BASIS, quality=quality)


# --------------------------------------------------------------------------
# DERIVED: forecasts and decisions
# --------------------------------------------------------------------------

def _evaluation() -> Dict[str, Any]:
    """The report of the run that evaluated the frozen forecast models; 500 when it is missing or has no run id."""
    path = lineage.reports_dir().joinpath(*EVALUATION_REPORT)
    try:
        report = lineage.read_json(path)
    except (OSError, ValueError):
        report = None
    if not isinstance(report, dict) or not isinstance(report.get("run_id"), str):
        raise HTTPException(status_code=500, detail=(
            "The forecast evaluation report that records the run behind forecasts is missing or has no run id, so the "
            "lineage of a derived value cannot be stated. Regenerate it with scripts.forecasting_eval.unit1_eval."))
    return report


def skill_vs_persistence(report: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Mean skill over the chronological folds of the frozen models against holding the last value, per horizon."""
    summary = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    out: Dict[str, Optional[float]] = {}
    for horizon in HORIZONS:
        try:
            out[horizon] = float(summary[horizon]["variants"][FROZEN_VARIANT]["skill_mean_folds"])
        except (KeyError, TypeError, ValueError):
            out[horizon] = None
    return out


def _quality(skill: Dict[str, Optional[float]]) -> List[str]:
    flags = ["TRAINED_AND_EVALUATED_ON_ONE_WEEK"]
    for horizon, value in skill.items():
        if value is None:
            flags.append(f"SKILL_VS_PERSISTENCE_UNKNOWN_{horizon.upper()}")
        elif value <= 0:
            flags.append(f"SKILL_VS_PERSISTENCE_NOT_POSITIVE_{horizon.upper()}")
    return flags


def _lineage(report: Dict[str, Any], skill: Dict[str, Optional[float]]) -> Dict[str, Any]:
    return {
        "run_role": ("evaluation of the frozen forecast models; it is not the run that produced a value, which the "
                     "frozen models compute from the replayed or supplied features when asked"),
        "evaluation_report": "/".join(EVALUATION_REPORT),
        "evaluation_created_utc": report.get("created_utc"),
        "evaluation_data_sha256": report.get("data_sha256"),
        "model_card": MODEL_CARD,
        "model_files_sha256": {name: file_sha256(MODEL_DIR / name) for name in MODEL_FILES},
        "skill_vs_persistence_mean_of_folds": skill,
    }


def forecast_stamp(*, has_values: bool = True) -> Dict[str, Any]:
    """Contract block for forecasts (``/forecast``, ``/predictions/latest``)."""
    report = _evaluation()
    skill = skill_vs_persistence(report)
    quality = _quality(skill) + ([] if has_values else ["NO_STORED_PREDICTIONS"])
    return stamp(Origin.DERIVED, Lane.PLANT, run_id=report["run_id"], source_id=SOURCE_ID, unit_id=UNIT_ID,
                 time_basis=TIME_BASIS, quality=quality, lineage=_lineage(report, skill))


def decision_stamp(*, anomaly_state: Optional[str] = None, has_values: bool = True, flags: Sequence[str] = ()) -> Dict[str, Any]:
    """Contract block for decisions (``/decision``, ``/decision/history``). The run is the evaluation of the
    forecasts that feed the rules; the rules themselves have no recorded evaluation run (``rules_evaluation_run``)."""
    report = _evaluation()
    skill = skill_vs_persistence(report)
    quality = _quality(skill)
    if anomaly_state and str(anomaly_state).upper() in NO_DETECTOR_STATES:
        quality.append("ANOMALY_STATE_" + _flag(anomaly_state))
    if not has_values:
        quality.append("NO_STORED_EVENTS")
    quality.extend(f for f in flags if f not in quality)
    lineage_block = _lineage(report, skill)
    lineage_block.update(
        rule_engine_file=DECISION_ENGINE.relative_to(PROJECT_ROOT).as_posix(),
        rule_engine_sha256=file_sha256(DECISION_ENGINE),
        rules_evaluation_run=None,
        inputs="forecasts and a ten-minute persistence residual from current and lagged power, with optional caller escalation",
    )
    return stamp(Origin.DERIVED, Lane.PLANT, run_id=report["run_id"], source_id=SOURCE_ID, unit_id=UNIT_ID,
                 time_basis=TIME_BASIS, quality=quality, lineage=lineage_block)


def series_stamp(*, has_measurements: bool = True, has_forecasts: bool = True, source_quality: Optional[str] = None,
                 flags: Sequence[str] = ()) -> Dict[str, Any]:
    """Contract block for ``GET /runtime/series``, which mixes measured values with forecasts and residuals.

    The block is the DERIVED one of the forecasts (so it is refused with 500 when the evaluation run cannot be found).
    The measured column is described by the MEASURED block under ``lineage.measured_values``; ``flags`` are extra
    quality flags from the series itself."""
    block = forecast_stamp(has_values=has_forecasts)
    block["quality"].extend(f for f in (() if has_measurements else ("NO_DATA",)) + tuple(flags) if f not in block["quality"])
    block["lineage"]["measured_values"] = measured_stamp(available=has_measurements, quality_status=source_quality)
    block["lineage"]["pairing"] = SERIES_PAIRING
    return block
