"""Chronological evaluation of forced-outage risk on Elia ODS202.

Question: for a generating unit on day t, how well does information published
before t rank which units will start a forced-outage episode in (t, t + H]?

Protocol (declared before looking at results)
---------------------------------------------
PRIMARY comparison: mode 'strict', all units, H = 30 days, both test years.
Everything else (H = 7, gas-only, the paper-style mode) is DESCRIPTIVE; no
multiplicity correction is applied and none should be implied.

* Features: only message versions published strictly before t (see panel.py).
* Split: expanding training window, test = a later calendar period. Training
  rows must have their whole label window (t + H) end at least ``embargo``
  days before the test period starts (purge + embargo), so no training label
  overlaps the test period.
* Rows whose label window is not fully observed are dropped.
* Baselines: B0 global rate, B1 per-unit training rate, B2 recency-only
  logistic (log days since last forced outage). Models: M1 logistic
  regression on all features, M2 gradient boosting (fixed settings, no tuning).
* Uncertainty: 1,000-resample bootstrap over UNITS (rows of one unit are
  strongly dependent), percentile 95% intervals.
* Calibration: reliability bins, ECE, calibration slope/intercept.

Two modes
---------
strict      units enter on first sighting, 90-day burn-in, 2-day label buffer,
            purge + 7-day embargo, two test years.
paper_like  a re-creation of the project's earlier scratch experiment as
            described in docs/merge/merged-fact-sheet.md: all units at risk
            from 2024-01-01, no burn-in, no label buffer, train windows ending
            by 2025-12-31, test 2026. Included so the earlier headline can be
            compared with the stricter protocol on the same data.

Run from the repository root:
    python -m scripts.outage_risk.evaluate --ods202 PATH --ods039 PATH
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import sklearn
from scipy.stats import rankdata
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from scripts.outage_risk.elia_data import (
    PROJECT_ROOT,
    load_fuel_lookup,
    load_message_versions,
    load_snapshot_config,
    sha256_file,
)
from scripts.outage_risk.panel import (
    FEATURES,
    RECENCY_FEATURES,
    PanelConfig,
    build_panel,
    features_as_of,
)
from scripts.outage_risk.panel import snapshot_time as snapshot_time_ts

HORIZONS: Tuple[int, ...] = (7, 30)
PRIMARY = {"mode": "strict", "subset": "all", "horizon_days": 30}
N_BOOT_DEFAULT = 1000
SEED = 20261119

PAPER_REFERENCE = {
    "source": "docs/merge/merged-fact-sheet.md section 6.4 and the paper's Table V",
    "variant": "all 45 units, 30 days, episodes <= 24 h, test 2026",
    "B1_auc": 0.735,
    "B2_auc": 0.769,
    "M1_auc": 0.821,
    "M1_brier_skill_vs_B1": 0.125,
    "variant_7d": "all units, 7 days, episodes <= 24 h",
    "M1_auc_7d": 0.781,
    "gas_only_note": "the sheet reports M1 does not beat B1 on the 18 NG units",
}


@dataclass(frozen=True)
class FoldSpec:
    name: str
    test_start: str
    test_end: Optional[str]  # inclusive day; None = every row with a complete label


@dataclass(frozen=True)
class ModeSpec:
    name: str
    panel: dict
    embargo_days: int
    folds: Tuple[FoldSpec, ...]
    description: str


MODES: Dict[str, ModeSpec] = {
    "strict": ModeSpec(
        name="strict",
        panel=dict(
            entry_mode="first_seen",
            burn_in_days=90,
            label_buffer_days=2.0,
            forced_must_have_begun=True,
        ),
        embargo_days=7,
        folds=(
            FoldSpec("test_2025", "2025-01-01", "2025-12-31"),
            FoldSpec("test_2026", "2026-01-01", None),
        ),
        description=(
            "Units enter on first sighting; 90-day burn-in; 2-day label buffer; "
            "purge of H days plus 7-day embargo; two chronological test years."
        ),
    ),
    "paper_like": ModeSpec(
        name="paper_like",
        panel=dict(
            entry_mode="global",
            burn_in_days=0,
            label_buffer_days=0.0,
            forced_must_have_begun=False,
        ),
        embargo_days=0,
        folds=(FoldSpec("test_2026", "2026-01-01", None),),
        description=(
            "Re-creation of the earlier scratch experiment: all units at risk "
            "from 2024-01-01, no burn-in, no label buffer, training windows end "
            "before 2026, test 2026."
        ),
    ),
}


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------

def auc_rank(y: np.ndarray, score: np.ndarray) -> float:
    """ROC-AUC by the rank (Mann-Whitney) formula; ties get average ranks."""
    n_pos = int(y.sum())
    n_neg = int(len(y) - n_pos)
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = rankdata(score)
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def calibration_summary(y: np.ndarray, p: np.ndarray, bins: int = 10) -> dict:
    """Reliability table (quantile bins), ECE, calibration slope/intercept."""
    out: dict = {"bins": [], "ece": float("nan"),
                 "slope": float("nan"), "intercept": float("nan")}
    if len(y) == 0:
        return out
    edges = np.unique(np.quantile(p, np.linspace(0.0, 1.0, bins + 1)))
    if len(edges) < 2:
        edges = np.array([p.min(), p.max() + 1e-12])
    which = np.clip(np.searchsorted(edges[1:-1], p, side="right"), 0, len(edges) - 2)
    ece = 0.0
    for b in range(len(edges) - 1):
        mask = which == b
        n = int(mask.sum())
        if n == 0:
            continue
        mean_p = float(p[mask].mean())
        observed = float(y[mask].mean())
        ece += n / len(y) * abs(mean_p - observed)
        out["bins"].append({"n": n, "mean_pred": mean_p, "observed": observed})
    out["ece"] = float(ece)
    if 0 < y.sum() < len(y):
        clipped = np.clip(p, 1e-6, 1 - 1e-6)
        logit = np.log(clipped / (1 - clipped)).reshape(-1, 1)
        try:
            fit = LogisticRegression(C=1e6, max_iter=2000).fit(logit, y)
            out["slope"] = float(fit.coef_[0, 0])
            out["intercept"] = float(fit.intercept_[0])
        except Exception:  # pragma: no cover - degenerate fits
            pass
    return out


def model_metrics(y: np.ndarray, p: np.ndarray) -> dict:
    return {
        "auc": auc_rank(y, p),
        "average_precision": (
            float(average_precision_score(y, p)) if 0 < y.sum() < len(y) else float("nan")
        ),
        "brier": brier(y, p),
    }


def clustered_bootstrap(
    y: np.ndarray,
    scores: Dict[str, np.ndarray],
    units: np.ndarray,
    n_boot: int,
    seed: int = SEED,
) -> dict:
    """Bootstrap over units for AUCs, AUC differences and Brier skill of M1 vs B1."""
    _, inverse = np.unique(units, return_inverse=True)
    n_units = int(inverse.max()) + 1 if len(inverse) else 0
    by_unit = [np.flatnonzero(inverse == k) for k in range(n_units)]
    rng = np.random.default_rng(seed)

    keys = ["auc_B1", "auc_B2", "auc_M1", "d_auc_M1_B1", "d_auc_M1_B2", "bss_M1_vs_B1"]
    draws: Dict[str, List[float]] = {k: [] for k in keys}
    for _ in range(n_boot):
        pick = rng.integers(0, n_units, n_units)
        idx = np.concatenate([by_unit[k] for k in pick])
        yy = y[idx]
        positives = int(yy.sum())
        if positives == 0 or positives == len(yy):
            continue
        a = {n: auc_rank(yy, scores[n][idx]) for n in ("B1", "B2", "M1")}
        b1 = brier(yy, scores["B1"][idx])
        bm = brier(yy, scores["M1"][idx])
        draws["auc_B1"].append(a["B1"])
        draws["auc_B2"].append(a["B2"])
        draws["auc_M1"].append(a["M1"])
        draws["d_auc_M1_B1"].append(a["M1"] - a["B1"])
        draws["d_auc_M1_B2"].append(a["M1"] - a["B2"])
        draws["bss_M1_vs_B1"].append(1.0 - bm / b1 if b1 > 0 else float("nan"))

    result = {"n_boot_requested": n_boot,
              "n_boot_valid": len(draws["auc_M1"]), "ci95": {}}
    for k, values in draws.items():
        arr = np.asarray(values, dtype=float)
        arr = arr[~np.isnan(arr)]
        result["ci95"][k] = (
            [float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))]
            if arr.size >= 20 else [None, None]
        )
    return result


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------

def fit_predict(train: pd.DataFrame, test: pd.DataFrame) -> Dict[str, np.ndarray]:
    """Fit baselines and models on ``train`` and score ``test``."""
    y = train["y"].to_numpy()
    rate = float(y.mean())

    per_unit = train.groupby("unit_id")["y"].mean()
    scores: Dict[str, np.ndarray] = {
        "B0": np.full(len(test), rate),
        "B1": test["unit_id"].map(per_unit).fillna(rate).to_numpy(dtype=float),
    }

    b2 = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
    b2.fit(train[RECENCY_FEATURES], y)
    scores["B2"] = b2.predict_proba(test[RECENCY_FEATURES])[:, 1]

    m1 = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
    m1.fit(train[FEATURES], y)
    scores["M1"] = m1.predict_proba(test[FEATURES])[:, 1]

    m2 = HistGradientBoostingClassifier(
        max_depth=3, learning_rate=0.05, max_iter=150, l2_regularization=1.0,
        early_stopping=False, random_state=0,
    )
    m2.fit(train[FEATURES], y)
    scores["M2"] = m2.predict_proba(test[FEATURES])[:, 1]
    return scores


# --------------------------------------------------------------------------
# splits
# --------------------------------------------------------------------------

def make_split(
    panel: pd.DataFrame, fold: FoldSpec, horizon: int, embargo_days: int
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Purged, embargoed chronological split.

    Training rows need t + horizon + embargo <= test_start, so their label
    windows (and the embargo) finish before the test period begins.
    """
    complete = panel[panel["label_complete"]]
    test_start = pd.Timestamp(fold.test_start, tz="UTC")
    train_cut = test_start - pd.Timedelta(days=horizon + embargo_days)
    train = complete[complete["t"] <= train_cut]
    test = complete[complete["t"] >= test_start]
    if fold.test_end is not None:
        test = test[test["t"] <= pd.Timestamp(fold.test_end, tz="UTC")]
    return train, test


def subset_masks(
    train: pd.DataFrame, test: pd.DataFrame
) -> Dict[str, Tuple[pd.DataFrame, pd.DataFrame]]:
    """'all'; gas units scored by the all-unit fit; gas units refit on gas only."""
    is_ng_train = train["fuel"] == "NG"
    is_ng_test = test["fuel"] == "NG"
    return {
        "all": (train, test),
        "NG_scored_by_all_fit": (train, test[is_ng_test]),
        "NG_refit": (train[is_ng_train], test[is_ng_test]),
        "non_NG_scored_by_all_fit": (train, test[~is_ng_test]),
    }


def evaluate_one(
    train: pd.DataFrame, test: pd.DataFrame, n_boot: int
) -> Optional[dict]:
    """Metrics for one (train, test) pair; None when it cannot be evaluated."""
    if len(test) == 0 or test["y"].sum() == 0 or train["y"].sum() == 0:
        return None
    y_test = test["y"].to_numpy()
    scores = fit_predict(train, test)
    result = {
        "n_train": int(len(train)),
        "n_train_positive": int(train["y"].sum()),
        "n_test": int(len(test)),
        "n_test_positive": int(y_test.sum()),
        "test_positive_rate": float(y_test.mean()),
        "n_test_units": int(test["unit_id"].nunique()),
        "n_test_units_with_positive": int(test.loc[test["y"] == 1, "unit_id"].nunique()),
        "models": {name: model_metrics(y_test, p) for name, p in scores.items()},
    }
    b1 = result["models"]["B1"]["brier"]
    b0 = result["models"]["B0"]["brier"]
    for name in ("B2", "M1", "M2"):
        bs = result["models"][name]["brier"]
        result["models"][name]["brier_skill_vs_B1"] = 1.0 - bs / b1 if b1 > 0 else None
        result["models"][name]["brier_skill_vs_B0"] = 1.0 - bs / b0 if b0 > 0 else None
    result["calibration_M1"] = calibration_summary(y_test, scores["M1"])
    if n_boot > 0:
        result["bootstrap"] = clustered_bootstrap(
            y_test, scores, test["unit_id"].to_numpy(), n_boot
        )
    return result


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------

def run_mode(
    mode: ModeSpec,
    versions: pd.DataFrame,
    fuel: Dict[str, str],
    n_boot: int,
    log=print,
) -> dict:
    out = {"description": mode.description,
           "embargo_days": mode.embargo_days, "panel_meta": {}, "results": []}
    for horizon in HORIZONS:
        cfg = PanelConfig(horizon_days=horizon, **mode.panel)
        t0 = time.time()
        panel, meta = build_panel(versions, cfg, fuel)
        out["panel_meta"][str(horizon)] = meta
        log(f"[{mode.name}] H={horizon}: panel {len(panel):,} rows, "
            f"{panel['unit_id'].nunique()} units ({time.time() - t0:.1f}s)")
        for fold in mode.folds:
            train, test = make_split(panel, fold, horizon, mode.embargo_days)
            for subset, (tr, te) in subset_masks(train, test).items():
                t1 = time.time()
                res = evaluate_one(tr, te, n_boot)
                entry = {"mode": mode.name, "fold": fold.name,
                         "horizon_days": horizon, "subset": subset}
                if res is None:
                    entry["status"] = "not_evaluable"
                    entry["reason"] = "no positives in train or test, or empty test"
                else:
                    entry["status"] = "ok"
                    entry.update(res)
                    m1 = res["models"]["M1"]["auc"]
                    log(f"  {fold.name} {subset:<26} n={res['n_test']:>6} "
                        f"pos={res['n_test_positive']:>5} "
                        f"AUC B1={res['models']['B1']['auc']:.3f} "
                        f"B2={res['models']['B2']['auc']:.3f} M1={m1:.3f} "
                        f"({time.time() - t1:.0f}s)")
                out["results"].append(entry)
    return out


def latest_scores(versions: pd.DataFrame, fuel: Dict[str, str]) -> pd.DataFrame:
    """Per-unit M1 risk as of the end of the snapshot day (strict config).

    M1 is trained on every row whose label window is fully observed, then
    applied to features at the next midnight after the snapshot. This is a
    historical snapshot, not a live prediction.
    """
    snapshot = snapshot_time_ts(versions)
    as_of = snapshot.floor("D") + pd.Timedelta(days=1)
    frames = []
    for horizon in HORIZONS:
        cfg = PanelConfig(horizon_days=horizon, **MODES["strict"].panel)
        panel, _ = build_panel(versions, cfg, fuel)
        train = panel[panel["label_complete"]]
        feats = features_as_of(versions, cfg, as_of, fuel)
        model = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))
        model.fit(train[FEATURES], train["y"])
        feats[f"p_{horizon}d"] = model.predict_proba(feats[FEATURES])[:, 1]
        frames.append(feats.set_index("unit_id")[[f"p_{horizon}d"]])
    base = features_as_of(versions, PanelConfig(horizon_days=30, **MODES["strict"].panel),
                          as_of, fuel).set_index("unit_id")
    table = base[["unit_name", "fuel", "in_forced_now", "n_forced_30d", "n_forced_90d"]]
    for frame in frames:
        table = table.join(frame)
    table = table.reset_index().sort_values("p_30d", ascending=False)
    table["rank_30d"] = np.arange(1, len(table) + 1)
    table.insert(0, "as_of_utc", as_of.isoformat())
    return table


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------

def _clean(obj):
    """Make nested results JSON-safe (NaN -> None, numpy -> python)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return None if (np.isnan(obj) or np.isinf(obj)) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def _code_fingerprint() -> str:
    digest = hashlib.sha256()
    paths = sorted((PROJECT_ROOT / "scripts" / "outage_risk").glob("*.py"))
    paths.append(PROJECT_ROOT / "config" / "elia_snapshot.json")
    for path in paths:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _git(*args: str) -> Optional[str]:
    try:
        done = subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True,
                              text=True, timeout=20)
        return done.stdout.strip() if done.returncode == 0 else None
    except Exception:  # pragma: no cover
        return None


def _fmt(x, digits: int = 3) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def _ci(ci) -> str:
    if not ci or ci[0] is None:
        return "n/a"
    return f"[{ci[0]:+.3f}, {ci[1]:+.3f}]"


def render_markdown(report: dict) -> str:
    lines = [
        "# Elia forced-outage risk: chronological evaluation",
        "",
        f"Run `{report['run_id']}` on {report['created_utc'][:19]}Z. Snapshot "
        f"{report['snapshot']['snapshot_ts'][:19]}Z. Code `{report['code']['git_head'] or 'unknown'}`"
        f" (module hash `{report['code']['module_sha256'][:12]}`).",
        "",
        "Fleet-level research on Belgian generating units from a historical "
        "snapshot. It says nothing about the 600 MW unit and is not live. Scores "
        "rank units by risk of starting a forced-outage episode within H days.",
        "",
        "**Primary comparison (declared before running):** mode `strict`, all units, "
        "30 days, both test years. Everything else is descriptive; no multiplicity "
        "correction.",
        "",
    ]
    for mode_name, block in report["modes"].items():
        lines += [f"## Mode `{mode_name}`", "", block["description"], "",
                  "| fold | H | subset | test rows | positives | units (with event) | "
                  "AUC B1 | AUC B2 | AUC M1 | AUC M2 | ΔAUC M1-B1 (95% CI) | "
                  "ΔAUC M1-B2 (95% CI) | Brier skill M1 vs B1 (95% CI) | "
                  "cal. slope M1 | ECE M1 |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in block["results"]:
            if r["status"] != "ok":
                lines.append(f"| {r['fold']} | {r['horizon_days']} | {r['subset']} | "
                             f"not evaluable ({r['reason']}) |" + " |" * 11)
                continue
            m = r["models"]
            ci = r.get("bootstrap", {}).get("ci95", {})
            cal = r["calibration_M1"]
            lines.append(
                f"| {r['fold']} | {r['horizon_days']} | {r['subset']} | {r['n_test']:,} | "
                f"{r['n_test_positive']:,} | {r['n_test_units']} "
                f"({r['n_test_units_with_positive']}) | {_fmt(m['B1']['auc'])} | "
                f"{_fmt(m['B2']['auc'])} | {_fmt(m['M1']['auc'])} | {_fmt(m['M2']['auc'])} | "
                f"{_ci(ci.get('d_auc_M1_B1'))} | {_ci(ci.get('d_auc_M1_B2'))} | "
                f"{_fmt(m['M1']['brier_skill_vs_B1'])} {_ci(ci.get('bss_M1_vs_B1'))} | "
                f"{_fmt(cal['slope'], 2)} | {_fmt(cal['ece'])} |"
            )
        lines.append("")
    ref = report["paper_reference"]
    lines += [
        "## Comparison with the earlier headline", "",
        f"Earlier scratch result ({ref['variant']}): B1 {ref['B1_auc']}, B2 "
        f"{ref['B2_auc']}, M1 {ref['M1_auc']}, Brier skill {ref['M1_brier_skill_vs_B1']}. "
        "Compare it with the `paper_like` rows (same design, rebuilt from the "
        "description) and then with the `strict` rows. A drop from `paper_like` to "
        "`strict` is the cost of the stricter protocol, not noise.", "",
        "## How to read this", "",
    ]
    lines += [f"- {n}" for n in report["notes"]]
    lines.append("")
    return "\n".join(lines)


NOTES = [
    "AUC pools unit-days, so it mixes between-unit ranking (which B1 already "
    "captures) with within-unit timing. Beating B1 means timing information helps "
    "beyond a unit's own average rate.",
    "A unit-clustered bootstrap treats units as the sampling unit; with ~40 units "
    "intervals are wide and a single high-event unit can move results.",
    "Positive labels are forced-outage EPISODES (messages merged when <= 24 h apart); "
    "reasons are mostly 'Awaiting information' and 100 forced messages are tests, "
    "so the label is an operator-reported unavailability, not a confirmed equipment fault.",
    "Units come from the snapshot itself; units with no message at all cannot appear. "
    "There is no independent roster of units at risk.",
    "Gas-only subsets: 'NG_scored_by_all_fit' scores gas units with the all-unit "
    "model; 'NG_refit' retrains on gas units only. Fuel comes from an exact name "
    "match against ODS039, which leaves some units unmapped.",
    "Each test year is one period; two folds are not a distribution of future "
    "performance. Calibration is reported but the model is not recalibrated.",
]


def build_report(
    ods202: Path,
    ods039: Optional[Path],
    modes: List[str],
    n_boot: int,
    verify: bool,
    log=print,
) -> Tuple[dict, pd.DataFrame]:
    config = load_snapshot_config()
    versions = load_message_versions(ods202, verify=verify)
    fuel = load_fuel_lookup(ods039, verify=verify) if ods039 else {}
    snapshot = snapshot_time_ts(versions)

    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    run_id = created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8]

    report = {
        "run_id": run_id,
        "created_utc": created.isoformat(),
        "scope": ("Fleet-level forced-outage risk for Elia (Belgium) generating "
                  "units. Historical snapshot, research only. Not a property of "
                  "the 600 MW unit and not a live prediction."),
        "origin": "DERIVED",
        "environment": {"python": platform.python_version(),
                        "pandas": pd.__version__, "numpy": np.__version__,
                        "scikit_learn": sklearn.__version__},
        "code": {"git_head": _git("rev-parse", "HEAD"),
                 "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "data": {
            "ods202": {"file": Path(ods202).name, "sha256": sha256_file(Path(ods202)),
                       "expected_sha256": config["files"]["ods202"]["sha256"],
                       "snapshot": config["snapshot"]},
            "ods039": ({"file": Path(ods039).name, "sha256": sha256_file(Path(ods039)),
                        "expected_sha256": config["files"]["ods039"]["sha256"]}
                       if ods039 else None),
            "licence": config["licence"],
            "attribution": config["attribution"],
        },
        "snapshot": {"snapshot_ts": snapshot.isoformat(),
                     "n_message_versions": int(len(versions)),
                     "n_messages": int(versions["mrid"].nunique()),
                     "n_units": int(versions["unit_id"].nunique()),
                     "n_units_fuel_mapped": int(
                         versions.loc[versions["unit_name"].isin(fuel), "unit_id"].nunique())},
        "protocol": {"primary": PRIMARY, "horizons_days": list(HORIZONS),
                     "n_bootstrap": n_boot, "bootstrap_seed": SEED,
                     "models": {"B0": "global training rate",
                                "B1": "per-unit training rate",
                                "B2": "logistic on log days since last forced outage",
                                "M1": "logistic regression, standardised features",
                                "M2": "HistGradientBoosting, fixed settings"},
                     "features": FEATURES},
        "paper_reference": PAPER_REFERENCE,
        "modes": {},
        "notes": NOTES,
    }
    for name in modes:
        report["modes"][name] = run_mode(MODES[name], versions, fuel, n_boot, log=log)
    scores = latest_scores(versions, fuel)
    report["latest_scores"] = {
        "as_of_utc": scores["as_of_utc"].iloc[0],
        "origin": "DERIVED",
        "model": "M1 logistic regression, strict configuration, trained on all "
                 "fully observed rows",
        "note": "Historical snapshot ranking of Belgian units; not live and not "
                "a statement about any other plant.",
        "units": scores.drop(columns=["as_of_utc"]).to_dict(orient="records"),
    }
    return _clean(report), scores


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ods202", required=True, type=Path)
    parser.add_argument("--ods039", type=Path, default=None)
    parser.add_argument("--mode", choices=["strict", "paper_like", "both"], default="both")
    parser.add_argument("--n-boot", type=int, default=N_BOOT_DEFAULT)
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "reports" / "outage_risk")
    parser.add_argument("--allow-hash-mismatch", action="store_true")
    args = parser.parse_args(argv)

    modes = ["strict", "paper_like"] if args.mode == "both" else [args.mode]
    report, scores = build_report(args.ods202, args.ods039, modes, args.n_boot,
                                  verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "elia_risk_evaluation.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "elia_risk_evaluation.md").write_text(
        render_markdown(report), encoding="utf-8")
    scores.to_csv(args.out / "latest_unit_scores.csv", index=False)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
