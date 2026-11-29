"""Unit 2 gas turbine: turbine energy yield (TEY) virtual-sensor card, scored against declared settings.

    python -m scripts.virtual_sensors.tey_eval --merged-repo DIR [--protocol FILE] [--out DIR]

Reads the five UCI gas-turbine files from the merged repository (read only; hashes are checked
against its data/manifest.json) and every setting from ``config/tey_protocol.json``. Nothing here
chooses a setting. For each input tier (A0 ambient only, A1 + TIT and TAT, A2 + CDP and GTEP) and
each model (ridge, boosting) it reports the error against two baselines (training mean; the best
single input), a split-conformal interval and its coverage, the input envelope (NOT_READY share),
error by operating regime, and the mean residual by period for the documented 2014 shift.

The estimate is DERIVED. It is a consistency check on the TEY reading, never a forecast, and CO and
NOX are never inputs. Rows are in file order and the files hold no clock, so "2014 row 359" is a row
index and a block of 168 rows is a week only if the hours were complete (about 16% are missing).

Speed: every bootstrap uses cumulative sums of the error series, so a moving-block resample costs
one gather of (n_boot x n_blocks) numbers per series, and the same blocks are shared by all series
so comparisons are paired.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = PROJECT_ROOT / "config" / "tey_protocol.json"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "virtual_sensors"
PAPER_REFERENCE = {
    "U2-01": {"rmse_mwh": 1.744, "r2": 0.9864, "test_years": [2014, 2015]},
    "U2-02": {"row": 359, "mean_residual_bias_mwh": 1.04},
}
SCOPE = ("Unit 2 gas turbine (UCI data), turbine energy yield estimated from other tags. DERIVED, a consistency "
         "check on the TEY reading, not a forecast and not a property of the 600 MW unit.")


# --------------------------------------------------------------------------
# protocol and data
# --------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_protocol(p: dict) -> None:
    forbidden, target = set(p["forbidden_inputs"]), p["card"]["target"]
    if target not in forbidden:
        raise ValueError("the target must be listed among the forbidden inputs")
    names = list(p["tiers"])
    for tier, cols in p["tiers"].items():
        if forbidden & set(cols):
            raise ValueError(f"tier {tier} uses a forbidden input: {sorted(forbidden & set(cols))}")
        if len(set(cols)) != len(cols):
            raise ValueError(f"tier {tier} repeats an input")
    for small, large in zip(names, names[1:]):
        if not set(p["tiers"][small]) <= set(p["tiers"][large]):
            raise ValueError(f"tier {large} must contain every input of {small}")
    for design, years in p["years"].items():
        if not isinstance(years, dict):
            continue
        fit, cal, test = set(years["fit"]), set(years["calibration"]), set(years["test"])
        if (fit & cal) or (fit & test) or (cal & test):
            raise ValueError(f"design {design}: fit, calibration and test years overlap")
        if max(fit | cal) >= min(test):
            raise ValueError(f"design {design}: test years must come after fit and calibration years")


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        protocol = json.load(handle)
    validate_protocol(protocol)
    return protocol


def load_frames(folder: Path, years: List[int], manifest_path: Optional[Path] = None) -> Tuple[pd.DataFrame, dict]:
    """One frame in file order with ``year`` and ``row`` columns, and the data identity."""
    entries: Dict[str, dict] = {}
    if manifest_path is not None:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            entries = {Path(e["path"]).name: e for e in json.load(handle)["files"] if "GasTurbine" in e["path"]}
    frames, hashes, verified = [], {}, []
    for year in years:
        path = Path(folder) / f"gt_{year}.csv"
        digest = sha256_file(path)
        hashes[path.name] = digest
        expected = entries.get(path.name)
        if expected is not None:
            if expected["sha256"] != digest:
                raise ValueError(f"{path.name} differs from the manifest hash")
            verified.append(path.name)
        frame = pd.read_csv(path)
        frame.insert(0, "year", year)
        frame.insert(1, "row", np.arange(len(frame)))
        frames.append(frame)
    sample = next(iter(entries.values()), {})
    identity = {"sha256": hashes, "verified_against_manifest": verified,
                "licence": sample.get("licence"), "doi": sample.get("doi"), "source_url": sample.get("source_url"),
                "rows_per_year": {int(f["year"].iloc[0]): int(len(f)) for f in frames}}
    return pd.concat(frames, ignore_index=True), identity


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------

def error_metrics(y: np.ndarray, pred: np.ndarray) -> dict:
    e = y - pred
    sse, sst = float(e @ e), float(((y - y.mean()) ** 2).sum())
    return {"n": int(len(y)), "rmse": math.sqrt(sse / len(y)), "mae": float(np.abs(e).mean()),
            "bias": float(e.mean()), "r2": 1.0 - sse / sst if sst > 0 else None}


def block_starts(n: int, block: int, n_boot: int, rng: np.random.Generator) -> Tuple[np.ndarray, int]:
    """Circular block bootstrap: block starts anywhere, blocks wrap past the end, so every row is equally likely."""
    block = max(1, min(block, n))
    return rng.integers(0, n, size=(n_boot, math.ceil(n / block))), block


def block_means(series: np.ndarray, starts: np.ndarray, block: int) -> np.ndarray:
    """Circular-block bootstrap means of k series (shape (k, n)) -> (n_boot, k), via cumulative sums."""
    wrapped = np.concatenate([series, series[:, :block]], axis=1)
    cum = np.concatenate([np.zeros((series.shape[0], 1)), np.cumsum(wrapped, axis=1)], axis=1)
    sums = cum[:, starts + block] - cum[:, starts]
    return sums.sum(axis=2).T / (starts.shape[1] * block)


def _pct(draws: np.ndarray) -> List[float]:
    return [float(v) for v in np.percentile(draws, [2.5, 97.5])]


def mean_draws(x: np.ndarray, block: int, n_boot: int, rng: np.random.Generator) -> np.ndarray:
    starts, blk = block_starts(len(x), block, n_boot, rng)
    return block_means(x[None, :], starts, blk)[:, 0]


def conformal_halfwidth(abs_residuals: np.ndarray, nominal: float) -> float:
    """Split-conformal half-width: the ceil((n+1)*nominal)-th smallest absolute residual."""
    n = len(abs_residuals)
    return float(np.sort(abs_residuals)[min(math.ceil((n + 1) * nominal), n) - 1])


def best_single_input(x: pd.DataFrame, y: np.ndarray) -> Tuple[str, float, float]:
    column = x.corrwith(pd.Series(y, index=x.index)).abs().idxmax()
    slope, intercept = np.polyfit(x[column].to_numpy(), y, 1)
    return str(column), float(slope), float(intercept)


def mean_shift_point(r: np.ndarray, min_segment: int) -> Optional[dict]:
    """Single mean shift with the largest standardised difference (exploratory, no interval)."""
    n = len(r)
    if n < 2 * min_segment + 1:
        return None
    cum, total = np.cumsum(r), float(r.sum())
    k = np.arange(min_segment, n - min_segment + 1)
    left, right = cum[k - 1] / k, (total - cum[k - 1]) / (n - k)
    best = int(np.argmax(np.sqrt(k * (n - k) / n) * np.abs(left - right)))
    return {"index": int(k[best]), "left_mean": float(left[best]), "right_mean": float(right[best]),
            "shift": float(right[best] - left[best])}


class Envelope:
    """Input range and joint-distance check; a row outside either is NOT_READY."""

    def __init__(self, reference: np.ndarray, percentiles: List[float], mahalanobis_percentile: float):
        self.lo, self.hi = np.percentile(reference, percentiles, axis=0)
        self.mean = reference.mean(axis=0)
        self.precision = np.linalg.pinv(np.atleast_2d(np.cov(reference, rowvar=False)))
        self.limit = float(np.percentile(self._d2(reference), mahalanobis_percentile))

    def _d2(self, x: np.ndarray) -> np.ndarray:
        d = x - self.mean
        return ((d @ self.precision) * d).sum(axis=1)

    def outside_range(self, x: np.ndarray) -> np.ndarray:
        """(n, p) True where an input is outside its percentile range."""
        return (x < self.lo) | (x > self.hi)

    def not_ready(self, x: np.ndarray) -> np.ndarray:
        return self.outside_range(x).any(axis=1) | (self._d2(x) > self.limit)


def make_model(name: str, cfg: dict):
    if name == "ridge":
        return make_pipeline(StandardScaler(), Ridge(alpha=cfg["alpha"]))
    if name == "hgb":
        return HistGradientBoostingRegressor(**cfg)
    raise ValueError(f"unknown model {name}")


# --------------------------------------------------------------------------
# one design
# --------------------------------------------------------------------------

def _ratio(means: np.ndarray, num: int, den: int, point_num: float, point_den: float) -> dict:
    return {"point": point_num / point_den, "ci95": _pct(np.sqrt(means[:, num] / means[:, den]))}


def drift_block(err: np.ndarray, year: np.ndarray, row: np.ndarray, first_test_year: int, documented_row: int,
                calibration_years: List[int], block: int, n_boot: int, rng: np.random.Generator,
                min_segment: int) -> dict:
    """Mean residual by period (documented row, calibration year, later test years) and one free mean shift."""
    periods: Dict[str, np.ndarray] = {}
    for y in calibration_years:
        periods[f"calibration_{y}"] = year == y
    first = year == first_test_year
    periods[f"{first_test_year}_rows_before_{documented_row}"] = first & (row < documented_row)
    periods[f"{first_test_year}_rows_from_{documented_row}"] = first & (row >= documented_row)
    for y in sorted(set(year[year > first_test_year].tolist())):
        periods[str(y)] = year == y
    draws, out = {}, {"periods": {}}
    for name, mask in periods.items():
        if mask.sum() == 0:
            continue
        draws[name] = mean_draws(err[mask], block, n_boot, rng)
        out["periods"][name] = {"n": int(mask.sum()), "mean_residual": float(err[mask].mean()), "ci95": _pct(draws[name])}
    before, after = f"{first_test_year}_rows_before_{documented_row}", f"{first_test_year}_rows_from_{documented_row}"
    if before in draws and after in draws:
        point = out["periods"][after]["mean_residual"] - out["periods"][before]["mean_residual"]
        out["documented_row_shift"] = {"point": point, "ci95": _pct(draws[after] - draws[before])}
    cal = [f"calibration_{y}" for y in calibration_years if f"calibration_{y}" in draws]
    if cal:
        # whole first test year against the calibration year(s) (independent periods)
        whole = mean_draws(err[first], block, n_boot, rng)
        ref = np.concatenate([err[periods[c]] for c in cal])
        out["first_test_year_minus_calibration"] = {
            "point": float(err[first].mean() - ref.mean()), "ci95": _pct(whole - mean_draws(ref, block, n_boot, rng))}
    point = mean_shift_point(err, min_segment)
    if point is not None:
        i = point["index"]
        point["first_row_after_shift"] = {"year": int(year[i]), "row": int(row[i])}
    out["free_mean_shift_exploratory"] = point
    return out


def run_design(name: str, years: dict, data: pd.DataFrame, protocol: dict, rng: np.random.Generator,
               log=print) -> dict:
    target = protocol["card"]["target"]
    boot, interval, env_cfg = protocol["bootstrap"], protocol["interval"], protocol["envelope"]
    block, n_boot = boot["block_rows"], boot["n_boot"]
    fit = data[data["year"].isin(years["fit"])]
    cal = data[data["year"].isin(years["calibration"])]
    test = data[data["year"].isin(years["test"])]
    y_fit, y_cal, y_test = (d[target].to_numpy(float) for d in (fit, cal, test))
    test_year, test_row = test["year"].to_numpy(), test["row"].to_numpy()
    pooled = f"{min(years['test'])}-{str(max(years['test']))[-2:]}"
    labels = {pooled: np.ones(len(test), bool), **{str(y): test_year == y for y in years["test"]}}
    starts = {lab: block_starts(int(m.sum()), block, n_boot, rng) for lab, m in labels.items()}
    cut = np.percentile(fit["CDP"], [100 / 3, 200 / 3])
    regime = np.digitize(test["CDP"].to_numpy(), cut)
    regime_names = ("low_CDP", "mid_CDP", "high_CDP")
    seq = pd.concat([cal, test]) if len(cal) else test
    seq_year, seq_row = seq["year"].to_numpy(), seq["row"].to_numpy()
    drift_cfg = protocol["drift"]
    out = {"years": years, "n_fit": int(len(fit)), "n_calibration": int(len(cal)), "n_test": int(len(test)),
           "test_label": pooled, "regime_cuts_CDP": [float(c) for c in cut], "tiers": {}}

    for tier, cols in protocol["tiers"].items():
        x_fit, x_cal, x_test = (d[cols].to_numpy(float) for d in (fit, cal, test))
        column, slope, intercept = best_single_input(fit[cols], y_fit)
        pred_test = {"B0": np.full(len(test), y_fit.mean()), "B1": slope * test[column].to_numpy(float) + intercept}
        pred_cal = {"B0": np.full(len(cal), y_fit.mean()), "B1": slope * cal[column].to_numpy(float) + intercept}
        for model_name, cfg in protocol["models"].items():
            model = make_model(model_name, cfg).fit(x_fit, y_fit)
            pred_test[model_name] = model.predict(x_test)
            pred_cal[model_name] = model.predict(x_cal) if len(cal) else np.empty(0)
        names = list(pred_test)
        index = {n: i for i, n in enumerate(names)}
        err = {n: y_test - p for n, p in pred_test.items()}
        e2 = np.vstack([err[n] ** 2 for n in names])
        metrics = {n: {lab: error_metrics(y_test[m], pred_test[n][m]) for lab, m in labels.items()} for n in names}
        means = {lab: block_means(e2[:, m], *starts[lab]) for lab, m in labels.items()}

        envelope = Envelope(np.vstack([x_fit, x_cal]) if len(cal) else x_fit, env_cfg["input_percentiles"],
                            env_cfg["mahalanobis_percentile"])
        flagged = envelope.not_ready(x_test)
        outside = envelope.outside_range(x_test)
        tier_out = {"inputs": cols, "b1": {"input": column, "slope": slope, "intercept": intercept},
                    "envelope": {"not_ready_share": {lab: float(flagged[m].mean()) for lab, m in labels.items()},
                                 "mahalanobis_limit": envelope.limit,
                                 "share_outside_range_by_input": {c: float(outside[:, i].mean()) for i, c in enumerate(cols)},
                                 "share_flagged_by_range": float(outside.any(axis=1).mean()),
                                 "share_flagged_by_joint_distance_only": float((flagged & ~outside.any(axis=1)).mean())},
                    "series": {}}
        for n in names:
            series = {"metrics": metrics[n]}
            if n in protocol["models"]:
                series["ratio_vs_B1"] = {lab: _ratio(means[lab], index[n], index["B1"], metrics[n][lab]["rmse"],
                                                     metrics["B1"][lab]["rmse"]) for lab in labels}
                series["ratio_vs_B0"] = {lab: _ratio(means[lab], index[n], index["B0"], metrics[n][lab]["rmse"],
                                                     metrics["B0"][lab]["rmse"]) for lab in labels}
                series["rmse_inside_envelope"] = (
                    error_metrics(y_test[~flagged], pred_test[n][~flagged]) if (~flagged).any() else None)
                series["rmse_outside_envelope"] = (
                    error_metrics(y_test[flagged], pred_test[n][flagged]) if flagged.any() else None)
                series["by_regime"] = {r: error_metrics(y_test[regime == i], pred_test[n][regime == i])
                                       for i, r in enumerate(regime_names) if (regime == i).any()}
                s1 = all(series["ratio_vs_B1"][str(y)]["ci95"][1] < 1.0 for y in years["test"])
                series["criteria"] = {"S1_accuracy": s1}
                if len(cal):
                    half = conformal_halfwidth(np.abs(y_cal - pred_cal[n]), interval["nominal"])
                    hit = (np.abs(err[n]) <= half).astype(float)
                    cover = {lab: {"point": float(hit[m].mean()),
                                   "ci95": _pct(block_means(hit[None, m], *starts[lab])[:, 0])} for lab, m in labels.items()}
                    low, high = interval["acceptable_coverage"]
                    series["interval"] = {"half_width_mwh": half, "nominal": interval["nominal"], "coverage": cover}
                    series["criteria"]["S2_interval"] = low <= cover[pooled]["point"] <= high
                    series["criteria"]["passes"] = bool(s1 and series["criteria"]["S2_interval"])
                else:
                    series["criteria"]["S2_interval"] = None
                    series["criteria"]["passes"] = None
            if n == "B1" or n in protocol["models"]:  # B1 shows whether a shift needs the extra inputs
                resid = np.concatenate([y_cal - pred_cal[n], err[n]]) if len(cal) else err[n]
                series["drift"] = drift_block(resid, seq_year, seq_row, min(years["test"]), drift_cfg["documented_row"],
                                              list(years["calibration"]), block, n_boot, rng, block)
            tier_out["series"][n] = series
        out["tiers"][tier] = tier_out
        log(f"  [{name}] {tier}: " + ", ".join(f"{n} {metrics[n][pooled]['rmse']:.3f}" for n in names))
    return out


def run(data: pd.DataFrame, protocol: dict, log=print) -> dict:
    rng = np.random.default_rng(protocol["bootstrap"]["seed"])
    return {name: run_design(name, years, data, protocol, rng, log)
            for name, years in protocol["years"].items() if isinstance(years, dict)}


def input_summary_by_year(data: pd.DataFrame, protocol: dict) -> dict:
    """POST-HOC description (not in the declared settings): mean and standard deviation of each tier input and TEY by year."""
    columns = sorted({c for cols in protocol["tiers"].values() for c in cols}) + [protocol["card"]["target"]]
    grouped = data.groupby("year")[columns]
    mean, std = grouped.mean(), grouped.std()
    return {int(y): {c: {"mean": float(mean.loc[y, c]), "std": float(std.loc[y, c])} for c in columns} for y in mean.index}


SHIFT_CHECK_INPUTS = ("TIT", "TAT", "GTEP")


def input_shift_check(data: pd.DataFrame, protocol: dict) -> dict:
    """POST-HOC (not in the declared settings): does each A2 driver still sit on its own straight-line
    relation to CDP? Residual of each driver on CDP, fitted on the primary fit rows and expressed in fit-residual
    standard deviations, by the same periods as the TEY residual. This asks whether a TEY residual shift
    lives in TEY or in the inputs the estimate uses. Own random stream, so the declared results are untouched."""
    years, drift = protocol["years"]["primary"], protocol["drift"]
    block, n_boot = protocol["bootstrap"]["block_rows"], protocol["bootstrap"]["n_boot"]
    fit = data[data["year"].isin(years["fit"])]
    seq = data[data["year"].isin(years["calibration"] + years["test"])]
    rng = np.random.default_rng(protocol["bootstrap"]["seed"] + 1)
    out = {}
    for col in SHIFT_CHECK_INPUTS:
        slope, intercept = np.polyfit(fit["CDP"].to_numpy(float), fit[col].to_numpy(float), 1)
        sd = float(np.std(fit[col].to_numpy(float) - (slope * fit["CDP"].to_numpy(float) + intercept)))
        z = (seq[col].to_numpy(float) - (slope * seq["CDP"].to_numpy(float) + intercept)) / sd
        out[col] = {"fit_residual_sd": sd,
                    **drift_block(z, seq["year"].to_numpy(), seq["row"].to_numpy(), min(years["test"]), drift["documented_row"],
                                  list(years["calibration"]), block, n_boot, rng, block)}
    return out


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def _clean(obj):
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        return None if not math.isfinite(float(obj)) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj


def _git(*args: str) -> Optional[str]:
    try:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def build_report(merged_repo: Path, protocol_path: Path = PROTOCOL_PATH, log=print) -> dict:
    protocol = load_protocol(protocol_path)
    all_years = sorted({y for v in protocol["years"].values() if isinstance(v, dict)
                        for key in ("fit", "calibration", "test") for y in v[key]})
    data, identity = load_frames(Path(merged_repo) / "data" / "raw" / "GasTurbine", all_years,
                                 Path(merged_repo) / "data" / "manifest.json")
    created = datetime.now(timezone.utc)
    module_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(), "scope": SCOPE, "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "data": identity, "paper_reference": PAPER_REFERENCE,
        "results": run(data, protocol, log),
        "post_hoc_input_summary_by_year": input_summary_by_year(data, protocol),
        "post_hoc_input_vs_cdp": input_shift_check(data, protocol),
    }
    return _clean(report)


def _f(x: Optional[float], nd: int = 3) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def _ci(ci: Optional[List[float]], nd: int = 3, sign: bool = False) -> str:
    if not ci:
        return ""
    fmt = f"{{:+.{nd}f}}" if sign else f"{{:.{nd}f}}"
    return "[" + fmt.format(ci[0]) + ", " + fmt.format(ci[1]) + "]"


def _period(entry: Optional[dict]) -> str:
    return "n/a" if entry is None else f"{entry['mean_residual']:+.2f} {_ci(entry['ci95'], 2, True)}"


def _shift(entry: Optional[dict]) -> str:
    return "n/a" if entry is None else f"{entry['point']:+.2f} {_ci(entry['ci95'], 2, True)}"


def _free_shift(entry: Optional[dict]) -> str:
    if entry is None:
        return "n/a"
    where = entry["first_row_after_shift"]
    return f"{where['year']} row {where['row']}, {entry['shift']:+.2f}"


def _verdict(criteria: dict) -> str:
    if criteria.get("passes") is None:
        return "S1 " + ("ok" if criteria["S1_accuracy"] else "fails")
    if criteria["passes"]:
        return "**passes**"
    failed = [k.split("_")[0] for k in ("S1_accuracy", "S2_interval") if not criteria[k]]
    return "rejected (" + ", ".join(failed) + ")"


def render_markdown(report: dict) -> str:
    p, d = report["protocol"], report["data"]
    res, content = report["results"], p["content"]
    L = ["# Unit 2 TEY virtual sensor: card results", "",
         f"Run `{report['run_id']}`. Settings `{p['file']}` (SHA-256 `{p['sha256'][:12]}`, declared {p['declared_utc']}) were written before the run; "
         "nothing is committed, so this is a declared protocol, not a registered pre-registration. "
         f"Data: UCI gas-turbine files from the merged repository, read only, {len(d['verified_against_manifest'])} of {len(d['sha256'])} hashes verified against its manifest "
         f"({d.get('licence')}, DOI {d.get('doi')}). {report['scope']}", ""]
    for design, block in res.items():
        y = block["years"]
        L += [f"## Design `{design}`: fit {y['fit']}, calibration {y['calibration'] or 'none'}, test {y['test']}",
              f"{block['n_fit']:,} fit rows, {block['n_calibration']:,} calibration rows, {block['n_test']:,} test rows. "
              f"RMSE in MWh; ratio is RMSE(model) / RMSE(B1), 95% moving-block interval. B0 = fit-row mean, B1 = best single input of the tier.", "",
              f"| tier | series | RMSE {' | RMSE '.join(str(v) for v in y['test'])} | RMSE {block['test_label']} | R2 | ratio vs B1 {' | ratio vs B1 '.join(str(v) for v in y['test'])} | 90% interval coverage | NOT_READY | verdict |",
              "|" + "---|" * (7 + len(y["test"]) * 2)]
        for tier, t in block["tiers"].items():
            for name, s in t["series"].items():
                m = s["metrics"]
                row = [tier, f"{name} ({t['b1']['input']})" if name == "B1" else name]
                row += [_f(m[str(v)]["rmse"]) for v in y["test"]] + [_f(m[block["test_label"]]["rmse"]), _f(m[block["test_label"]]["r2"], 4)]
                if "ratio_vs_B1" in s:
                    row += [f"{_f(s['ratio_vs_B1'][str(v)]['point'])} {_ci(s['ratio_vs_B1'][str(v)]['ci95'])}" for v in y["test"]]
                    cov = s.get("interval", {}).get("coverage", {}).get(block["test_label"])
                    row += [f"{cov['point']:.1%} {_ci(cov['ci95'], 3)}" if cov else "none",
                            f"{t['envelope']['not_ready_share'][block['test_label']]:.1%}", _verdict(s["criteria"])]
                else:
                    row += [""] * len(y["test"]) + ["", "", ""]
                L.append("| " + " | ".join(row) + " |")
        L.append("")
    primary, paper = res.get("primary"), res.get("paper_style")
    ref = report["paper_reference"]["U2-01"]
    if paper:
        L += ["### Against the paper's figures (U2-01: RMSE 1.744 MWh, R2 0.9864 on 2014-15)", "",
              "The paper's exact model and inputs are not in this repository, so this is a comparison of order and ranking, not a reproduction.", "",
              "| tier | model | RMSE 2014-15 | R2 |", "|---|---|---|---|"]
        for tier, t in paper["tiers"].items():
            for name in content["models"]:
                m = t["series"][name]["metrics"][paper["test_label"]]
                L.append(f"| {tier} | {name} | {_f(m['rmse'])} | {_f(m['r2'], 4)} |")
        L.append("")
    L += ["## The 2014 shift (U2-02): mean residual, TEY minus estimate, MWh", "",
          f"Documented position: row {content['drift']['documented_row']} of the 2014 file, +{content['drift']['documented_shift_mwh']} MWh. "
          "The free search is exploratory and carries no interval. No cause is assigned: no maintenance log exists.", "",
          "| design | tier | model | calibration 2013 | 2014 rows before the documented row | 2014 rows from it | 2015 | shift at documented row | free shift: first row after, size |",
          "|---|---|---|---|---|---|---|---|---|"]
    row_no = content["drift"]["documented_row"]
    for design, block in res.items():
        first, last = min(block["years"]["test"]), max(block["years"]["test"])
        for tier, t in block["tiers"].items():
            for name in list(content["models"]) + ["B1"]:
                dr = t["series"][name]["drift"]
                per = dr["periods"]
                cal = next((k for k in per if k.startswith("calibration_")), None)
                keys = [cal, f"{first}_rows_before_{row_no}", f"{first}_rows_from_{row_no}", str(last)]
                cells = [_period(per.get(k)) for k in keys]
                label = f"B1 ({t['b1']['input']} only)" if name == "B1" else name
                L.append(f"| {design} | {tier} | {label} | " + " | ".join(cells) + " | "
                         + _shift(dr.get("documented_row_shift")) + " | " + _free_shift(dr.get("free_mean_shift_exploratory")) + " |")
    L += [""]
    if primary:
        L += ["## Error by operating regime (primary design, RMSE MWh, regimes are terciles of CDP in the fit rows)", "",
              "| tier | model | low CDP | mid CDP | high CDP |", "|---|---|---|---|---|"]
        for tier, t in primary["tiers"].items():
            for name in list(content["models"]) + ["B1"]:
                s = t["series"][name]
                reg = s.get("by_regime")
                if reg is None:
                    continue
                L.append(f"| {tier} | {name} | " + " | ".join(_f(reg[r]["rmse"]) if r in reg else "n/a" for r in ("low_CDP", "mid_CDP", "high_CDP")) + " |")
        L += ["", "## Input envelope and error inside / outside it (primary design)", "",
              "NOT_READY = any input outside its 0.1 to 99.9 percentile range in the fit and calibration rows, or a joint distance above its 99.9th percentile there.", "",
              "| tier | NOT_READY share of test rows | flagged by range | flagged by joint distance only | inputs outside range (share of test rows) | model | RMSE inside | RMSE outside |",
              "|---|---|---|---|---|---|---|---|"]
        for tier, t in primary["tiers"].items():
            env = t["envelope"]
            outside = ", ".join(f"{c} {v:.1%}" for c, v in env["share_outside_range_by_input"].items() if v > 0.005) or "none above 0.5%"
            for i, name in enumerate(content["models"]):
                s = t["series"][name]
                head = (f"| {tier} | {env['not_ready_share'][primary['test_label']]:.1%} | {env['share_flagged_by_range']:.1%} | "
                        f"{env['share_flagged_by_joint_distance_only']:.1%} | {outside} |") if i == 0 else "| | | | | |"
                inside, out = s["rmse_inside_envelope"], s["rmse_outside_envelope"]
                L.append(f"{head} {name} | {_f(inside['rmse']) if inside else 'n/a'} | {_f(out['rmse']) if out else 'n/a'} |")
        L += [""]
    summary = report.get("post_hoc_input_summary_by_year")
    if summary:
        cols = list(next(iter(summary.values())))
        L += ["## Input and TEY level by year (POST-HOC description, not in the declared settings)", "",
              "Mean (standard deviation) of each tag by year, all rows. Added after the first run showed that inputs of tier A2 fall outside the fit-year range.", "",
              "| year | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
        for year, row in summary.items():
            L.append(f"| {year} | " + " | ".join(f"{row[c]['mean']:.2f} ({row[c]['std']:.2f})" for c in cols) + " |")
        L += [""]
    versus = report.get("post_hoc_input_vs_cdp")
    if versus:
        row_no = content["drift"]["documented_row"]
        first, last = min(content["years"]["primary"]["test"]), max(content["years"]["primary"]["test"])
        L += ["## Do the drivers still sit on their relation to CDP? (POST-HOC, not in the declared settings)", "",
              "Each driver of tiers A1 and A2 is regressed on CDP in the fit rows (primary design). The table gives the mean residual by period in standard deviations of the fit residual, "
              "with a 95% circular-block interval. Zero means the driver is where its relation to CDP says it should be. It asks whether the TEY residual shift sits in TEY or in the inputs.", "",
              "| driver | fit residual SD | calibration 2013 | 2014 rows before the documented row | 2014 rows from it | 2015 |", "|---|---|---|---|---|---|"]
        for col, block in versus.items():
            per = block["periods"]
            keys = [next((k for k in per if k.startswith("calibration_")), None), f"{first}_rows_before_{row_no}", f"{first}_rows_from_{row_no}", str(last)]
            L.append(f"| {col} | {block['fit_residual_sd']:.3g} | " + " | ".join(_period(per.get(k)) for k in keys) + " |")
        L += [""]
    amendments = content.get("amendments")
    if amendments:
        L += ["## Amendments after the first run", ""]
        L += [f"- {a['utc']}: {a['what']} {a['why']} {a['effect']}" for a in amendments]
        L += [""]
    L += ["## Limits", "",
          "- Files hold no clock; rows are in file order and about 16% of hours are missing, so blocks of 168 rows are not weeks and gaps cannot be located.",
          "- A period of a few hundred rows holds only two or three blocks, so its interval is crude; a narrow interval there means the residuals are close to constant, not that the mean is known precisely.",
          "- One turbine, one site, five years. Seven duplicate rows are kept.",
          "- The interval is split conformal on one calibration year; it assumes the calibration year resembles the test years, which is the question the drift check asks.",
          "- A2 contains CDP and GTEP, which are strongly tied to TEY by the turbine's own physics. Its accuracy is a consistency check between sensors, not independent evidence of the energy yield.",
          "- Not a forecast, no outage claim, nothing here concerns the 600 MW unit."]
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--merged-repo", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    report = build_report(args.merged_repo, args.protocol)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "unit2_tey_card.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "unit2_tey_card.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
