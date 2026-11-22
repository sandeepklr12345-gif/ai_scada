"""Read-only lineage endpoints: which run produced a number, with which code, settings and data.

Nothing here computes a model or writes a file. It reads the JSON reports under ``reports/`` (each carries
``run_id``, ``created_utc`` and, where it applies, the code commit, the settings hash and the data hashes) and
``docs/claims_register.csv``, and returns them with the standard ``contract`` block.

* ``GET /lineage/runs``                     catalogue of recorded runs
* ``GET /lineage/runs/{run_id}``            one run and the register claims that cite it
* ``GET /lineage/claims``                   the claims register (filter by status)
* ``GET /virtual-sensors/unit2-tey``        result of the Unit 2 turbine-energy-yield estimate card

The reports directory defaults to ``reports`` and the register to ``docs/claims_register.csv``; override with
``AI_SCADA_REPORTS_DIR`` and ``AI_SCADA_CLAIMS_REGISTER`` (used by the tests).
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from fastapi import APIRouter, HTTPException, Path as PathParam, Query

from scripts.api.contract import Lane, Origin, stamp

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPORTS_ENV = "AI_SCADA_REPORTS_DIR"
REGISTER_ENV = "AI_SCADA_CLAIMS_REGISTER"
MAX_REPORT_BYTES = 64 * 1024 * 1024
RUN_ID_PATTERN = r"^\d{8}T\d{6}Z-[0-9a-f]{8}$"
_SPLIT = re.compile(r"[;,\s]+")

router = APIRouter(prefix="/lineage", tags=["lineage (read-only)"])
sensor_router = APIRouter(prefix="/virtual-sensors", tags=["virtual sensors (read-only, research)"])


# --------------------------------------------------------------------------
# cached readers (keyed by file identity, so an edited file is re-read)
# --------------------------------------------------------------------------

def reports_dir() -> Path:
    base = os.environ.get(REPORTS_ENV)
    return Path(base) if base else PROJECT_ROOT / "reports"


def register_path() -> Path:
    base = os.environ.get(REGISTER_ENV)
    return Path(base) if base else PROJECT_ROOT / "docs" / "claims_register.csv"


@lru_cache(maxsize=16)
def _parse_json(path: str, mtime_ns: int, size: int) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def read_json(path: Path) -> Any:
    st = path.stat()
    return _parse_json(str(path), st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=4)
def _parse_register(path: str, mtime_ns: int, size: int) -> Tuple[Dict[str, str], ...]:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        return tuple(csv.DictReader(handle))


def read_register() -> Optional[Tuple[Dict[str, str], ...]]:
    """The register rows, or None when the file does not exist."""
    path = register_path()
    if not path.is_file():
        return None
    st = path.stat()
    return _parse_register(str(path), st.st_mtime_ns, st.st_size)


def _report_files(root: Path) -> Iterator[Tuple[Path, int, int]]:
    if not root.is_dir():
        return
    for path in sorted(root.rglob("*.json")):
        st = path.stat()
        if st.st_size <= MAX_REPORT_BYTES:
            yield path, st.st_mtime_ns, st.st_size


def _run_tokens(cell: str) -> List[str]:
    return [t for t in _SPLIT.split(cell or "") if t]


def _data_hash(report: Dict[str, Any]) -> Any:
    if report.get("data_sha256"):
        return report["data_sha256"]
    data = report.get("data")
    if not isinstance(data, dict):
        return None
    ods = data.get("ods202")
    return data.get("sha256") or data.get("ods202_sha256") or (ods.get("sha256") if isinstance(ods, dict) else None)


def _entry(path: Path, root: Path, report: Dict[str, Any]) -> Dict[str, Any]:
    code = report.get("code") if isinstance(report.get("code"), dict) else {}
    protocol = report.get("protocol") if isinstance(report.get("protocol"), dict) else {}
    return {
        "run_id": report["run_id"],
        "report_file": path.relative_to(root).as_posix(),
        "area": path.parent.name,
        "created_utc": report.get("created_utc"),
        "origin": report.get("origin"),
        "scope": report.get("scope"),
        "code_git_head": code.get("git_head"),
        "code_git_branch": code.get("git_branch"),
        "code_module_sha256": code.get("module_sha256"),
        "protocol_file": protocol.get("file"),
        "protocol_sha256": protocol.get("sha256"),
        "data_sha256": _data_hash(report),
    }


@lru_cache(maxsize=4)
def _build_catalogue(signature: Tuple[Tuple[str, int, int], ...], root: str) -> Tuple[Dict[str, Any], ...]:
    base = Path(root)
    runs: Dict[str, Dict[str, Any]] = {}
    for file, mtime_ns, size in signature:
        path = Path(file)
        try:
            report = _parse_json(file, mtime_ns, size)
        except (OSError, ValueError):
            continue
        if isinstance(report, dict) and isinstance(report.get("run_id"), str):
            runs.setdefault(report["run_id"], _entry(path, base, report))
    return tuple(sorted(runs.values(), key=lambda r: r.get("created_utc") or "", reverse=True))


def catalogue() -> Tuple[Dict[str, Any], ...]:
    root = reports_dir()
    signature = tuple((str(p), m, s) for p, m, s in _report_files(root))
    return _build_catalogue(signature, str(root))


def _claim_counts(rows: Optional[Tuple[Dict[str, str], ...]]) -> Counter:
    counts: Counter = Counter()
    for row in rows or ():
        counts.update(set(_run_tokens(row.get("run_id", ""))))
    return counts


def _system_stamp() -> Dict[str, Any]:
    return stamp(Origin.CONTEXT, Lane.SYSTEM)


# --------------------------------------------------------------------------
# lineage endpoints
# --------------------------------------------------------------------------

@router.get("/runs")
def lineage_runs(limit: int = Query(100, ge=1, le=500), area: Optional[str] = Query(None, max_length=64)) -> Dict[str, Any]:
    """Every recorded run, newest first, with the code commit, settings hash and data hash it used."""
    runs = catalogue()
    if area is not None:
        runs = tuple(r for r in runs if r["area"] == area)
    counts = _claim_counts(read_register())
    shown = [{**r, "n_claims": counts.get(r["run_id"], 0)} for r in runs[:limit]]
    return {"status": "success", "contract": _system_stamp(), "n_runs": len(runs), "runs": shown}


@router.get("/runs/{run_id}")
def lineage_run(run_id: str = PathParam(..., pattern=RUN_ID_PATTERN)) -> Dict[str, Any]:
    """One run and the claims in the register that cite it."""
    run = next((r for r in catalogue() if r["run_id"] == run_id), None)
    if run is None:
        raise HTTPException(status_code=404, detail="No report records this run id.")
    rows = read_register()
    claims = [dict(r) for r in rows or () if run_id in _run_tokens(r.get("run_id", ""))]
    return {"status": "success", "contract": _system_stamp(), "run": run,
            "claims_register_available": rows is not None, "claims": claims,
            "claims_by_status": dict(Counter(c["status"] for c in claims))}


@router.get("/claims")
def lineage_claims(status: Optional[str] = Query(None, max_length=32),
                   limit: int = Query(100, ge=1, le=500)) -> Dict[str, Any]:
    """The claims register, read only. Each row says which script, data and run backs a number."""
    rows = read_register()
    if rows is None:
        raise HTTPException(status_code=404, detail="The claims register file is not present.")
    chosen = [dict(r) for r in rows if status is None or r.get("status") == status]
    return {"status": "success", "contract": _system_stamp(), "n_claims": len(rows), "n_returned": min(len(chosen), limit),
            "by_status": dict(Counter(r["status"] for r in rows)), "claims": chosen[:limit]}


# --------------------------------------------------------------------------
# Unit 2 turbine-energy-yield estimate card
# --------------------------------------------------------------------------

TEY_REPORT = ("virtual_sensors", "unit2_tey_card.json")
TEY_LIMITS = (
    "Rows carry no clock: they are in file order, and blocks of 168 rows are not weeks.",
    "One turbine, one site, five years; nothing here concerns the 600 MW unit or an outage.",
    "The conformal interval assumes the calibration year resembles the test years, which is what failed.",
    "An estimate from other tags on the same turbine is a consistency check, not an independent measurement.",
)


def _candidates(design: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for tier, block in design["tiers"].items():
        not_ready = block["envelope"]["not_ready_share"]["2014-15"]
        for model in ("ridge", "hgb"):
            series = block["series"].get(model)
            if series is None:
                continue
            metrics = series["metrics"]["2014-15"]
            rows.append({
                "tier": tier, "model": model, "inputs": block["inputs"],
                "rmse_mwh": metrics["rmse"], "r2": metrics["r2"], "bias_mwh": metrics["bias"],
                "ratio_vs_b1": {y: series["ratio_vs_B1"][y] for y in ("2014", "2015")},
                "interval_nominal": series["interval"]["nominal"],
                "interval_coverage": series["interval"]["coverage"]["2014-15"],
                "not_ready_share": not_ready,
                "rmse_inside_envelope_mwh": series["rmse_inside_envelope"]["rmse"],
                "rmse_outside_envelope_mwh": series["rmse_outside_envelope"]["rmse"],
                "mean_residual_by_period_mwh": {k: v["mean_residual"] for k, v in series["drift"]["periods"].items()},
                "S1_accuracy": series["criteria"]["S1_accuracy"],
                "S2_interval": series["criteria"]["S2_interval"],
                "passes": series["criteria"]["passes"],
            })
    return rows


def _baselines(design: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for tier, block in design["tiers"].items():
        for name in ("B0", "B1"):
            m = block["series"][name]["metrics"]["2014-15"]
            rows.append({"tier": tier, "baseline": name,
                         "input": block["b1"]["input"] if name == "B1" else None,
                         "rmse_mwh": m["rmse"], "r2": m["r2"]})
    return rows


def _paper_style(design: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"tier": tier, "model": model, "rmse_mwh": s["metrics"]["2014-15"]["rmse"], "r2": s["metrics"]["2014-15"]["r2"]}
            for tier, block in design["tiers"].items() for model in ("ridge", "hgb")
            for s in [block["series"].get(model)] if s is not None]


@sensor_router.get("/unit2-tey")
def unit2_tey_card() -> Dict[str, Any]:
    """Result of the declared test of the turbine-energy-yield estimate (Unit 2, UCI gas-turbine data).

    ``readiness`` is READY only if some candidate passed both declared criteria; otherwise NOT_READY. No live
    estimate is served: the endpoint reports the card, it does not compute an estimate.
    """
    path = reports_dir().joinpath(*TEY_REPORT)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=(
            "The TEY card has not been generated. Run 'python -X utf8 -m scripts.virtual_sensors.tey_eval "
            "--merged-repo <path to the merged repository>'."))
    try:
        report = read_json(path)
        primary, paper = report["results"]["primary"], report["results"]["paper_style"]
        candidates = _candidates(primary)
        protocol = report.get("protocol") or {}
        code, data = report.get("code") or {}, report.get("data") or {}
        envelope = {t: {"not_ready_share": b["envelope"]["not_ready_share"],
                        "share_flagged_by_range": b["envelope"].get("share_flagged_by_range"),
                        "share_flagged_by_joint_distance_only": b["envelope"].get("share_flagged_by_joint_distance_only")}
                    for t, b in primary["tiers"].items()}
        body = {
            "protocol": {"file": protocol.get("file"), "sha256": protocol.get("sha256"), "declared_utc": protocol.get("declared_utc"),
                         "note": "Settings were written before the run and first committed to git afterwards (docs/BASELINE.md), so this is a declared protocol, not a registered pre-registration."},
            "design": {"years": primary["years"], "n_fit": primary["n_fit"], "n_calibration": primary["n_calibration"],
                       "n_test": primary["n_test"], "test_label": primary["test_label"]},
            "candidates": candidates,
            "baselines": _baselines(primary),
            "paper_style_comparison": {"design": {"years": paper["years"], "n_fit": paper["n_fit"], "n_test": paper["n_test"]},
                                       "series": _paper_style(paper), "paper_reference": report.get("paper_reference")},
            "envelope": envelope,
            "limits": list(TEY_LIMITS),
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise HTTPException(status_code=500, detail="The TEY card report could not be read.") from error

    passed = any(c["passes"] for c in candidates)
    quality = ["NO_CLOCK_IN_SOURCE_FILES"]
    if not any(c["S2_interval"] for c in candidates):
        quality.append("INTERVAL_NOT_CALIBRATED")
    if not passed:
        quality.append("NO_CANDIDATE_PASSES")
    readiness = "READY" if passed else "NOT_READY"
    contract = stamp(
        Origin.DERIVED, Lane.PLANT, run_id=report.get("run_id"), source_id="UCI gas-turbine CO and NOx emission data",
        unit_id="Unit 2 gas turbine", time_basis="file order, no clock (2011 to 2015)", quality=quality, readiness=readiness,
        lineage={"report": "/".join(TEY_REPORT), "created_utc": report.get("created_utc"),
                 "protocol_file": protocol.get("file"), "protocol_sha256": protocol.get("sha256"),
                 "code_git_head": code.get("git_head"), "code_module_sha256": code.get("module_sha256"),
                 "data_sha256": data.get("sha256"), "data_licence": data.get("licence"), "data_doi": data.get("doi")})
    return {"status": "success", "contract": contract, "readiness": readiness, "estimate_available": False,
            "reason": ("Some candidate passed both declared criteria." if passed else
                       "No candidate passed both declared criteria (accuracy against the best single input, and 85 to 95% "
                       "coverage of the 90% interval), so no estimate or interval is offered."),
            **body}
