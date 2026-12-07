"""ETT check of the cooling monitor's healthy thermal model (transformer cooling plan, step 7; protocol in
``config/ett_check_protocol.json``).

Two commands, in order:

* ``fit`` reads year 1 of each ETT hourly file (rows from year 2 on are skipped before their values are parsed), fits
  D2's structure and writes the fit card with the hashes of everything the result depends on.
* ``test`` reads year 2 once: it refuses if the card is missing, if a hashed file changed, or if the report exists. It
  writes the report: the model's error against a seasonal mean, and the frozen CUSUM's warnings.

It tests the healthy model on real measurements, not fault detection: ETT has no fault labels, no cooler status and no
air temperature. The data are CC BY-ND 4.0, so they stay outside git and only numbers are written.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
from scipy import stats
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "config" / "ett_check_protocol.json"
SETTINGS = ROOT / "config" / "simulated_transformer.json"
FROZEN = ROOT / "models" / "simulated_transformer" / "cooling_thresholds.json"
DATA = ROOT / "data" / "external" / "ett"
CARD = ROOT / "models" / "transformer_ett" / "ett_fit.json"
REPORT = ROOT / "reports" / "transformer_ett" / "ett_check.json"
FORMAT = "%Y-%m-%d %H:%M:%S"
YEAR_S = 365.25 * 86400.0
EPISODE_GAP_S = 3600.0
MINUTES_PER_STEP = 60
NOTE = "Healthy thermal model only: ETT has no fault labels, no cooler status and no air temperature, so no warning can be confirmed or ruled out as a fault."


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path: Path = PROTOCOL) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass
class Series:
    """One transformer's hourly rows in a time window: seconds since the epoch, the six loads and the oil."""

    t: np.ndarray
    loads: np.ndarray  # rows x 6
    oil: np.ndarray
    stamps: List[str]


def read(path: Path, start: str, end: str, protocol: Mapping[str, Any]) -> Series:
    """The rows with ``start <= date < end``. Rows outside the window are skipped before any value is parsed, so
    fitting on year 1 never reads year 2's values."""
    lo, hi = datetime.strptime(start, FORMAT), datetime.strptime(end, FORMAT)
    names, oil_name = protocol["data"]["loads"], protocol["data"]["oil"]
    t, loads, oil, stamps = [], [], [], []
    with Path(path).open(newline="", encoding="utf-8") as f:
        rows = csv.reader(f)
        head = next(rows)
        at = {n: head.index(n) for n in [*names, oil_name]}
        for row in rows:
            when = datetime.strptime(row[0], FORMAT)
            if not lo <= when < hi:
                continue
            t.append(when.replace(tzinfo=timezone.utc).timestamp())  # clock time as stated; no daylight-saving shifts
            loads.append([float(row[at[n]]) for n in names])
            oil.append(float(row[at[oil_name]]))
            stamps.append(row[0])
    if not t:
        raise ValueError(f"no rows in {path.name} between {start} and {end}")
    s = Series(np.array(t), np.array(loads), np.array(oil), stamps)
    step = protocol["data"]["step_s"]
    gaps = int(np.sum(np.diff(s.t) != step))
    if gaps:
        raise ValueError(f"{path.name}: {gaps} steps differ from {step} s; the protocol assumes a gap-free hourly series")
    return s


def harmonics(stamps: Sequence[str]) -> np.ndarray:
    """Time of year (365.25-day period) and time of day (24 and 12 h) as sines and cosines, from the clock time."""
    out = np.empty((6, len(stamps)))
    for n, text in enumerate(stamps):
        d = datetime.strptime(text, FORMAT)
        year = 2.0 * math.pi * ((d.timetuple().tm_yday - 1) * 86400.0 + d.hour * 3600.0 + d.minute * 60.0) / YEAR_S
        day = 2.0 * math.pi * (d.hour * 3600.0 + d.minute * 60.0) / 86400.0
        out[:, n] = (math.sin(year), math.cos(year), math.sin(day), math.cos(day), math.sin(2 * day), math.cos(2 * day))
    return out


def expected(p: Sequence[float], s: Series, h: np.ndarray, step_s: float) -> np.ndarray:
    """D2 with x = 1: steady = level + sum b_i load_i^2 + air stand-in; a first-order lag from the measured start."""
    tau_h, level, b, a = p[0], p[1], np.asarray(p[2:8]), np.asarray(p[8:14])
    steady = level + (s.loads ** 2) @ b + a @ h
    decay = math.exp(-step_s / (tau_h * 3600.0))
    out, th = np.empty_like(steady), float(s.oil[0])
    out[0] = th
    for n in range(1, len(steady)):
        th = steady[n] + (th - steady[n]) * decay
        out[n] = th
    return out


def fit_one(s: Series, protocol: Mapping[str, Any], floor: float) -> Dict[str, Any]:
    h = harmonics(s.stamps)
    step = protocol["data"]["step_s"]
    bounds = protocol["model"]["bounds"]
    lo = [bounds["tau_h"][0], -np.inf] + [0.0] * 6 + [-np.inf] * 6
    hi = [bounds["tau_h"][1], np.inf] + [np.inf] * 6 + [np.inf] * 6
    x0 = [protocol["model"]["start"]["tau_h"], float(np.mean(s.oil))] + [0.0] * 12
    r = least_squares(lambda p: (s.oil - expected(p, s, h, step))[1:], x0=x0, bounds=(lo, hi))
    names = protocol["model"]["parameters"]
    res = r.fun
    sigma = max(floor, float(np.std(res, ddof=len(names))))
    return {"parameters": dict(zip(names, (float(v) for v in r.x))), "sigma": sigma, "hours": int(len(s.oil)),
            "year1": errors(-res), "converged": bool(r.success), "message": str(r.message)}


def errors(e: np.ndarray) -> Dict[str, float]:
    """Mean absolute, root mean square and mean error of ``predicted - measured``."""
    return {"mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e * e))), "bias": float(np.mean(e))}


def seasonal(s: Series) -> np.ndarray:
    """Year-1 mean oil by calendar month and hour of day (12 x 24); NaN for an empty cell."""
    total, count = np.zeros((12, 24)), np.zeros((12, 24))
    for text, oil in zip(s.stamps, s.oil.tolist()):
        d = datetime.strptime(text, FORMAT)
        total[d.month - 1, d.hour] += oil
        count[d.month - 1, d.hour] += 1
    with np.errstate(invalid="ignore", divide="ignore"):
        return total / count


def seasonal_at(table: np.ndarray, stamps: Sequence[str]) -> np.ndarray:
    return np.array([table[d.month - 1, d.hour] for d in (datetime.strptime(x, FORMAT) for x in stamps)])


def cusum(z: np.ndarray, k: float, h: float, cap: float, minutes: int = MINUTES_PER_STEP) -> np.ndarray:
    """The monitor's one-sided CUSUM with each step counted as ``minutes`` identical 1-minute records."""
    out, s, top = np.zeros(len(z), dtype=bool), 0.0, cap * h
    for n, v in enumerate(z.tolist()):
        s = min(top, max(0.0, s + minutes * (v - k)))
        out[n] = s > h
    return out


def episodes(on: np.ndarray, t: np.ndarray, z: np.ndarray, stamps: Sequence[str]) -> List[Dict[str, Any]]:
    """The study's rule: an alarm hour more than an hour after the previous alarm hour begins a new episode."""
    out: List[Dict[str, Any]] = []
    last = -math.inf
    for n in np.flatnonzero(on).tolist():
        if t[n] - last > EPISODE_GAP_S:
            out.append({"start": stamps[n], "last": stamps[n], "hours": 0, "max_z": -math.inf, "month": stamps[n][:7]})
        e = out[-1]
        e["last"], e["hours"], e["max_z"] = stamps[n], e["hours"] + 1, max(e["max_z"], float(z[n]))
        last = t[n]
    return out


def upper95(count: int, days: float) -> float:
    """One-sided 95 % Poisson upper bound on a rate per day (as in the study)."""
    return float(stats.chi2.ppf(0.95, 2 * (count + 1)) / 2.0 / days)


def hashed(protocol_path: Path, data_dir: Path, protocol: Mapping[str, Any]) -> Dict[str, str]:
    out = {"protocol": sha256(protocol_path), "scripts/transformer_ett/ett_check.py": sha256(Path(__file__)),
           "config/simulated_transformer.json": sha256(SETTINGS), "models/simulated_transformer/cooling_thresholds.json": sha256(FROZEN)}
    for name, f in protocol["data"]["files"].items():
        out[f"data/{f['file']}"] = sha256(Path(data_dir) / f["file"])
    return out


def check_files(data_dir: Path, protocol: Mapping[str, Any]) -> None:
    for name, f in protocol["data"]["files"].items():
        got = sha256(Path(data_dir) / f["file"])
        if got != f["sha256"]:
            raise ValueError(f"{f['file']} is not the declared file (sha256 {got[:12]}..., declared {f['sha256'][:12]}...)")


def fit(protocol_path: Path = PROTOCOL, data_dir: Path = DATA, card: Path = CARD) -> Dict[str, Any]:
    protocol = load(protocol_path)
    check_files(data_dir, protocol)
    floor = json.loads(SETTINGS.read_text(encoding="utf-8"))["monitor"]["sigma_floor_k"]
    y1 = protocol["split"]["year1"]
    out = {"note": NOTE, "hashes": hashed(protocol_path, data_dir, protocol), "transformers": {}}
    for name, f in protocol["data"]["files"].items():
        s = read(Path(data_dir) / f["file"], *y1, protocol)
        out["transformers"][name] = {**fit_one(s, protocol, floor), "seasonal": seasonal(s).tolist()}
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return out


def test(protocol_path: Path = PROTOCOL, data_dir: Path = DATA, card: Path = CARD, report: Path = REPORT) -> Dict[str, Any]:
    if Path(report).exists():
        raise RuntimeError(f"{report} exists: year 2 has been read once already")
    if not Path(card).exists():
        raise RuntimeError("no fit card: run fit first")
    fitted = json.loads(Path(card).read_text(encoding="utf-8"))
    protocol = load(protocol_path)
    now = hashed(protocol_path, data_dir, protocol)
    changed = [k for k, v in fitted["hashes"].items() if now.get(k) != v]
    if changed:
        raise RuntimeError(f"changed since the fit: {', '.join(changed)}")
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))["monitor"]
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))["chosen"]
    k, h, cap = settings["cusum_k"], frozen["cusum_h"], settings["cusum_cap"]
    step = protocol["data"]["step_s"]
    out = {"note": NOTE, "data_mode": "REAL_ETT", "licence": protocol["data"]["licence"], "citation": protocol["data"]["citation"],
           "hashes": fitted["hashes"], "cusum": {"k": k, "h": h, "cap": cap, "minutes_per_hour": MINUTES_PER_STEP},
           "study_rule1_limit_per_day": 1.0 / 30.0, "transformers": {}}
    for name, f in protocol["data"]["files"].items():
        fit_ = fitted["transformers"][name]
        s = read(Path(data_dir) / f["file"], *protocol["split"]["year2"], protocol)
        p = [fit_["parameters"][n] for n in protocol["model"]["parameters"]]
        model = expected(p, s, harmonics(s.stamps), step)
        base = seasonal_at(np.array(fit_["seasonal"], dtype=float), s.stamps)
        scored = slice(1, None)  # the first hour is the model's start value
        m, b = errors((model - s.oil)[scored]), errors((base - s.oil)[scored])
        z = (s.oil - model) / fit_["sigma"]
        z[0] = 0.0
        on = cusum(z, k, h, cap)
        eps = episodes(on, s.t, z, s.stamps)
        days = len(s.oil) * step / 86400.0
        out["transformers"][name] = {
            "hours": int(len(s.oil)), "first": s.stamps[0], "last": s.stamps[-1], "sigma": fit_["sigma"],
            "m1": {"model": m, "seasonal": b, "rmse_skill": 1.0 - m["rmse"] / b["rmse"], "carries_over": m["rmse"] < b["rmse"]},
            "m2": {"alarm_hours": int(on.sum()), "episodes": len(eps), "days": days, "per_day": len(eps) / days,
                   "upper95_per_day": upper95(len(eps), days), "list": eps},
        }
    report = Path(report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    report.with_suffix(".md").write_text(markdown(out), encoding="utf-8")
    return out


def markdown(r: Mapping[str, Any]) -> str:
    lines = ["# ETT check of the cooling monitor's healthy thermal model", "", r["note"], "",
             f"Data: ETDataset hourly files, {r['licence']} {r['citation']}", "",
             "## Measure 1: year-2 error of the expected top oil", "",
             "| Transformer | Model MAE | Model RMSE | Model bias | Seasonal MAE | Seasonal RMSE | RMSE skill | Carries over |", "|---|---|---|---|---|---|---|---|"]
    for name, t in r["transformers"].items():
        m, b = t["m1"]["model"], t["m1"]["seasonal"]
        lines.append(f"| {name} | {m['mae']:.2f} | {m['rmse']:.2f} | {m['bias']:+.2f} | {b['mae']:.2f} | {b['rmse']:.2f} | {t['m1']['rmse_skill']:+.3f} | {'yes' if t['m1']['carries_over'] else 'no'} |")
    c = r["cusum"]
    lines += ["", "## Measure 2: frozen CUSUM warnings on year 2", "",
              f"k = {c['k']}, h = {c['h']}, cap = {c['cap']} x h; each hour counts as {c['minutes_per_hour']} one-minute records. "
              "With no fault labels the rate is an upper bound on false alarms, not a false-alarm rate. "
              f"The study's rule-1 limit, 1 per 30 days ({r['study_rule1_limit_per_day']:.4f} per day), is shown for scale only.", "",
              "| Transformer | Sigma | Alarm hours | Episodes | Days | Per day | 95 % upper bound per day |", "|---|---|---|---|---|---|---|"]
    for name, t in r["transformers"].items():
        e = t["m2"]
        lines.append(f"| {name} | {t['sigma']:.2f} | {e['alarm_hours']} | {e['episodes']} | {e['days']:.1f} | {e['per_day']:.4f} | {e['upper95_per_day']:.4f} |")
    for name, t in r["transformers"].items():
        lines += ["", f"### {name} episodes", ""]
        if not t["m2"]["list"]:
            lines.append("None.")
            continue
        lines += ["| Start | Last alarm hour | Alarm hours | Largest z |", "|---|---|---|---|"]
        lines += [f"| {e['start']} | {e['last']} | {e['hours']} | {e['max_z']:.2f} |" for e in t["m2"]["list"]]
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("fit", "test"))
    parser.add_argument("--data-dir", type=Path, default=DATA)
    a = parser.parse_args(argv)
    out = fit(data_dir=a.data_dir) if a.command == "fit" else test(data_dir=a.data_dir)
    for name, t in out["transformers"].items():
        if a.command == "fit":
            print(name, {k: round(v, 4) for k, v in t["parameters"].items()}, "sigma", round(t["sigma"], 3), "year-1", t["year1"])
        else:
            print(name, "m1", t["m1"], "m2", {k: v for k, v in t["m2"].items() if k != "list"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
