"""Re-evaluation of the Unit 1 (600 MW) power forecasts against persistence.

    python -m scripts.forecasting_eval.unit1_eval [--xlsx PATH] [--out DIR] [--n-boot N]

Steps, all from tracked files (the workbook and the frozen model's feature manifest):

1. Rebuild the manifest's 119 features from the workbook (71 raw tags, 44 lag
   features, 4 time features) and the +2 / +10 / +30 minute targets.
2. Replicate the README's "temporal robustness" folds with the same model
   (LinearRegression on all 119 features, targets are power levels, no gap).
3. Add what the README does not report: a persistence baseline P(t+h) = P(t) on
   the same test rows, skill = 1 - RMSE_model / RMSE_persistence, and the effect
   of (a) a gap of h rows between training and test, (b) dropping the four time
   features (they come from a placeholder year, 1900, in a one-week file),
   (c) predicting the change from P(t) with a regularised or boosted model.
4. Two test designs: the README's three folds, and one final hold-out of the last
   1,645 rows (the size the paper uses). Nothing is tuned: every setting is fixed.
5. 95% intervals for skill by a moving-block bootstrap on the test rows
   (errors are strongly autocorrelated, so rows are not resampled one by one).

Regimes are defined from the past only (|P(t) - P(t-5)|) or, for comparison with
"skill during ramps", from the realised change; cut-offs come from training rows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_XLSX = PROJECT_ROOT / "data" / "raw" / "600mw" / "600 MW unit one-week operating data.xlsx"
MANIFEST = PROJECT_ROOT / "models" / "forecasting" / "600mw" / "600mw_forecasting_feature_manifest.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "forecasting"

POWER = "Power output\n（MW）"
HORIZONS: Dict[str, int] = {"2min": 1, "10min": 5, "30min": 15}   # rows at 2-minute sampling
README_FOLDS = (("Fold_1", 0.60, 0.80), ("Fold_2", 0.70, 0.90), ("Fold_3", 0.80, 1.00))
README_RMSE = {"2min": 3.639241, "10min": 12.59873, "30min": 34.491407}   # mean over folds, model metadata
README_R2 = {"2min": 0.998253, "10min": 0.974143, "30min": 0.814217}
HOLDOUT_ROWS = 1645
TIME_FEATURES = ["hour", "minute", "day_of_week", "day_of_month"]
PLACEHOLDER_YEAR = "1900"        # what the original feature file used for the year-less labels
SEED = 20261119


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------

def parse_time(labels: pd.Series) -> pd.Series:
    text = labels.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
    return pd.to_datetime(PLACEHOLDER_YEAR + "/" + text, format="%Y/%m/%d %H:%M:%S")


def build_features(raw: pd.DataFrame, feature_names: List[str]) -> pd.DataFrame:
    """Build exactly the manifest's features, in manifest order, in one go."""
    stamp = parse_time(raw["Time"])
    calendar = {"hour": stamp.dt.hour, "minute": stamp.dt.minute,
                "day_of_week": stamp.dt.dayofweek, "day_of_month": stamp.dt.day}
    columns: Dict[str, pd.Series] = {}
    for name in feature_names:
        if name in calendar:
            columns[name] = calendar[name].astype(float)
        elif "_lag_" in name:
            base, step = name.rsplit("_lag_", 1)
            columns[name] = raw[base].shift(int(step))
        else:
            columns[name] = raw[name].astype(float)
    return pd.DataFrame(columns)


def horizon_frame(features: pd.DataFrame, steps: int, tail: int = 0) -> Tuple[pd.DataFrame, np.ndarray]:
    """Rows with every feature present and a target ``max(steps, tail)`` rows ahead; targets are
    P(t + steps). Passing the longest horizon as ``tail`` gives every horizon the same rows
    (and so the same fold boundaries), as the README's single feature file does."""
    keep = features.notna().all(axis=1) & features[POWER].shift(-max(steps, tail)).notna()
    target = features[POWER].shift(-steps)
    index = np.flatnonzero(keep.to_numpy())
    if index.size and not (np.diff(index) == 1).all():
        raise ValueError("valid rows are not contiguous; gaps would break the split logic")
    return features.loc[keep].reset_index(drop=True), target[keep].to_numpy(dtype=float)


# --------------------------------------------------------------------------
# splits and models
# --------------------------------------------------------------------------

def readme_split(total: int, fold: Tuple[str, float, float]) -> Tuple[slice, slice]:
    """The README's fold boundaries: train on [0, a), test on [a, b)."""
    _, train_frac, test_frac = fold
    train_end = int(total * train_frac)
    return slice(0, train_end), slice(train_end, int(total * test_frac))


def holdout_split(total: int, rows: int = HOLDOUT_ROWS) -> Tuple[slice, slice]:
    start = total - rows
    return slice(0, start), slice(start, total)


def gapped(train: slice, gap: int) -> slice:
    """Drop the last ``gap`` training rows: a row's target is P(t + gap), so with a gap equal
    to the horizon no training target falls on or after the first test row's time."""
    return slice(train.start, max(train.stop - gap, train.start))


def ridge() -> object:
    return make_pipeline(StandardScaler(), Ridge(alpha=10.0))


def hgb() -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=200,
                                         early_stopping=False, random_state=0)


# name -> (model factory, drop time features, predicts the change from P(t), gap in rows (None = no gap, 'h' = horizon))
VARIANTS: Dict[str, Tuple[Callable[[], object], bool, bool, str]] = {
    "readme_replica": (LinearRegression, False, False, "none"),
    "lr_gap": (LinearRegression, False, False, "h"),
    "lr_gap_no_time": (LinearRegression, True, False, "h"),
    "ridge_change_gap_no_time": (ridge, True, True, "h"),
    "hgb_change_gap_no_time": (hgb, True, True, "h"),
}


def fit_predict(name: str, x_train: pd.DataFrame, y_train: np.ndarray, x_test: pd.DataFrame) -> np.ndarray:
    factory, drop_time, change, _ = VARIANTS[name]
    cols = [c for c in x_train.columns if not (drop_time and c in TIME_FEATURES)]
    base_train, base_test = x_train[POWER].to_numpy(), x_test[POWER].to_numpy()
    model = factory().fit(x_train[cols], y_train - base_train if change else y_train)
    out = model.predict(x_test[cols])
    return base_test + out if change else out


# --------------------------------------------------------------------------
# metrics
# --------------------------------------------------------------------------

def rmse(e: np.ndarray) -> float:
    return float(np.sqrt(np.mean(e * e)))


def r2(y: np.ndarray, pred: np.ndarray) -> float:
    return float(1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2))


def skill(e_model: np.ndarray, e_base: np.ndarray) -> float:
    return 1.0 - rmse(e_model) / rmse(e_base)


def block_indices(n: int, block: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    """(n_boot, n) row indices for a moving-block bootstrap."""
    block = max(1, min(block, n))
    n_blocks = math.ceil(n / block)
    starts = rng.integers(0, n - block + 1, size=(n_boot, n_blocks))
    return (starts[:, :, None] + np.arange(block)).reshape(n_boot, -1)[:, :n]


def skill_ci(e_model2: np.ndarray, e_base2: np.ndarray, idx: np.ndarray) -> List[float]:
    draws = 1.0 - np.sqrt(e_model2[idx].mean(axis=1) / e_base2[idx].mean(axis=1))
    return [float(v) for v in np.percentile(draws, [2.5, 97.5])]


def regime_masks(x_train: pd.DataFrame, y_train: np.ndarray, x_test: pd.DataFrame,
                 y_test: np.ndarray) -> Dict[str, np.ndarray]:
    """Ramp / steady masks; cut-offs are the 75th percentile of training rows."""
    lag = f"{POWER}_lag_5"
    past_tr = np.abs(x_train[POWER].to_numpy() - x_train[lag].to_numpy())
    past_te = np.abs(x_test[POWER].to_numpy() - x_test[lag].to_numpy())
    real_tr = np.abs(y_train - x_train[POWER].to_numpy())
    real_te = np.abs(y_test - x_test[POWER].to_numpy())
    ramp_past = past_te >= np.percentile(past_tr, 75)
    ramp_real = real_te >= np.percentile(real_tr, 75)
    return {"ramp_by_past_change": ramp_past, "steady_by_past_change": ~ramp_past,
            "ramp_by_realised_change": ramp_real, "steady_by_realised_change": ~ramp_real}


# --------------------------------------------------------------------------
# run
# --------------------------------------------------------------------------

def evaluate_set(label: str, horizon: str, steps: int, frame: pd.DataFrame, y: np.ndarray,
                 train: slice, test: slice, variant_names: List[str], n_boot: int,
                 rng: np.random.Generator) -> Dict[str, object]:
    x_te, y_te = frame.iloc[test], y[test]
    base_pred = x_te[POWER].to_numpy()
    e_base = base_pred - y_te
    out: Dict[str, object] = {
        "test_set": label, "horizon": horizon, "n_test": int(len(y_te)),
        "persistence": {"rmse": rmse(e_base), "r2": r2(y_te, base_pred)}, "variants": {},
    }
    idx = block_indices(len(y_te), max(20, 4 * steps), n_boot, rng) if n_boot else None
    for name in variant_names:
        tr = gapped(train, steps if VARIANTS[name][3] == "h" else 0)
        x_tr, y_tr = frame.iloc[tr], y[tr]
        pred = fit_predict(name, x_tr, y_tr, x_te)
        e = pred - y_te
        entry = {"rmse": rmse(e), "r2": r2(y_te, pred), "skill_vs_persistence": skill(e, e_base),
                 "n_train": int(len(y_tr))}
        if idx is not None:
            entry["skill_ci95"] = skill_ci(e * e, e_base * e_base, idx)
        regimes = regime_masks(x_tr, y_tr, x_te, y_te)
        entry["regimes"] = {
            r: {"n": int(m.sum()), "skill": skill(e[m], e_base[m]) if m.sum() > 20 else None}
            for r, m in regimes.items()}
        out["variants"][name] = entry
    return out


def run(raw: pd.DataFrame, feature_names: List[str], n_boot: int, holdout_rows: int = HOLDOUT_ROWS,
        log=print) -> List[Dict[str, object]]:
    features = build_features(raw, feature_names)
    rng = np.random.default_rng(SEED)
    results: List[Dict[str, object]] = []
    for horizon, steps in HORIZONS.items():
        frame, y = horizon_frame(features, steps, tail=max(HORIZONS.values()))
        total = len(y)
        for fold in README_FOLDS:
            train, test = readme_split(total, fold)
            results.append(evaluate_set(f"readme_{fold[0]}", horizon, steps, frame, y, train, test,
                                        list(VARIANTS), n_boot, rng))
        train, test = holdout_split(total, holdout_rows)
        results.append(evaluate_set("final_holdout_1645", horizon, steps, frame, y, train, test,
                                    [v for v in VARIANTS if v != "readme_replica"], n_boot, rng))
        log(f"{horizon}: {total} usable rows")
    return results


def summarise(results: List[Dict[str, object]]) -> Dict[str, object]:
    """Mean over the three README folds per horizon and variant, plus the hold-out."""
    out: Dict[str, object] = {}
    for horizon in HORIZONS:
        folds = [r for r in results if r["horizon"] == horizon and r["test_set"].startswith("readme_")]
        hold = next(r for r in results if r["horizon"] == horizon and r["test_set"].startswith("final_"))
        row = {"persistence_rmse_mean_folds": float(np.mean([r["persistence"]["rmse"] for r in folds])),
               "persistence_rmse_holdout": hold["persistence"]["rmse"], "variants": {}}
        for name in VARIANTS:
            have = [r["variants"][name] for r in folds]
            entry = {"rmse_mean_folds": float(np.mean([h["rmse"] for h in have])),
                     "r2_mean_folds": float(np.mean([h["r2"] for h in have])),
                     "skill_mean_folds": float(np.mean([h["skill_vs_persistence"] for h in have])),
                     "skill_by_fold": [h["skill_vs_persistence"] for h in have]}
            if name in hold["variants"]:
                entry["holdout"] = {k: hold["variants"][name][k]
                                    for k in ("rmse", "r2", "skill_vs_persistence", "skill_ci95")
                                    if k in hold["variants"][name]}
            row["variants"][name] = entry
        out[horizon] = row
    return out


def render_markdown(report: Dict[str, object]) -> str:
    s = report["summary"]
    lines = ["# Unit 1 forecasting re-evaluation", "",
             f"Run `{report['run_id']}`. One week of data (5,674 rows at 2 minutes); results describe this week only.", "",
             "## 1. Replication of the README numbers", "",
             "| horizon | README mean RMSE | replica mean RMSE | README mean R2 | replica mean R2 |", "|---|---|---|---|---|"]
    for h in HORIZONS:
        v = s[h]["variants"]["readme_replica"]
        lines.append(f"| {h} | {README_RMSE[h]:.3f} | {v['rmse_mean_folds']:.3f} | {README_R2[h]:.4f} | {v['r2_mean_folds']:.4f} |")
    lines += ["", "## 2. Against persistence (mean over the README's three folds)", "",
              "| horizon | persistence RMSE | " + " | ".join(f"{n} RMSE / skill" for n in VARIANTS) + " |",
              "|---|---|" + "---|" * len(VARIANTS)]
    for h in HORIZONS:
        cells = [f"{s[h]['variants'][n]['rmse_mean_folds']:.2f} / {s[h]['variants'][n]['skill_mean_folds']:+.1%}" for n in VARIANTS]
        lines.append(f"| {h} | {s[h]['persistence_rmse_mean_folds']:.2f} | " + " | ".join(cells) + " |")
    lines += ["", "Skill = 1 - RMSE_model / RMSE_persistence; positive means better than persistence. In this table it is the "
              "mean of the three fold skills, so it need not equal 1 - (mean RMSE / mean persistence RMSE) from the columns.", "",
              "## 3. Final hold-out (last 1,645 rows, gap of h rows, nothing tuned)", "",
              "| horizon | persistence RMSE | variant | RMSE | R2 | skill | 95% interval |", "|---|---|---|---|---|---|---|"]
    for h in HORIZONS:
        for n, v in s[h]["variants"].items():
            if "holdout" in v:
                ho = v["holdout"]
                ci = ho.get("skill_ci95")
                lines.append(f"| {h} | {s[h]['persistence_rmse_holdout']:.2f} | {n} | {ho['rmse']:.2f} | {ho['r2']:.4f} | "
                             f"{ho['skill_vs_persistence']:+.1%} | " + (f"[{ci[0]:+.1%}, {ci[1]:+.1%}]" if ci else "n/a") + " |")
    lines += ["", "## 4. Skill by regime on the final hold-out", "",
              "| horizon | variant | ramp (past) | steady (past) | ramp (realised) | steady (realised) |", "|---|---|---|---|---|---|"]
    for r in report["results"]:
        if r["test_set"].startswith("final_"):
            for n, v in r["variants"].items():
                g = v["regimes"]
                cell = lambda k: "n/a" if g[k]["skill"] is None else f"{g[k]['skill']:+.1%} (n={g[k]['n']})"
                lines.append(f"| {r['horizon']} | {n} | {cell('ramp_by_past_change')} | {cell('steady_by_past_change')} | "
                             f"{cell('ramp_by_realised_change')} | {cell('steady_by_realised_change')} |")
    lines += ["", "Ramp = top quarter of |change| in the training rows. 'Past' regimes use only what is known at time t, so "
              "they describe what an operator could act on. 'Realised' regimes are chosen from the outcome itself: persistence "
              "is near-perfect by construction when the realised change is small, so steady-realised skill is hugely negative "
              "for any model and ramp-realised skill is flattered. Read them as a decomposition of the error, not as a claim.", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--n-boot", type=int, default=1000)
    parser.add_argument("--check-features", type=Path, default=None,
                        help="optional: the original feature_set_D csv, to compare with the rebuilt features")
    args = parser.parse_args(argv)

    names = json.loads(MANIFEST.read_text(encoding="utf-8"))["features"]
    raw = pd.read_excel(args.xlsx, engine="openpyxl")
    report: Dict[str, object] = {}
    if args.check_features:
        ref = pd.read_csv(args.check_features)
        mine = build_features(raw, names)
        mine["Time"] = parse_time(raw["Time"]).astype(str)
        merged = ref.merge(mine, on="Time", suffixes=("_ref", ""))
        diffs = {n: float(np.nanmax(np.abs(merged[n + "_ref"].to_numpy(float) - merged[n].to_numpy(float))))
                 for n in names if n + "_ref" in merged}
        report["feature_check"] = {"rows_compared": int(len(merged)), "features_compared": len(diffs),
                                   "max_abs_difference": max(diffs.values()) if diffs else None}
    results = run(raw, names, args.n_boot)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report.update(run_id=f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", created_utc=created.isoformat(),
                  data_sha256=hashlib.sha256(args.xlsx.read_bytes()).hexdigest(),
                  n_boot=args.n_boot, seed=SEED, results=results, summary=summarise(results))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "unit1_forecast_eval.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "unit1_forecast_eval.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
