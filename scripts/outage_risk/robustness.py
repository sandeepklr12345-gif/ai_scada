"""Robustness checks for the Elia forced-outage risk result.

Every setting comes from ``config/elia_protocol.json``, which was written before
the first run; its SHA-256 is recorded in the report. The questions:

1. PRIMARY: does M1 beat the per-unit rate B1 over several rolling test windows
   (pooled delta-AUC with a unit-clustered interval, and in how many windows)?
2. Where does the gain sit: by unit type, within-unit versus between-unit
   ranking, and by feature group (refit without the group).
3. Does the answer survive reasonable changes to the setup (36 declared
   settings x 2 test years, all reported)?
4. A decision-style metric: of the unit-days that turn out positive, how many
   were in the top 10% of units by score that day?

Everything except item 1 is descriptive; no multiplicity correction is applied.

    python -m scripts.outage_risk.robustness --ods202 PATH --ods039 PATH
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from scripts.outage_risk.elia_data import (
    PROJECT_ROOT,
    load_fuel_lookup,
    load_message_versions,
    load_snapshot_config,
    sha256_file,
)
from scripts.outage_risk.evaluate import (
    MODES,
    FoldSpec,
    _ci,
    _clean,
    _code_fingerprint,
    _fmt,
    _git,
    auc_rank,
    calibration_summary,
    clustered_bootstrap,
    evaluate_one,
    fit_predict,
    make_split,
    model_metrics,
)
from scripts.outage_risk.panel import FEATURES, PanelConfig, build_panel, snapshot_time

PROTOCOL_PATH = PROJECT_ROOT / "config" / "elia_protocol.json"
SCORED_MODELS = ("B1", "B2", "M1", "M2")


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# version filters and grid
# --------------------------------------------------------------------------

def filter_versions(
    versions: pd.DataFrame, exclude_tests: bool, exclude_uninformative: bool, filters: dict
) -> pd.DataFrame:
    """Drop forced message VERSIONS by their own reason text.

    Judging each version on its own reason (not the message's final one) keeps
    the point-in-time rule intact: a message whose first version said "Awaiting
    information" only becomes known when a version with a stated reason appears.
    ``pub_next`` is left untouched, so a dropped version still ends the life of
    the version before it.
    """
    reason = versions["reason"].fillna("").astype(str).str.strip().str.lower()
    forced = versions["kind"].eq("forced")
    drop = np.zeros(len(versions), dtype=bool)
    if exclude_tests:
        drop |= (forced & reason.str.contains(filters["test_pattern"], regex=True)).to_numpy()
    if exclude_uninformative:
        drop |= (forced & reason.isin(filters["uninformative_reasons"])).to_numpy()
    return versions.loc[~drop].reset_index(drop=True)


@dataclass(frozen=True)
class CellSpec:
    horizon_days: int
    merge_gap_hours: float
    exclude_tests: bool
    exclude_uninformative: bool

    def key(self) -> str:
        return (f"H{self.horizon_days}_gap{int(self.merge_gap_hours)}h_"
                f"{'no-tests' if self.exclude_tests else 'with-tests'}_"
                f"{'stated-reason' if self.exclude_uninformative else 'all-reasons'}")


def grid_specs(protocol: dict) -> List[CellSpec]:
    g = protocol["grid"]
    return [CellSpec(h, float(gap), bool(t), bool(u)) for h, gap, t, u in product(
        g["horizon_days"], g["merge_gap_hours"],
        g["exclude_test_messages"], g["exclude_uninformative_reasons"])]


# --------------------------------------------------------------------------
# windows, capture metric, unit tables
# --------------------------------------------------------------------------

def rolling_folds(first_test_start: str, last_t: pd.Timestamp, min_days: int) -> List[FoldSpec]:
    """Calendar-quarter test windows from ``first_test_start`` to the last complete label day."""
    starts = pd.date_range(pd.Timestamp(first_test_start, tz="UTC"), last_t, freq="QS")
    folds: List[FoldSpec] = []
    for i, start in enumerate(starts):
        last = i + 1 == len(starts)
        end = last_t if last else starts[i + 1] - pd.Timedelta(days=1)
        if (end - start).days + 1 < min_days:
            continue
        folds.append(FoldSpec(f"{start.year}Q{(start.month - 1) // 3 + 1}",
                              start.strftime("%Y-%m-%d"),
                              None if last else end.strftime("%Y-%m-%d")))
    return folds


def capture_at_top(t: np.ndarray, y: np.ndarray, score: np.ndarray, fraction: float) -> dict:
    """Unit-days flagged = the top ``fraction`` of units by score on each day (ties by row order)."""
    day = pd.DataFrame({"t": t, "s": score})
    rank = day.groupby("t")["s"].rank(method="first", ascending=False).to_numpy()
    n_day = day.groupby("t")["s"].transform("size").to_numpy()
    flag = rank <= np.ceil(fraction * n_day)
    positives, flagged = float(y.sum()), int(flag.sum())
    hits = float(y[flag].sum())
    base = float(y.mean()) if len(y) else float("nan")
    precision = hits / flagged if flagged else float("nan")
    return {
        "flagged_unit_days": flagged,
        "recall": hits / positives if positives else float("nan"),
        "precision": precision,
        "lift": precision / base if base and base > 0 else float("nan"),
    }


def unit_table(scored: pd.DataFrame) -> pd.DataFrame:
    """Per unit: rows, positives and the within-unit AUC of each score.

    Within one test period B1 is constant per unit, so its within-unit AUC is
    exactly 0.5 and anything above 0.5 for M1 or M2 is timing information. In a
    frame pooled over rolling windows B1 is refreshed each window, so it can
    move off 0.5 as a unit's rate drifts.
    """
    rows = []
    for (unit_id, name, fuel), g in scored.groupby(["unit_id", "unit_name", "fuel"], sort=True):
        y = g["y"].to_numpy()
        row = {"unit_id": unit_id, "unit_name": name, "fuel": fuel, "n_rows": int(len(g)),
               "n_positive": int(y.sum()), "positive_rate": float(y.mean())}
        for m in SCORED_MODELS:
            row[f"within_auc_{m}"] = auc_rank(y, g[m].to_numpy())
        rows.append(row)
    return pd.DataFrame(rows)


def fuel_breakdown(scored: pd.DataFrame, n_boot: int, min_units: int) -> List[dict]:
    rows = []
    for fuel, g in scored.groupby("fuel", sort=True):
        y = g["y"].to_numpy()
        units_with_event = int(g.loc[g["y"] == 1, "unit_id"].nunique())
        row: dict = {"fuel": fuel, "n_units": int(g["unit_id"].nunique()),
                     "n_units_with_event": units_with_event, "n_rows": int(len(g)),
                     "n_positive": int(y.sum())}
        if y.sum() == 0 or y.sum() == len(y):
            row["status"] = "one_class"
            rows.append(row)
            continue
        auc = {m: auc_rank(y, g[m].to_numpy()) for m in SCORED_MODELS}
        table = unit_table(g)
        within_m1, within_b1 = table["within_auc_M1"].dropna(), table["within_auc_B1"].dropna()
        row.update(status="ok", auc=auc, d_auc_M1_B1=auc["M1"] - auc["B1"], d_auc_M1_B1_ci=None,
                   within_unit_auc_M1_mean=float(within_m1.mean()) if len(within_m1) else None,
                   within_unit_auc_B1_mean=float(within_b1.mean()) if len(within_b1) else None,
                   n_units_within=int(len(within_m1)))
        if n_boot and units_with_event >= min_units:
            ci = clustered_bootstrap(y, {m: g[m].to_numpy() for m in ("B1", "B2", "M1")},
                                     g["unit_id"].to_numpy(), n_boot)["ci95"]
            row["d_auc_M1_B1_ci"] = ci["d_auc_M1_B1"]
        rows.append(row)
    return rows


def group_ablation(train: pd.DataFrame, test: pd.DataFrame, groups: Dict[str, List[str]]) -> dict:
    """AUC of M1 refit without each feature group, overall and for gas / non-gas test units."""
    def fit(features: List[str]):
        return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000)).fit(
            train[features], train["y"])

    full = fit(FEATURES)
    probs = {"full": full.predict_proba(test[FEATURES])[:, 1]}
    for name, dropped in groups.items():
        keep = [f for f in FEATURES if f not in dropped]
        probs[name] = fit(keep).predict_proba(test[keep])[:, 1]
    y = test["y"].to_numpy()
    is_ng = (test["fuel"] == "NG").to_numpy()
    masks = {"all": np.ones(len(test), dtype=bool), "NG": is_ng, "non_NG": ~is_ng}
    out: dict = {"coefficients_standardised": dict(zip(FEATURES, map(float, full[-1].coef_[0]))),
                 "subsets": {}}
    for subset, mask in masks.items():
        base = auc_rank(y[mask], probs["full"][mask])
        drops = {}
        for name in groups:
            auc = auc_rank(y[mask], probs[name][mask])
            drops[name] = {"auc_without": auc, "delta": base - auc}
        out["subsets"][subset] = {"n_test": int(mask.sum()), "n_positive": int(y[mask].sum()),
                                  "auc_full": base, "without_group": drops}
    return out


def _subset_check(train: pd.DataFrame, test: pd.DataFrame, n_boot: int) -> Optional[dict]:
    """AUCs, delta-AUC with interval and within-unit AUC for one (train, test) pair."""
    if len(test) == 0 or test["y"].sum() == 0 or train["y"].sum() == 0:
        return None
    scores = fit_predict(train, test)  # one fit serves the AUCs, the interval and the per-unit table
    y = test["y"].to_numpy()
    auc = {m: auc_rank(y, scores[m]) for m in SCORED_MODELS}
    ci = clustered_bootstrap(y, scores, test["unit_id"].to_numpy(), n_boot)["ci95"] if n_boot else {}
    table = unit_table(_scored_frame(test, scores))
    within_b1, within_m1 = table["within_auc_B1"].dropna(), table["within_auc_M1"].dropna()
    return {"n_test": int(len(test)), "n_test_positive": int(y.sum()), "auc": auc,
            "d_auc_M1_B1": auc["M1"] - auc["B1"], "d_auc_M1_B1_ci": ci.get("d_auc_M1_B1"),
            "within_unit_auc_B1_mean": float(within_b1.mean()) if len(within_b1) else None,
            "within_unit_auc_M1_mean": float(within_m1.mean()) if len(within_m1) else None,
            "n_units_within": int(len(within_m1))}


def post_hoc_checks(panel: pd.DataFrame, folds: List[FoldSpec], horizon: int, embargo: int,
                    n_boot: int) -> dict:
    """POST-HOC (not in the declared protocol): two explanations for the weak or inverted timing signal.

    * ``available_only``: a unit already in a forced outage cannot start a new episode (episodes
      are merged), so the label is mechanically 0 for it. Train and test on units that are not in
      a forced outage on day t.
    * ``seen_units_only``: B1 falls back to the global rate for a unit with no training rows, so
      units that enter late hand M1 an advantage. Test only on units present in training.
    """
    out: dict = {}
    for fold in folds:
        train, test = make_split(panel, fold, horizon, embargo)
        in_now = (test["in_forced_now"] == 1).to_numpy()
        seen = test["unit_id"].isin(set(train["unit_id"])).to_numpy()
        out[fold.name] = {
            "n_test": int(len(test)),
            "share_test_rows_in_forced_now": float(in_now.mean()),
            "positive_rate_in_forced_now": float(test.loc[in_now, "y"].mean()) if in_now.any() else None,
            "positive_rate_available": float(test.loc[~in_now, "y"].mean()) if (~in_now).any() else None,
            "share_test_rows_unit_unseen_in_training": float((~seen).mean()),
            "available_only": _subset_check(train[train["in_forced_now"] == 0], test.loc[~in_now], n_boot),
            "seen_units_only": _subset_check(train, test.loc[seen], n_boot),
        }
    return out


# --------------------------------------------------------------------------
# rolling windows
# --------------------------------------------------------------------------

def _scored_frame(test: pd.DataFrame, scores: Dict[str, np.ndarray]) -> pd.DataFrame:
    frame = test[["unit_id", "unit_name", "fuel", "t", "y"]].copy()
    for name in SCORED_MODELS:
        frame[name] = scores[name]
    return frame


def rolling_eval(panel: pd.DataFrame, folds: List[FoldSpec], horizon: int, embargo: int,
                 protocol: dict, log=print) -> Tuple[List[dict], pd.DataFrame]:
    boot, fraction = protocol["bootstrap"], protocol["capture"]["top_fraction"]
    windows: List[dict] = []
    parts: List[pd.DataFrame] = []
    for fold in folds:
        train, test = make_split(panel, fold, horizon, embargo)
        entry: dict = {"window": fold.name, "test_start": fold.test_start}
        if len(test) == 0 or train["y"].sum() == 0 or test["y"].sum() == 0:
            entry.update(status="not_evaluable")
            windows.append(entry)
            continue
        scores = fit_predict(train, test)
        y = test["y"].to_numpy()
        t = test["t"].to_numpy()
        entry.update(
            status="ok", n_train=int(len(train)), n_test=int(len(test)),
            n_test_positive=int(y.sum()), n_test_units=int(test["unit_id"].nunique()),
            models={m: model_metrics(y, scores[m]) for m in SCORED_MODELS},
            capture={m: capture_at_top(t, y, scores[m], fraction) for m in SCORED_MODELS},
            bootstrap=clustered_bootstrap(y, scores, test["unit_id"].to_numpy(),
                                          boot["n_boot_window"], seed=boot["seed"]),
        )
        windows.append(entry)
        parts.append(_scored_frame(test, scores).assign(window=fold.name))
        m = entry["models"]
        log(f"  window {fold.name}: n={len(test):>6} pos={int(y.sum()):>5} "
            f"AUC B1={m['B1']['auc']:.3f} B2={m['B2']['auc']:.3f} M1={m['M1']['auc']:.3f}")
    pooled = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    return windows, pooled


def pooled_summary(pooled: pd.DataFrame, windows: List[dict], protocol: dict) -> dict:
    boot, fraction = protocol["bootstrap"], protocol["capture"]["top_fraction"]
    y = pooled["y"].to_numpy()
    scores = {m: pooled[m].to_numpy() for m in SCORED_MODELS}
    metrics = {m: model_metrics(y, scores[m]) for m in SCORED_MODELS}
    b1 = metrics["B1"]["brier"]
    for m in ("B2", "M1", "M2"):
        metrics[m]["brier_skill_vs_B1"] = 1.0 - metrics[m]["brier"] / b1 if b1 > 0 else None
    ok = [w for w in windows if w["status"] == "ok"]
    won = lambda other: int(sum(w["models"]["M1"]["auc"] > w["models"][other]["auc"] for w in ok))
    boot_out = clustered_bootstrap(y, scores, pooled["unit_id"].to_numpy(),
                                   boot["n_boot_pooled"], seed=boot["seed"])
    ci = boot_out["ci95"]["d_auc_M1_B1"]
    return {
        "n_rows": int(len(pooled)), "n_positive": int(y.sum()),
        "n_windows": len(ok), "windows_M1_beats_B1": won("B1"), "windows_M1_beats_B2": won("B2"),
        "models": metrics, "bootstrap": boot_out,
        "calibration_M1": calibration_summary(y, scores["M1"]),
        "capture": {m: capture_at_top(pooled["t"].to_numpy(), y, scores[m], fraction)
                    for m in SCORED_MODELS},
        "evidence_of_gain": bool(ci[0] is not None and ci[0] > 0),
        "evidence_rule": protocol["primary"]["evidence_of_gain_rule"],
    }


# --------------------------------------------------------------------------
# grid
# --------------------------------------------------------------------------

def _compact(res: dict) -> dict:
    m, ci = res["models"], res.get("bootstrap", {}).get("ci95", {})
    return {
        "n_test": res["n_test"], "n_test_positive": res["n_test_positive"],
        "auc": {k: m[k]["auc"] for k in ("B1", "B2", "M1", "M2")},
        "d_auc_M1_B1": m["M1"]["auc"] - m["B1"]["auc"], "d_auc_M1_B1_ci": ci.get("d_auc_M1_B1"),
        "d_auc_M1_B2": m["M1"]["auc"] - m["B2"]["auc"], "d_auc_M1_B2_ci": ci.get("d_auc_M1_B2"),
        "brier_skill_M1_vs_B1": m["M1"]["brier_skill_vs_B1"], "brier_skill_ci": ci.get("bss_M1_vs_B1"),
    }


def run_cell(args: tuple) -> dict:
    """One grid setting on the strict folds (module level so a process pool can run it)."""
    versions, fuel, spec, protocol, snapshot_ts = args
    mode = MODES["strict"]
    filtered = filter_versions(versions, spec.exclude_tests, spec.exclude_uninformative,
                               protocol["reason_filters"])
    cfg = PanelConfig(horizon_days=spec.horizon_days, merge_gap_hours=spec.merge_gap_hours, **mode.panel)
    panel, _ = build_panel(filtered, cfg, fuel, snapshot_ts=snapshot_ts)
    out = {**asdict(spec), "key": spec.key(), "n_versions": int(len(filtered)), "folds": {}}
    for fold in mode.folds:
        if fold.name not in protocol["grid"]["folds"]:
            continue
        train, test = make_split(panel, fold, spec.horizon_days, mode.embargo_days)
        res = evaluate_one(train, test, protocol["bootstrap"]["n_boot_grid"])
        out["folds"][fold.name] = None if res is None else _compact(res)
    return out


def _limit_threads() -> None:  # pragma: no cover - runs in worker processes
    from threadpoolctl import threadpool_limits
    threadpool_limits(limits=1)


def run_grid(versions: pd.DataFrame, fuel: Dict[str, str], protocol: dict,
             snapshot_ts: pd.Timestamp, workers: int) -> List[dict]:
    tasks = [(versions, fuel, spec, protocol, snapshot_ts) for spec in grid_specs(protocol)]
    if workers <= 1:
        return [run_cell(t) for t in tasks]
    with ProcessPoolExecutor(max_workers=workers, initializer=_limit_threads) as pool:
        return list(pool.map(run_cell, tasks))


def grid_summary(cells: List[dict]) -> dict:
    out: dict = {"n_cells": len(cells), "folds": {}}
    for fold in sorted({f for c in cells for f in c["folds"]}):
        rows = [c["folds"][fold] for c in cells if c["folds"].get(fold)]
        d = np.array([r["d_auc_M1_B1"] for r in rows])
        cis = [r["d_auc_M1_B1_ci"] for r in rows if r["d_auc_M1_B1_ci"] and r["d_auc_M1_B1_ci"][0] is not None]
        out["folds"][fold] = {
            "n_evaluated": len(rows), "M1_above_B1": int((d > 0).sum()),
            "interval_excludes_zero_above": int(sum(ci[0] > 0 for ci in cis)),
            "interval_excludes_zero_below": int(sum(ci[1] < 0 for ci in cis)),
            "d_auc_min": float(d.min()), "d_auc_median": float(np.median(d)), "d_auc_max": float(d.max()),
        }
    return out


# --------------------------------------------------------------------------
# run + report
# --------------------------------------------------------------------------

def run_robustness(versions: pd.DataFrame, fuel: Dict[str, str], protocol: dict,
                   workers: int = 1, log=print) -> dict:
    prim = protocol["primary"]
    mode = MODES[prim["mode"]]
    cfg = PanelConfig(horizon_days=prim["horizon_days"], merge_gap_hours=prim["merge_gap_hours"], **mode.panel)
    snapshot_ts = snapshot_time(versions)
    panel, meta = build_panel(versions, cfg, fuel)
    w = prim["windows"]
    last_t = panel.loc[panel["label_complete"], "t"].max()
    folds = rolling_folds(w["first_test_start"], last_t, w["min_window_days"])
    log(f"primary panel: {len(panel):,} rows, {panel['unit_id'].nunique()} units; "
        f"{len(folds)} rolling windows")
    windows, pooled = rolling_eval(panel, folds, cfg.horizon_days, w["embargo_days"], protocol, log)
    boot, ut = protocol["bootstrap"], protocol["unit_types"]

    result: dict = {
        "panel_meta": meta, "windows": windows,
        "pooled": pooled_summary(pooled, windows, protocol),
        "by_fuel_pooled": fuel_breakdown(pooled, boot["n_boot_fuel"], ut["min_units_with_events_for_interval"]),
        "units": unit_table(pooled).to_dict(orient="records"),
        "strict_folds": {},
    }
    for fold in mode.folds:
        train, test = make_split(panel, fold, cfg.horizon_days, mode.embargo_days)
        scores = fit_predict(train, test)
        scored = _scored_frame(test, scores)
        result["strict_folds"][fold.name] = {
            "n_test": int(len(test)), "n_positive": int(test["y"].sum()),
            "auc": {m: auc_rank(test["y"].to_numpy(), scores[m]) for m in SCORED_MODELS},
            "units": unit_table(scored).to_dict(orient="records"),
            "by_fuel": fuel_breakdown(scored, boot["n_boot_fuel"], ut["min_units_with_events_for_interval"]),
            "ablation": group_ablation(train, test, protocol["ablation_groups"]),
        }
        log(f"  strict {fold.name}: AUC B1={result['strict_folds'][fold.name]['auc']['B1']:.3f} "
            f"M1={result['strict_folds'][fold.name]['auc']['M1']:.3f}")
    result["post_hoc_checks"] = post_hoc_checks(panel, list(mode.folds), cfg.horizon_days,
                                                mode.embargo_days, boot["n_boot_fuel"])
    log(f"grid: {len(grid_specs(protocol))} settings on {workers} worker(s)")
    cells = run_grid(versions, fuel, protocol, snapshot_ts, workers)
    result["grid"] = {"cells": cells, "summary": grid_summary(cells)}
    return result


def build_report(ods202: Path, ods039: Optional[Path], protocol_path: Path, workers: int,
                 verify: bool, log=print) -> dict:
    protocol = load_protocol(protocol_path)
    config = load_snapshot_config()
    versions = load_message_versions(ods202, verify=verify)
    fuel = load_fuel_lookup(ods039, verify=verify) if ods039 else {}
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Robustness of the Elia forced-outage risk result. Belgian fleet, historical "
                  "snapshot, research only. Not a property of the 600 MW unit."),
        "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "data": {"ods202_sha256": sha256_file(Path(ods202)),
                 "expected_ods202_sha256": config["files"]["ods202"]["sha256"],
                 "snapshot": config["snapshot"], "licence": config["licence"],
                 "attribution": config["attribution"]},
        "results": run_robustness(versions, fuel, protocol, workers, log),
    }
    return _clean(report)


# --------------------------------------------------------------------------
# markdown
# --------------------------------------------------------------------------

def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def render_markdown(report: dict) -> str:
    r, p = report["results"], report["protocol"]["content"]
    pooled = r["pooled"]
    m, ci = pooled["models"], pooled["bootstrap"]["ci95"]
    L = [
        "# Elia forced-outage risk: robustness",
        "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` "
        f"(SHA-256 `{report['protocol']['sha256'][:12]}`, declared {report['protocol']['declared_utc']}) "
        "was written before the first run; nothing is committed, so this is not a registered pre-registration. "
        "Belgian fleet, historical snapshot, research only.", "",
        "## Primary: rolling windows, 30 days, strict, all units", "",
        f"{pooled['n_windows']} quarterly test windows, each trained only on earlier data "
        f"(purge of 30 days plus {p['primary']['windows']['embargo_days']}-day embargo). "
        f"Pooled: {pooled['n_rows']:,} unit-days, {pooled['n_positive']:,} positive.", "",
        "| | B1 per-unit rate | B2 recency | M1 logistic | M2 boosting |", "|---|---|---|---|---|",
        "| Pooled AUC | " + " | ".join(_fmt(m[k]["auc"]) for k in SCORED_MODELS) + " |", "",
        f"- **Pooled delta AUC M1 minus B1: {m['M1']['auc'] - m['B1']['auc']:+.3f} {_ci(ci['d_auc_M1_B1'])}** "
        f"(unit-clustered 95% interval). M1 is above B1 in **{pooled['windows_M1_beats_B1']} of {pooled['n_windows']}** windows.",
        f"- Delta AUC M1 minus B2: {m['M1']['auc'] - m['B2']['auc']:+.3f} {_ci(ci['d_auc_M1_B2'])}; "
        f"M1 above B2 in {pooled['windows_M1_beats_B2']} of {pooled['n_windows']} windows.",
        f"- Brier skill M1 vs B1: {_fmt(m['M1']['brier_skill_vs_B1'])} {_ci(ci['bss_M1_vs_B1'])}. "
        f"Calibration of M1: slope {_fmt(pooled['calibration_M1']['slope'], 2)}, ECE {_fmt(pooled['calibration_M1']['ece'])}.",
        f"- Rule declared in advance: {pooled['evidence_rule']} **Result: "
        f"{'the pooled interval excludes zero (evidence of gain)' if pooled['evidence_of_gain'] else 'the pooled interval includes zero (no demonstrated gain over B1)'}.**", "",
        "### Windows", "",
        "| window | test rows | positives | AUC B1 | AUC B2 | AUC M1 | AUC M2 | delta M1-B1 (95% CI) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for w in r["windows"]:
        if w["status"] != "ok":
            L.append(f"| {w['window']} | not evaluable |" + " |" * 6)
            continue
        a = w["models"]
        L.append(f"| {w['window']} | {w['n_test']:,} | {w['n_test_positive']:,} | " +
                 " | ".join(_fmt(a[k]["auc"]) for k in SCORED_MODELS) +
                 f" | {a['M1']['auc'] - a['B1']['auc']:+.3f} {_ci(w['bootstrap']['ci95']['d_auc_M1_B1'])} |")
    top = int(p["capture"]["top_fraction"] * 100)
    L += ["", f"### Decision metric: top {top}% of units each day", "",
          f"Share of positive unit-days that fall among the top {top}% of units by score that day (recall), "
          "and the hit rate among flagged unit-days relative to the base rate (lift). A unit-day is positive when an "
          "episode starts within the next 30 days. No interval; the windows show the spread. Random flagging gives "
          f"recall of about {top}% and lift 1.", "",
          "| model | recall | precision | lift |", "|---|---|---|---|"]
    for k in SCORED_MODELS:
        c = pooled["capture"][k]
        L.append(f"| {k} | {_pct(c['recall'])} | {_pct(c['precision'])} | {_fmt(c['lift'], 2)} |")

    L += ["", "## Where the gain sits", "",
          "Scores come from the all-unit fit; AUC is pooled within each group. Within-unit AUC is the mean over units "
          "with both classes. In the strict folds B1 is constant within a unit, so its within-unit AUC is exactly 0.5 and "
          "anything above 0.5 for M1 is timing information. In the pooled windows B1 is refreshed each window, so it can "
          "drift off 0.5.", ""]
    views = [("Rolling windows pooled", r["by_fuel_pooled"])] + [
        (f"Strict {k}", v["by_fuel"]) for k, v in r["strict_folds"].items()]
    for title, rows in views:
        L += [f"### {title}", "", "| fuel class | units (with event) | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |",
              "|---|---|---|---|---|---|---|---|"]
        for row in rows:
            if row["status"] != "ok":
                L.append(f"| {row['fuel']} | {row['n_units']} ({row['n_units_with_event']}) | {row['n_positive']} | one class only |" + " |" * 4)
                continue
            a = row["auc"]
            L.append(f"| {row['fuel']} | {row['n_units']} ({row['n_units_with_event']}) | {row['n_positive']:,} | "
                     f"{_fmt(a['B1'])} | {_fmt(a['B2'])} | {_fmt(a['M1'])} | {row['d_auc_M1_B1']:+.3f} {_ci(row['d_auc_M1_B1_ci'])} | "
                     f"{_fmt(row['within_unit_auc_B1_mean'])} / {_fmt(row['within_unit_auc_M1_mean'])} ({row['n_units_within']}) |")
        L.append("")
    L += ["### Feature-group ablation (M1 refit without the group; drop in AUC, positive = the group helped)", "",
          "| fold | subset | AUC full | " + " | ".join(p["ablation_groups"]) + " |",
          "|---|---|---|" + "---|" * len(p["ablation_groups"])]
    for fold, v in r["strict_folds"].items():
        for subset, s in v["ablation"]["subsets"].items():
            L.append(f"| {fold} | {subset} ({s['n_positive']:,} pos.) | {_fmt(s['auc_full'])} | " +
                     " | ".join(f"{s['without_group'][g]['delta']:+.3f}" for g in p["ablation_groups"]) + " |")
    L.append("")

    L += ["## Post-hoc checks (NOT declared in advance)", "",
          "Added after seeing that M1's within-unit AUC is below 0.5. Two explanations were tested once each; "
          "treat them as explanations to confirm, not as results.",
          "- *Available units only*: a unit already in a forced outage cannot start a new episode (episodes are merged), "
          "so its label is mechanically 0. Here both training and test keep only units that are not in a forced outage on day t.",
          "- *Seen units only*: B1 falls back to the global rate for a unit with no training rows, so units that enter late "
          "favour M1. Here the test keeps only units present in training.", "",
          "| fold | subset | test rows | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |",
          "|---|---|---|---|---|---|---|---|---|"]
    for fold, block in r["post_hoc_checks"].items():
        for name in ("available_only", "seen_units_only"):
            s = block[name]
            if s is None:
                L.append(f"| {fold} | {name} | not evaluable |" + " |" * 6)
                continue
            a = s["auc"]
            L.append(f"| {fold} | {name} | {s['n_test']:,} | {s['n_test_positive']:,} | {_fmt(a['B1'])} | {_fmt(a['B2'])} | "
                     f"{_fmt(a['M1'])} | {s['d_auc_M1_B1']:+.3f} {_ci(s['d_auc_M1_B1_ci'])} | "
                     f"{_fmt(s['within_unit_auc_B1_mean'])} / {_fmt(s['within_unit_auc_M1_mean'])} ({s['n_units_within']}) |")
    L += [""]
    for fold, block in r["post_hoc_checks"].items():
        L.append(f"- {fold}: {_pct(block['share_test_rows_in_forced_now'])} of test rows are units already in a forced outage "
                 f"(positive rate {_pct(block['positive_rate_in_forced_now'])} against {_pct(block['positive_rate_available'])} for available units); "
                 f"{_pct(block['share_test_rows_unit_unseen_in_training'])} of test rows belong to units absent from training.")
    L.append("")

    gs = r["grid"]["summary"]
    L += ["## Sensitivity grid (descriptive; all settings reported, none selected)", "",
          f"{gs['n_cells']} settings: horizon {p['grid']['horizon_days']} days, merge gap {p['grid']['merge_gap_hours']} h, "
          "test messages in or out, uninformative reasons in or out. Strict folds, 200 bootstrap resamples per cell (coarse).", "",
          "| fold | settings | M1 above B1 | interval excludes zero (above) | interval excludes zero (below) | delta AUC min / median / max |",
          "|---|---|---|---|---|---|"]
    for fold, s in gs["folds"].items():
        L.append(f"| {fold} | {s['n_evaluated']} | {s['M1_above_B1']} | {s['interval_excludes_zero_above']} | "
                 f"{s['interval_excludes_zero_below']} | {s['d_auc_min']:+.3f} / {s['d_auc_median']:+.3f} / {s['d_auc_max']:+.3f} |")
    L += ["", "| setting | 2025 delta M1-B1 (CI) | 2026 delta M1-B1 (CI) | 2025 delta M1-B2 | 2026 delta M1-B2 |", "|---|---|---|---|---|"]
    for c in r["grid"]["cells"]:
        f25, f26 = c["folds"].get("test_2025"), c["folds"].get("test_2026")
        cell = lambda f, k, kc=None: "n/a" if not f else (f"{f[k]:+.3f}" + (f" {_ci(f[kc])}" if kc else ""))
        L.append(f"| {c['key']} | {cell(f25, 'd_auc_M1_B1', 'd_auc_M1_B1_ci')} | {cell(f26, 'd_auc_M1_B1', 'd_auc_M1_B1_ci')} | "
                 f"{cell(f25, 'd_auc_M1_B2')} | {cell(f26, 'd_auc_M1_B2')} |")
    L += ["", "## Limits", "",
          "- About 46 units; one extra high-event unit can move an interval. Windows overlap in what they learn from, so the pooled interval is not a count of independent tests.",
          "- Labels are operator-reported forced unavailability; 58.7% of final forced messages say 'Awaiting information'. The reason filters judge each version on its own text.",
          "- The first rolling windows train on only a few months of data.",
          "- Nothing here concerns the 600 MW unit or any plant outside Belgium.", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ods202", required=True, type=Path)
    parser.add_argument("--ods039", type=Path, default=None)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "reports" / "outage_risk")
    parser.add_argument("--allow-hash-mismatch", action="store_true")
    args = parser.parse_args(argv)

    report = build_report(args.ods202, args.ods039, args.protocol, args.workers,
                          verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "elia_robustness.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "elia_robustness.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
