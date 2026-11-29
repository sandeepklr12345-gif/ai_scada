"""Read-only API for the Elia forced-outage risk evaluation.

Serves the report written by ``python -m scripts.outage_risk.evaluate``. It
never computes anything and never writes: it only reads
``elia_risk_evaluation.json`` and returns a trimmed, labelled view of it.

Scope: fleet-level research on Belgian generating units from a historical
snapshot. It is not a property of the 600 MW unit and not a live prediction.

Mount (already done in ``scripts/api/main.py``)::

    from scripts.api.outage_risk import router as outage_risk_router
    app.include_router(outage_risk_router)

The report directory defaults to ``reports/outage_risk`` and can be changed
with the ``OUTAGE_RISK_REPORT_DIR`` environment variable.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from scripts.api.contract import Lane, Origin, stamp

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPORT_NAME = "elia_risk_evaluation.json"
ROBUSTNESS_NAME = "elia_robustness.json"
ENV_VAR = "OUTAGE_RISK_REPORT_DIR"

router = APIRouter(prefix="/outage-risk", tags=["outage-risk (read-only, research)"])

_MISSING = {
    REPORT_NAME: (
        "The Elia outage-risk report has not been generated. Run "
        "'python -m scripts.outage_risk.evaluate --ods202 <ods202.csv> "
        "--ods039 <ods039.csv>' (see config/elia_snapshot.json for the "
        "expected files)."
    ),
    ROBUSTNESS_NAME: (
        "The Elia robustness report has not been generated. Run "
        "'python -m scripts.outage_risk.robustness --ods202 <ods202.csv> "
        "--ods039 <ods039.csv>' (settings are in config/elia_protocol.json)."
    ),
}


def report_path(name: str = REPORT_NAME) -> Path:
    base = os.environ.get(ENV_VAR)
    directory = Path(base) if base else PROJECT_ROOT / "reports" / "outage_risk"
    return directory / name


def load_report(name: str = REPORT_NAME) -> Dict[str, Any]:
    path = report_path(name)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=_MISSING[name])
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=500, detail="The outage-risk report could not be read."
        ) from error


def _envelope(report: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    data = report.get("data", {})
    ods202 = data.get("ods202") or {}
    # the robustness report stores the two hashes flat, the evaluation report nested
    actual = ods202.get("sha256") or data.get("ods202_sha256")
    expected = ods202.get("expected_sha256") or data.get("expected_ods202_sha256")
    snapshot_ts = (report.get("snapshot") or {}).get("snapshot_ts") or (
        (report.get("results") or {}).get("panel_meta") or {}
    ).get("snapshot_ts")
    code = report.get("code") or {}
    protocol = report.get("protocol") or {}
    matches = actual is not None and actual == expected
    if not report.get("run_id"):
        # a derived value is not served without the run that produced it
        raise HTTPException(status_code=500, detail="The report carries no run id, so its lineage cannot be stated. Regenerate it.")
    return {
        "status": "success",
        "origin": report.get("origin", "DERIVED"),
        "scope": report.get("scope"),
        "historical_snapshot": True,
        "run_id": report.get("run_id"),
        "created_utc": report.get("created_utc"),
        "snapshot_ts": snapshot_ts,
        "data_matches_expected_snapshot": matches,
        "licence": data.get("licence"),
        "attribution": data.get("attribution"),
        # additive: the standard contract block (see scripts/api/contract.py); the fields above are unchanged
        "contract": stamp(
            Origin.DERIVED, Lane.OUTAGE, run_id=report.get("run_id"), source_id="Elia open data (ods202, ods039)",
            time_basis=f"historical snapshot {snapshot_ts}" if snapshot_ts else "historical snapshot",
            quality=[] if matches else ["DATA_DOES_NOT_MATCH_EXPECTED_SNAPSHOT"],
            lineage={"report_created_utc": report.get("created_utc"), "code_git_head": code.get("git_head"),
                     "code_module_sha256": code.get("module_sha256"), "data_sha256": actual,
                     "protocol_sha256": protocol.get("sha256") if isinstance(protocol, dict) else None}),
        **payload,
    }


def _compact_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """One evaluation row without the reliability bins or full bootstrap."""
    row = {
        key: result.get(key)
        for key in ("mode", "fold", "horizon_days", "subset", "status")
    }
    if result.get("status") != "ok":
        row["reason"] = result.get("reason")
        return row
    models = result["models"]
    ci = (result.get("bootstrap") or {}).get("ci95", {})
    cal = result.get("calibration_M1") or {}
    row.update(
        n_test=result["n_test"],
        n_test_positive=result["n_test_positive"],
        n_test_units=result["n_test_units"],
        n_test_units_with_positive=result["n_test_units_with_positive"],
        auc={name: models[name]["auc"] for name in models},
        delta_auc_m1_vs_b1=ci.get("d_auc_M1_B1"),
        delta_auc_m1_vs_b2=ci.get("d_auc_M1_B2"),
        brier_skill_m1_vs_b1=models["M1"].get("brier_skill_vs_B1"),
        brier_skill_m1_vs_b1_ci95=ci.get("bss_M1_vs_B1"),
        calibration_slope_m1=cal.get("slope"),
        ece_m1=cal.get("ece"),
    )
    return row


def _headline(report: Dict[str, Any]) -> List[Dict[str, Any]]:
    """All-unit 30-day rows for every mode and fold (the declared comparison)."""
    primary = report.get("protocol", {}).get("primary", {})
    rows: List[Dict[str, Any]] = []
    for mode_name, block in report.get("modes", {}).items():
        for result in block.get("results", []):
            if result.get("subset") == "all" and result.get("horizon_days") == primary.get(
                "horizon_days", 30
            ):
                row = _compact_result(result)
                row["is_primary_comparison"] = mode_name == primary.get("mode")
                rows.append(row)
    return rows


@router.get("/summary")
def outage_risk_summary() -> Dict[str, Any]:
    """Headline results, protocol, data identity and caveats of the last run."""
    report = load_report()
    return _envelope(
        report,
        {
            "protocol": report.get("protocol"),
            "paper_reference": report.get("paper_reference"),
            "headline": _headline(report),
            "n_results_total": sum(
                len(block.get("results", [])) for block in report.get("modes", {}).values()
            ),
            "data": report.get("data"),
            "snapshot": report.get("snapshot"),
            "notes": report.get("notes"),
        },
    )


@router.get("/units")
def outage_risk_units(
    limit: int = Query(50, ge=1, le=200),
    fuel: Optional[str] = Query(None, max_length=32),
) -> Dict[str, Any]:
    """Latest per-unit M1 risk ranking from the historical snapshot."""
    report = load_report()
    latest = report.get("latest_scores")
    if not latest:
        raise HTTPException(status_code=404, detail="The report has no unit scores.")
    units = list(latest.get("units", []))
    if fuel is not None:
        units = [u for u in units if str(u.get("fuel", "")).lower() == fuel.lower()]
    return _envelope(
        report,
        {
            "as_of_utc": latest.get("as_of_utc"),
            "model": latest.get("model"),
            "note": latest.get("note"),
            "n_units_total": len(latest.get("units", [])),
            "n_units_returned": min(len(units), limit),
            "units": units[:limit],
        },
    )


def _compact_windows(windows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for w in windows:
        if w.get("status") != "ok":
            rows.append({"window": w.get("window"), "status": w.get("status")})
            continue
        models = w["models"]
        rows.append(
            {
                "window": w["window"],
                "status": "ok",
                "n_test": w["n_test"],
                "n_test_positive": w["n_test_positive"],
                "auc": {name: models[name]["auc"] for name in models},
                "delta_auc_m1_vs_b1_ci95": (w.get("bootstrap") or {}).get("ci95", {}).get("d_auc_M1_B1"),
            }
        )
    return rows


def _compact_pooled(pooled: Dict[str, Any]) -> Dict[str, Any]:
    models = pooled["models"]
    ci = (pooled.get("bootstrap") or {}).get("ci95", {})
    cal = pooled.get("calibration_M1") or {}
    return {
        "n_rows": pooled["n_rows"],
        "n_positive": pooled["n_positive"],
        "n_windows": pooled["n_windows"],
        "windows_m1_beats_b1": pooled["windows_M1_beats_B1"],
        "windows_m1_beats_b2": pooled["windows_M1_beats_B2"],
        "auc": {name: models[name]["auc"] for name in models},
        "delta_auc_m1_vs_b1_ci95": ci.get("d_auc_M1_B1"),
        "delta_auc_m1_vs_b2_ci95": ci.get("d_auc_M1_B2"),
        "brier_skill_m1_vs_b1": models["M1"].get("brier_skill_vs_B1"),
        "brier_skill_m1_vs_b1_ci95": ci.get("bss_M1_vs_B1"),
        "calibration_slope_m1": cal.get("slope"),
        "ece_m1": cal.get("ece"),
        "capture_top_units": pooled.get("capture"),
        "evidence_of_gain": pooled["evidence_of_gain"],
        "evidence_rule": pooled.get("evidence_rule"),
    }


def _compact_ablation(ablation: Dict[str, Any]) -> Dict[str, Any]:
    return {
        subset: {
            "n_positive": block["n_positive"],
            "auc_full": block["auc_full"],
            "auc_drop_without_group": {g: v["delta"] for g, v in block["without_group"].items()},
        }
        for subset, block in ablation.get("subsets", {}).items()
    }


def _compact_cell(cell: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "setting": cell.get("key"),
        "horizon_days": cell.get("horizon_days"),
        "merge_gap_hours": cell.get("merge_gap_hours"),
        "exclude_test_messages": cell.get("exclude_tests"),
        "exclude_uninformative_reasons": cell.get("exclude_uninformative"),
        "folds": {
            fold: (
                None
                if row is None
                else {
                    "delta_auc_m1_vs_b1": row.get("d_auc_M1_B1"),
                    "delta_auc_m1_vs_b1_ci95": row.get("d_auc_M1_B1_ci"),
                }
            )
            for fold, row in (cell.get("folds") or {}).items()
        },
    }


@router.get("/robustness")
def outage_risk_robustness(include_grid: bool = Query(False)) -> Dict[str, Any]:
    """Rolling-window result, split by unit type, feature-group ablation and the sensitivity grid.

    The grid has 36 settings x 2 folds; it is returned only with ``include_grid=true``.
    """
    report = load_report(ROBUSTNESS_NAME)
    results = report.get("results") or {}
    protocol = report.get("protocol") or {}
    grid = results.get("grid") or {}
    payload: Dict[str, Any] = {
        "protocol": {
            "file": protocol.get("file"),
            "sha256": protocol.get("sha256"),
            "declared_utc": protocol.get("declared_utc"),
            "primary": (protocol.get("content") or {}).get("primary"),
            "note": "Settings were written before the run and first committed to git afterwards (docs/BASELINE.md), so this is a declared protocol, not a registered pre-registration.",
        },
        "primary_rolling_windows": _compact_pooled(results["pooled"]),
        "windows": _compact_windows(results.get("windows", [])),
        "by_unit_type_pooled": results.get("by_fuel_pooled"),
        "strict_folds": {
            fold: {
                "auc": block.get("auc"),
                "by_unit_type": block.get("by_fuel"),
                "feature_group_ablation": _compact_ablation(block.get("ablation") or {}),
            }
            for fold, block in (results.get("strict_folds") or {}).items()
        },
        "grid_summary": grid.get("summary"),
        "post_hoc_checks": {
            "note": "Added after the first look at the results; not declared in advance. Explanations to confirm, not results.",
            "folds": results.get("post_hoc_checks"),
        },
    }
    if include_grid:
        payload["grid_cells"] = [_compact_cell(c) for c in grid.get("cells", [])]
    return _envelope(report, payload)
