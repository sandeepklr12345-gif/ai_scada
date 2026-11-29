"""Unit 1 (600 MW) exploratory virtual sensors, scored against declared settings.

    python -m scripts.virtual_sensors.unit1_sensor_eval [--xlsx FILE] [--protocol FILE] [--out DIR]

Three sensors, each estimating one tag from other tags at the same instant: generator power from the
steam side, flue gas oxygen from load and fuel, and the A-side air preheater outlet flue gas temperature
from load and air temperatures. Every setting comes from ``config/unit1_sensor_protocol.json`` (tiers of
inputs, a chronological fit / calibration / test split with gaps, two models, two baselines, a conformal
interval, an input envelope, a bootstrap and the pass rule). Nothing here chooses a setting.

The estimate is DERIVED. It is a consistency check on the target tag, never a forecast and never a
diagnosis. The week holds no fault labels, so nothing here is a fault-detection result, and one week
cannot support seasonal or degradation claims. The statistics are those of ``tey_eval`` (Unit 2), reused.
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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.virtual_sensors.tey_eval import (  # noqa: E402
    Envelope,
    _clean,
    _pct,
    best_single_input,
    block_means,
    block_starts,
    conformal_halfwidth,
    error_metrics,
    make_model,
    sha256_file,
)

PROTOCOL_PATH = PROJECT_ROOT / "config" / "unit1_sensor_protocol.json"
DEFAULT_XLSX = PROJECT_ROOT / "data" / "raw" / "600mw" / "600 MW unit one-week operating data.xlsx"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "virtual_sensors"
SCOPE = ("Unit 1, the 600 MW coal-fired unit (one week of data): exploratory virtual sensors, each tag estimated from "
         "other tags at the same instant. DERIVED, a consistency check on the target tag, not a forecast and not a diagnosis.")
MILLS = [f"mill{i}{side}" for i in range(1, 7) for side in "ab"]
LABELS = ("test", "first_half", "second_half")


# --------------------------------------------------------------------------
# protocol and data
# --------------------------------------------------------------------------

def validate_protocol(p: dict) -> None:
    names = {spec["name"] for key, spec in p["columns"].items() if key != "note"} | set(p["derived_columns"])
    names.discard(None)
    groups = {k: v for k, v in p["forbidden_inputs"].items() if k != "note"}
    for sensor, cfg in p["sensors"].items():
        forbidden = {n for g in cfg["forbidden"] for n in groups[g]}
        if cfg["target"] not in forbidden or cfg["target"] not in names:
            raise ValueError(f"{sensor}: the target must be a known tag and listed as forbidden")
        tiers = list(cfg["tiers"].values())
        for tier, cols in cfg["tiers"].items():
            if not set(cols) <= names:
                raise ValueError(f"{sensor} {tier}: unknown input {sorted(set(cols) - names)}")
            if forbidden & set(cols):
                raise ValueError(f"{sensor} {tier} uses a forbidden input: {sorted(forbidden & set(cols))}")
            if len(set(cols)) != len(cols):
                raise ValueError(f"{sensor} {tier} repeats an input")
        for small, large in zip(tiers, tiers[1:]):
            if not set(small) <= set(large):
                raise ValueError(f"{sensor}: each tier must contain every input of the one before")
    s = p["split"]
    if not 0 < s["fit_fraction"] + s["calibration_fraction"] < 1:
        raise ValueError("fit and calibration fractions must leave rows for the test block")


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        protocol = json.load(handle)
    validate_protocol(protocol)
    return protocol


def add_derived(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["coal_total"] = out[MILLS].sum(axis=1)
    out["o2_mean"] = (out["o2_a"] + out["o2_b"]) / 2.0
    return out


def load_unit1(xlsx: Path, protocol: dict) -> Tuple[pd.DataFrame, dict]:
    digest = sha256_file(xlsx)
    if digest != protocol["card"]["workbook_sha256"]:
        raise ValueError("the workbook differs from the hash in the protocol")
    raw = pd.read_excel(xlsx)
    cols: Dict[str, np.ndarray] = {}
    for pos, spec in protocol["columns"].items():
        if pos == "note":
            continue
        header = str(raw.columns[int(pos)]).split("\n")[0].strip()
        if not header.startswith(spec["starts"]):
            raise ValueError(f"column {pos} is '{header}', expected '{spec['starts']}'")
        cols[spec["name"]] = raw.iloc[:, int(pos)].to_numpy(float)
    data = add_derived(pd.DataFrame(cols))
    if data.isna().any().any():
        raise ValueError("missing values in the used columns")
    return data, {"file": xlsx.name, "sha256": digest, "rows": int(len(data))}


def split_blocks(n: int, split: dict) -> Dict[str, slice]:
    n_fit = math.floor(split["fit_fraction"] * n)
    cal_start = n_fit + split["gap_rows"]
    cal_end = cal_start + math.floor(split["calibration_fraction"] * n)
    test_start = cal_end + split["gap_rows"]
    if test_start >= n - 1:
        raise ValueError("the split leaves no test rows")
    first = math.ceil((n - test_start) / 2)
    return {"fit": slice(0, n_fit), "calibration": slice(cal_start, cal_end), "test": slice(test_start, n),
            "first_half": slice(test_start, test_start + first), "second_half": slice(test_start + first, n)}


# --------------------------------------------------------------------------
# one sensor
# --------------------------------------------------------------------------

def _ratio(means: np.ndarray, num: int, den: int, point_num: float, point_den: float) -> dict:
    return {"point": point_num / point_den, "ci95": _pct(np.sqrt(means[:, num] / means[:, den]))}


def run_sensor(name: str, cfg: dict, data: pd.DataFrame, protocol: dict, blocks: Dict[str, slice],
               rng: np.random.Generator, log=print) -> dict:
    target, boot, interval, env_cfg = cfg["target"], protocol["bootstrap"], protocol["interval"], protocol["envelope"]
    fit, cal, test = (data.iloc[blocks[k]] for k in ("fit", "calibration", "test"))
    y_fit, y_cal, y_test = (d[target].to_numpy(float) for d in (fit, cal, test))
    in_test = {lab: np.zeros(len(test), bool) for lab in LABELS}
    in_test["test"][:] = True
    first_n = blocks["first_half"].stop - blocks["first_half"].start
    in_test["first_half"][:first_n] = True
    in_test["second_half"][first_n:] = True
    starts = {lab: block_starts(int(m.sum()), boot["block_rows"], boot["n_boot"], rng) for lab, m in in_test.items()}
    cut = np.percentile(fit[protocol["regime"]["variable"]], [100 / 3, 200 / 3])
    regime = np.digitize(test[protocol["regime"]["variable"]].to_numpy(), cut)
    out = {"title": cfg["title"], "target": target, "n_fit": int(len(fit)), "n_calibration": int(len(cal)),
           "n_test": int(len(test)), "regime_cuts": [float(c) for c in cut], "tiers": {}}
    for tier, cols in cfg["tiers"].items():
        x_fit, x_cal, x_test = (d[cols].to_numpy(float) for d in (fit, cal, test))
        column, slope, intercept = best_single_input(fit[cols], y_fit)
        pred_test = {"B0": np.full(len(test), y_fit.mean()), "B1": slope * test[column].to_numpy(float) + intercept}
        pred_cal = {"B0": np.full(len(cal), y_fit.mean()), "B1": slope * cal[column].to_numpy(float) + intercept}
        for model_name, model_cfg in protocol["models"].items():
            model = make_model(model_name, model_cfg).fit(x_fit, y_fit)
            pred_test[model_name], pred_cal[model_name] = model.predict(x_test), model.predict(x_cal)
        names = list(pred_test)
        index = {n: i for i, n in enumerate(names)}
        err = {n: y_test - p for n, p in pred_test.items()}
        e2 = np.vstack([err[n] ** 2 for n in names])
        metrics = {n: {lab: error_metrics(y_test[m], pred_test[n][m]) for lab, m in in_test.items()} for n in names}
        means = {lab: block_means(e2[:, m], *starts[lab]) for lab, m in in_test.items()}
        envelope = Envelope(np.vstack([x_fit, x_cal]), env_cfg["input_percentiles"], env_cfg["mahalanobis_percentile"])
        flagged, outside = envelope.not_ready(x_test), envelope.outside_range(x_test)
        tier_out = {"inputs": cols, "b1": {"input": column, "slope": slope, "intercept": intercept},
                    "envelope": {"not_ready_share": {lab: float(flagged[m].mean()) for lab, m in in_test.items()},
                                 "share_outside_range_by_input": {c: float(outside[:, i].mean()) for i, c in enumerate(cols)},
                                 "share_flagged_by_range": float(outside.any(axis=1).mean()),
                                 "share_flagged_by_joint_distance_only": float((flagged & ~outside.any(axis=1)).mean())},
                    "series": {}}
        for n in names:
            series = {"metrics": metrics[n]}
            if n in protocol["models"]:
                series["ratio_vs_B1"] = {lab: _ratio(means[lab], index[n], index["B1"], metrics[n][lab]["rmse"],
                                                     metrics["B1"][lab]["rmse"]) for lab in LABELS}
                series["ratio_vs_B0"] = {lab: _ratio(means[lab], index[n], index["B0"], metrics[n][lab]["rmse"],
                                                     metrics["B0"][lab]["rmse"]) for lab in LABELS}
                series["rmse_inside_envelope"] = error_metrics(y_test[~flagged], pred_test[n][~flagged]) if (~flagged).any() else None
                series["rmse_outside_envelope"] = error_metrics(y_test[flagged], pred_test[n][flagged]) if flagged.any() else None
                series["by_regime"] = {r: error_metrics(y_test[regime == i], pred_test[n][regime == i])
                                       for i, r in enumerate(("low", "mid", "high")) if (regime == i).any()}
                half = conformal_halfwidth(np.abs(y_cal - pred_cal[n]), interval["nominal"])
                hit = (np.abs(err[n]) <= half).astype(float)
                cover = {lab: {"point": float(hit[m].mean()), "ci95": _pct(block_means(hit[None, m], *starts[lab])[:, 0])}
                         for lab, m in in_test.items()}
                low, high = interval["acceptable_coverage"]
                s1 = all(series["ratio_vs_B1"][h]["ci95"][1] < 1.0 for h in ("first_half", "second_half"))
                s2 = low <= cover["test"]["point"] <= high
                series["interval"] = {"half_width": half, "nominal": interval["nominal"], "coverage": cover}
                series["criteria"] = {"S1_accuracy": bool(s1), "S2_interval": bool(s2), "passes": bool(s1 and s2)}
            tier_out["series"][n] = series
        out["tiers"][tier] = tier_out
        log(f"  [{name}] {tier}: " + ", ".join(f"{n} {metrics[n]['test']['rmse']:.3f}" for n in names))
    return out


def summarise(results: dict, protocol: dict) -> dict:
    rows = [(s, t, m, r["criteria"]) for s, sr in results.items() for t, tr in sr["tiers"].items()
            for m, r in tr["series"].items() if m in protocol["models"]]
    return {"candidates": len(rows), "passes": [f"{s}/{t}/{m}" for s, t, m, c in rows if c["passes"]],
            "S1_only": [f"{s}/{t}/{m}" for s, t, m, c in rows if c["S1_accuracy"] and not c["S2_interval"]],
            "S2_only": [f"{s}/{t}/{m}" for s, t, m, c in rows if c["S2_interval"] and not c["S1_accuracy"]],
            "neither": [f"{s}/{t}/{m}" for s, t, m, c in rows if not c["S1_accuracy"] and not c["S2_interval"]]}


def _git(*args: str) -> Optional[str]:
    try:
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def build_report(xlsx: Path = DEFAULT_XLSX, protocol_path: Path = PROTOCOL_PATH, log=print) -> dict:
    protocol = load_protocol(protocol_path)
    data, identity = load_unit1(xlsx, protocol)
    blocks = split_blocks(len(data), protocol["split"])
    rng = np.random.default_rng(protocol["bootstrap"]["seed"])
    created = datetime.now(timezone.utc)
    module_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    results = {name: run_sensor(name, cfg, data, protocol, blocks, rng, log) for name, cfg in protocol["sensors"].items()}
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(), "scope": SCOPE, "origin": "DERIVED",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "data": {**identity, "blocks": {k: [v.start, v.stop] for k, v in blocks.items()}},
        "results": results, "summary": summarise(results, protocol),
    }
    return _clean(report)


# --------------------------------------------------------------------------
# text report
# --------------------------------------------------------------------------

def _f(x: Optional[float], nd: int = 3) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def _ci(ci: Optional[List[float]], nd: int = 2) -> str:
    return "" if not ci else f"[{ci[0]:.{nd}f}, {ci[1]:.{nd}f}]"


def _verdict(c: dict) -> str:
    if c["passes"]:
        return "**passes**"
    return "rejected (" + ", ".join(k.split("_")[0] for k in ("S1_accuracy", "S2_interval") if not c[k]) + ")"


def render_markdown(report: dict) -> str:
    proto, summary = report["protocol"], report["summary"]
    blocks = report["data"]["blocks"]
    L = ["# Unit 1 exploratory virtual sensors", "",
         f"Run `{report['run_id']}` on {report['created_utc'][:19]}Z. Settings `{proto['file']}` (sha256 `{proto['sha256'][:12]}...`, "
         f"declared {proto['declared_utc'][:19]}Z). Code `{(report['code']['git_head'] or 'unknown')}`.", "",
         f"**Scope.** {report['scope']}", "",
         f"Rows in file order: fit {blocks['fit'][0]}-{blocks['fit'][1]}, calibration {blocks['calibration'][0]}-{blocks['calibration'][1]}, "
         f"test {blocks['test'][0]}-{blocks['test'][1]} (two hours of gap before calibration and before test). One week of data.", "",
         f"## Result: {len(summary['passes'])} of {summary['candidates']} candidates pass", ""]
    L += ["Passing: " + (", ".join(summary["passes"]) or "none") + ".",
          f"Accuracy only: {len(summary['S1_only'])}. Interval only: {len(summary['S2_only'])}. Neither: {len(summary['neither'])}.", "",
          "S1: upper 95% bound of RMSE(model)/RMSE(B1) below 1 in both halves of the test block. S2: coverage of the 90% interval in [0.85, 0.95]. "
          "B1 is the straight line on the tier's best single input. Eighteen candidates, none selected, no correction for multiplicity.", ""]
    for name, sr in report["results"].items():
        L += [f"## {sr['title']}", "", f"Target `{sr['target']}`; fit {sr['n_fit']}, calibration {sr['n_calibration']}, test {sr['n_test']} rows.", "",
              "| Tier | Model | RMSE (test) | R2 | RMSE/B1 first half | RMSE/B1 second half | 90% interval coverage | NOT_READY | Verdict |",
              "|---|---|---|---|---|---|---|---|---|"]
        for tier, tr in sr["tiers"].items():
            b0, b1 = tr["series"]["B0"]["metrics"]["test"], tr["series"]["B1"]["metrics"]["test"]
            L.append(f"| {tier} | B0 mean | {_f(b0['rmse'])} | {_f(b0['r2'])} | | | | | |")
            L.append(f"| {tier} | B1 line on `{tr['b1']['input']}` | {_f(b1['rmse'])} | {_f(b1['r2'])} | | | | | |")
            for m, s in tr["series"].items():
                if "criteria" not in s:
                    continue
                r1, r2 = s["ratio_vs_B1"]["first_half"], s["ratio_vs_B1"]["second_half"]
                cov = s["interval"]["coverage"]["test"]
                L.append(f"| {tier} | {m} | {_f(s['metrics']['test']['rmse'])} | {_f(s['metrics']['test']['r2'])} | "
                         f"{_f(r1['point'], 2)} {_ci(r1['ci95'])} | {_f(r2['point'], 2)} {_ci(r2['ci95'])} | "
                         f"{cov['point']:.1%} {_ci(cov['ci95'])} | {tr['envelope']['not_ready_share']['test']:.1%} | {_verdict(s['criteria'])} |")
        L.append("")
    L += ["## Reading this", "",
          "- An estimate that passes would still be a consistency check between tags at the same instant, not independent evidence about the target and not a forecast.",
          "- Power from the steam side: the generator output and the steam flows are two views of one process, so a good fit says the tags agree, not that either is right.",
          "- The week holds no fault labels. Nothing here detects a fault, and one week cannot show seasonal change or slow degradation.",
          "- NOT_READY is the share of test rows outside the input range or joint distance learned on the fit and calibration rows; an estimate is not shown for them."]
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    report = build_report(args.xlsx, args.protocol)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "unit1_sensor_card.json").write_text(json.dumps(report, indent=2), encoding="utf-8", newline="\n")
    (args.out / "unit1_sensor_card.md").write_text(render_markdown(report), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
