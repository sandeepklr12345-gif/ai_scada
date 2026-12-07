"""The transformer cooling study (plan section 7, ``config/transformer_cooling_protocol.json``).

    python -X utf8 -m scripts.simulator.transformer_study tune   # tuning runs only; freezes the thresholds
    python -X utf8 -m scripts.simulator.transformer_study test   # the test runs, once, after the freeze

Each run is made from its key (``transformer_runs.py``), watched by a monitor that learns from the run's own first 14
days (``transformer_monitor.py``), and scored against the run's truth. The monitor makes one pass per run with its
thresholds out of reach; ``replay`` then gives its detectors at any threshold, so tuning tries a grid without running
the monitor again. Only per-run results and a hash of each run's records are kept.

It shows how well the monitor reads this simulator, not a real transformer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy import stats

from scripts.simulator import transformer as X
from scripts.simulator import transformer_monitor as M
from scripts.simulator import transformer_runs as R

ROOT = R.ROOT
FROZEN = ROOT / "models" / "simulated_transformer" / "cooling_thresholds.json"
REPORT = ROOT / "reports" / "simulated_transformer" / "cooling_study.json"
NOTE = M.NOTE
SCORED = ("D0", "D0_lowered", "D1", "D2", "sensor")
EPISODE_GAP_S = 3600.0
CODE = [Path(X.__file__), Path(M.__file__), Path(R.__file__), Path(__file__), X.SETTINGS]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def hashes(protocol_path: Path) -> Dict[str, str]:
    return {"protocol": sha256(protocol_path), **{p.relative_to(ROOT).as_posix(): sha256(p) for p in CODE}}


# ---- grids

def grids(protocol: Mapping[str, Any]) -> Dict[str, List[float]]:
    return {"d2": [float(round(100 * 1.2 ** i)) for i in range(51)],
            "sensor": [round(10 * 1.2 ** i, 1) for i in range(41)],
            "lowered_k": [0.5 * i for i in range(81)]}


def base_settings(protocol: Mapping[str, Any]) -> Dict[str, float]:
    m = protocol["monitor"]
    return {"cusum_k": m["cusum_k"], "sensor_k": m["sensor_k"], "cusum_cap": m["cusum_cap"]}


# ---- one run

class Observed:
    """One run watched once, with the monitor's thresholds out of reach."""

    def __init__(self, s: R.Spec, protocol: Mapping[str, Any]) -> None:
        records, self.truth = R.make(s, protocol)
        self.spec, self.digest = s, R.digest(records)
        cfg = X.load_settings()
        cfg["monitor"] = {**cfg["monitor"], "cusum_h": math.inf, "sensor_h": math.inf,
                          "lowered_top_oil_c": math.inf, "lowered_winding_c": math.inf}
        monitor = M.Monitor(None, cfg)
        views = [monitor.update(r) for r in records]
        self.tr = M.trace(views)
        self.expected = np.array([np.nan if v["expected_top_oil_c"] is None else v["expected_top_oil_c"] for v in views])
        self.loading = np.array([np.nan if v["loading_pct"] is None else v["loading_pct"] for v in views])
        del views
        self.model = monitor.model
        self.plate = monitor.plate
        self.t = self.truth.t
        learn_end = protocol["runs"]["learn_days"] * R.DAY_S
        self.monitored = self.tr["usable"] & ~self.tr["learning"] & (self.t > learn_end)
        end = s.fault_start_s if s.fault_start_s is not None else math.inf
        self.healthy = self.monitored & (self.t <= end)
        self.healthy_days = float(self.healthy.sum()) / 1440.0
        self.oil, self.winding = self.tr["oil"], self.tr["winding"]
        self.z, self.zg = self.tr["z"], self.tr["zg"]
        self.zg_neg = [None if v is None else -v for v in self.zg]

    def episodes(self, on: np.ndarray) -> np.ndarray:
        """Start times of alarm episodes: on, and not on in the previous hour."""
        times = self.t[on]
        if times.size == 0:
            return times
        keep = np.ones(times.size, dtype=bool)
        keep[1:] = np.diff(times) > EPISODE_GAP_S
        return times[keep]

    def score(self, on: np.ndarray) -> Tuple[int, Optional[float]]:
        """False alarms (episodes beginning in healthy monitored minutes) and the detection time (the first episode at
        or after the fault start), for one detector's minute-by-minute state."""
        starts = self.episodes(on)
        index = np.searchsorted(self.t, starts)
        false = int(self.healthy[index].sum()) if starts.size else 0
        detect = None
        if self.spec.fault_start_s is not None:
            after = starts[starts > self.spec.fault_start_s]
            detect = float(after[0]) if after.size else None
        return false, detect

    def lowered(self, k: float) -> np.ndarray:
        return (self.oil > self.plate.alarm_top_oil_c - k) | (self.winding > self.plate.alarm_winding_c - k)

    def d2(self, h: float, settings: Mapping[str, float]) -> np.ndarray:
        return M.cusum_on(self.z, settings["cusum_k"], h, settings["cusum_cap"])

    def sensor(self, h: float, settings: Mapping[str, float]) -> np.ndarray:
        k, cap = settings["sensor_k"], settings["cusum_cap"]
        return M.cusum_on(self.zg, k, h, cap) | M.cusum_on(self.zg_neg, k, h, cap)

    def aged_between(self, start: float, end: Optional[float]) -> float:
        a = self.truth.aged_hours
        i0 = int(np.searchsorted(self.t, start, side="right"))
        i1 = int(np.searchsorted(self.t, end)) if end is not None else len(a) - 1
        return float(a[min(i1, len(a) - 1)] - a[max(i0 - 1, 0)])


# ---- tuning

def tune_one(args: Tuple[R.Spec, Mapping[str, Any]]) -> Dict[str, Any]:
    s, protocol = args
    o = Observed(s, protocol)
    g, settings = grids(protocol), base_settings(protocol)
    return {"key": s.key, "fault": s.fault, "level": s.level, "digest": o.digest, "healthy_days": o.healthy_days,
            "fault_start_s": s.fault_start_s,
            "d2": [o.score(o.d2(h, settings)) for h in g["d2"]],
            "sensor": [o.score(o.sensor(h, settings)) for h in g["sensor"]],
            "lowered": [o.score(o.lowered(k)) for k in g["lowered_k"]],
            "model": o.model.to_dict()}


def choose(rows: Sequence[Mapping[str, Any]], protocol: Mapping[str, Any]) -> Dict[str, Any]:
    g = grids(protocol)
    days = sum(r["healthy_days"] for r in rows)

    def rate(name: str, i: int) -> float:
        return sum(r[name][i][0] for r in rows) / days

    def smallest(name: str, values: List[float]) -> Tuple[float, int]:
        for i, v in enumerate(values):
            if rate(name, i) <= 1.0 / 60.0:
                return v, i
        raise SystemExit(f"no {name} threshold in the grid meets the rule")

    d2_h, d2_i = smallest("d2", g["d2"])
    sensor_h, sensor_i = smallest("sensor", g["sensor"])
    d2_rate = rate("d2", d2_i)
    fits = [i for i in range(len(g["lowered_k"])) if rate("lowered", i) <= d2_rate]
    lowered_i = max(fits) if fits else 0
    plate = M.Nameplate.of(X.load_settings())
    k = g["lowered_k"][lowered_i]
    return {"healthy_days": days, "cusum_h": d2_h, "sensor_h": sensor_h, "lowered_k": k,
            "lowered_top_oil_c": plate.alarm_top_oil_c - k, "lowered_winding_c": plate.alarm_winding_c - k,
            "false_alarms": {"D2": sum(r["d2"][d2_i][0] for r in rows), "sensor": sum(r["sensor"][sensor_i][0] for r in rows),
                             "D0_lowered": sum(r["lowered"][lowered_i][0] for r in rows)},
            "index": {"d2": d2_i, "sensor": sensor_i, "lowered": lowered_i}}


def tune(protocol_path: Path = R.PROTOCOL, frozen: Path = FROZEN, processes: Optional[int] = None) -> Dict[str, Any]:
    protocol = R.load_protocol(protocol_path)
    if frozen.exists():
        raise SystemExit(f"{frozen} exists: the thresholds are frozen")
    rows = run_all(tune_one, [(s, protocol) for s in R.specs(protocol, "tuning")], processes)
    chosen = choose(rows, protocol)
    tuning_detect = {}
    for name, idx in (("D2", chosen["index"]["d2"]), ("D0_lowered", chosen["index"]["lowered"]), ("sensor", chosen["index"]["sensor"])):
        source = {"D2": "d2", "D0_lowered": "lowered", "sensor": "sensor"}[name]
        per = {}
        for fault, level in R.kinds(protocol):
            group = [r for r in rows if r["fault"] == fault and r["level"] == level]
            per[f"{fault} {level:g}"] = sum(r[source][idx][1] is not None for r in group) / len(group)
        tuning_detect[name] = per
    card = {"data_mode": "SIMULATED_TRANSFORMER", "note": NOTE, "hashes": hashes(protocol_path), "chosen": chosen,
            "tuning_detection_rate": tuning_detect,
            "runs": [{k: r[k] for k in ("key", "fault", "level", "digest", "healthy_days")} for r in rows],
            "python": platform.python_version(), "numpy": np.__version__}
    frozen.parent.mkdir(parents=True, exist_ok=True)
    frozen.write_text(json.dumps(card, indent=1) + "\n", encoding="utf-8")
    return card


def run_all(fn, jobs: Sequence[Any], processes: Optional[int]) -> List[Dict[str, Any]]:
    processes = processes if processes is not None else max(1, (os.cpu_count() or 2) - 1)
    if processes == 1:
        return [fn(j) for j in jobs]
    with Pool(processes) as pool:
        return list(pool.imap(fn, jobs, chunksize=1))


# ---- test

def settings_of(card: Mapping[str, Any], protocol: Mapping[str, Any]) -> Dict[str, float]:
    c = card["chosen"]
    return {**base_settings(protocol), "cusum_h": c["cusum_h"], "sensor_h": c["sensor_h"],
            "lowered_top_oil_c": c["lowered_top_oil_c"], "lowered_winding_c": c["lowered_winding_c"]}


def test_one(args: Tuple[R.Spec, Mapping[str, Any], Mapping[str, float]]) -> Dict[str, Any]:
    s, protocol, settings = args
    o = Observed(s, protocol)
    on = M.replay(o.tr, settings, o.plate)
    row: Dict[str, Any] = {"key": s.key, "fault": s.fault, "level": s.level, "digest": o.digest, "healthy_days": o.healthy_days,
                           "fault_start_s": s.fault_start_s, "ramp_s": s.ramp_s, "detectors": {}}
    for name in SCORED:
        false, detect = o.score(on[name])
        row["detectors"][name] = {"false_alarms": false, "detect_s": detect,
                                  "delay_min": None if detect is None else (detect - s.fault_start_s) / 60.0,
                                  "aged_hours": None if s.fault_start_s is None else o.aged_between(s.fault_start_s, detect)}
    if s.fault_start_s is not None:
        after = o.t > s.fault_start_s
        row["reported_as_cooling"] = bool(np.any(on["status"][after] == "COOLING_WARNING"))
    return row


def test(protocol_path: Path = R.PROTOCOL, frozen: Path = FROZEN, report: Path = REPORT, processes: Optional[int] = None) -> Dict[str, Any]:
    protocol = R.load_protocol(protocol_path)
    if report.exists():
        raise SystemExit(f"{report} exists: the test set has been read")
    card = json.loads(frozen.read_text(encoding="utf-8"))
    now = hashes(protocol_path)
    changed = [k for k, v in card["hashes"].items() if now.get(k) != v]
    if changed:
        raise SystemExit(f"changed since the freeze: {changed}")
    settings = settings_of(card, protocol)
    rows = run_all(test_one, [(s, protocol, settings) for s in R.specs(protocol, "test")], processes)
    result = summarise(rows, protocol, card)
    result["demo"] = demo(protocol, settings)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    report.with_suffix(".md").write_text(markdown(result), encoding="utf-8")
    return result


# ---- measures

def upper95(count: int, days: float) -> float:
    """One-sided 95 % Poisson upper bound on a rate per day."""
    return float(stats.chi2.ppf(0.95, 2 * (count + 1)) / 2.0 / days)


def clopper_pearson(k: int, n: int) -> Tuple[float, float]:
    low = 0.0 if k == 0 else float(stats.beta.ppf(0.025, k, n - k + 1))
    high = 1.0 if k == n else float(stats.beta.ppf(0.975, k + 1, n - k))
    return low, high


def summarise(rows: Sequence[Mapping[str, Any]], protocol: Mapping[str, Any], card: Mapping[str, Any]) -> Dict[str, Any]:
    days = sum(r["healthy_days"] for r in rows)
    false = {}
    for name in ("D0", "D0_lowered", "D2", "sensor"):
        n = sum(r["detectors"][name]["false_alarms"] for r in rows)
        false[name] = {"count": n, "healthy_days": days, "per_day": n / days, "upper95_per_day": upper95(n, days)}
    detection: Dict[str, Any] = {}
    for fault, level in R.kinds(protocol):
        group = [r for r in rows if r["fault"] == fault and r["level"] == level]
        per = {}
        for name in SCORED:
            delays = [r["detectors"][name]["delay_min"] for r in group if r["detectors"][name]["delay_min"] is not None]
            aged = [r["detectors"][name]["aged_hours"] for r in group]
            low, high = clopper_pearson(len(delays), len(group))
            per[name] = {"detected": len(delays), "runs": len(group), "rate": len(delays) / len(group), "interval95": [low, high],
                         "delay_min": {"median": float(np.median(delays)), "min": min(delays), "max": max(delays)} if delays else None,
                         "aged_hours_median": float(np.median(aged))}
        both = [(r["detectors"]["D0"]["detect_s"], r["detectors"]["D2"]["detect_s"]) for r in group]
        leads = [(d0 - d2) / 60.0 for d0, d2 in both if d0 is not None and d2 is not None]
        per["D2_vs_D0"] = {"both": len(leads), "lead_min_median": float(np.median(leads)) if leads else None,
                           "only_D2": sum(d2 is not None and d0 is None for d0, d2 in both)}
        if fault == "top_oil_sensor_drift":
            per["reported_as_cooling"] = sum(r["reported_as_cooling"] for r in group)
        detection[f"{fault} {level:g}"] = per
    claim_runs = [r for r in rows if (r["fault"], r["level"]) in (("radiator_fouling", 0.2), ("radiator_fouling", 0.3),
                                                                   ("cooler_blocked", 0.7), ("cooler_blocked", 0.9))]
    d2_detects = sum(r["detectors"]["D2"]["detect_s"] is not None for r in claim_runs)
    wins = sum(1 for r in claim_runs if r["detectors"]["D2"]["detect_s"] is not None and (
        r["detectors"]["D0_lowered"]["detect_s"] is None or r["detectors"]["D2"]["detect_s"] < r["detectors"]["D0_lowered"]["detect_s"]))
    drift = [r for r in rows if r["fault"] == "top_oil_sensor_drift"]
    not_cooling = sum(not r["reported_as_cooling"] for r in drift)
    fails = [r for r in rows if r["fault"] == "cooler_fails"]
    rules = [
        {"id": 1, "value": false["D2"]["upper95_per_day"], "limit": 1 / 30, "passed": false["D2"]["upper95_per_day"] <= 1 / 30},
        {"id": 2, "value": d2_detects / len(claim_runs), "runs": len(claim_runs), "interval95": clopper_pearson(d2_detects, len(claim_runs)),
         "passed": d2_detects / len(claim_runs) >= 0.8},
        {"id": 3, "value": wins / len(claim_runs), "runs": len(claim_runs), "passed": wins / len(claim_runs) >= 0.7},
        {"id": 4, "value": not_cooling / len(drift), "runs": len(drift), "passed": not_cooling / len(drift) >= 0.8},
    ]
    sanity = all(r["detectors"]["D1"]["delay_min"] is not None and r["detectors"]["D1"]["delay_min"] <= 1.0 for r in fails)
    claim = all(r["passed"] for r in rules[:3])
    return {"data_mode": "SIMULATED_TRANSFORMER", "note": NOTE, "hashes": card["hashes"], "thresholds": card["chosen"],
            "false_alarms": false, "detection": detection, "pass_rules": rules, "sanity_D1_fails_within_a_minute": sanity,
            "claim": "PASSED" if claim else ("A LOWERED FIXED ALARM DOES AS WELL" if rules[0]["passed"] and rules[1]["passed"] else "FAILED"),
            "runs": rows}


# ---- demo

def demo(protocol: Mapping[str, Any], settings: Mapping[str, float]) -> Dict[str, Any]:
    d = protocol["demo"]
    out = {}
    for label, fault in (("healthy", None), ("blocked", d["fault"])):
        s = R.Spec(d["key"], fault, d["level"] if fault else 0.0, d["start_day"], (), d["fault_start_day"] * R.DAY_S if fault else None, 0.0)
        o = Observed(s, protocol)
        on = M.replay(o.tr, settings, o.plate)
        lo, hi = int(d["hours_from_day"] * 1440), int(d["hours_to_day"] * 1440)
        hours = []
        for i in range(lo, hi, 60):
            seg = slice(i, i + 60)
            exp = o.expected[seg]
            hours.append({"t_h": round(float(o.t[i + 59]) / 3600.0, 2),
                          "measured_top_oil_c": round(float(np.nanmean(o.oil[seg])), 2),
                          "expected_top_oil_c": round(float(np.nanmean(exp)), 2) if np.isfinite(exp).any() else None,
                          "loading_pct": round(float(np.nanmean(o.loading[seg])), 1)})
        watched = o.t > protocol["runs"]["learn_days"] * R.DAY_S
        first = {name: (float(o.t[on[name] & watched][0]) / 3600.0 if (on[name] & watched).any() else None) for name in SCORED}
        out[label] = {"hours": hours, "first_on_h": first}
    return out


def markdown(r: Mapping[str, Any]) -> str:
    t = r["thresholds"]
    lines = ["# Transformer cooling study", "", f"> {r['note']}", "",
             f"**Claim (rules 1 to 3): {r['claim']}.**", "",
             f"Tuned on the tuning runs: D2 threshold {t['cusum_h']:g}, sensor threshold {t['sensor_h']:g}, "
             f"lowered alarm {t['lowered_top_oil_c']:g} C oil and {t['lowered_winding_c']:g} C winding (both lowered by {t['lowered_k']:g} K).", "",
             "| Rule | Value | Limit | Result |", "|---|---|---|---|"]
    limits = {1: "at most 1 per 30 days (95 % upper bound)", 2: "at least 80 %", 3: "at least 70 %", 4: "at least 80 %"}
    for rule in r["pass_rules"]:
        value = f"1 per {1 / rule['value']:.0f} days" if rule["id"] == 1 and rule["value"] else f"{rule['value']:.0%}"
        lines.append(f"| {rule['id']} | {value} | {limits[rule['id']]} | {'PASS' if rule['passed'] else 'FAIL'} |")
    lines += ["", f"D1 catches every cooler-fails run within a minute: {'yes' if r['sanity_D1_fails_within_a_minute'] else 'NO'}.", "",
              "## False alarms in healthy time", "", "| Detector | Count | Healthy days | 95 % upper bound per day |", "|---|---|---|---|"]
    for name, f in r["false_alarms"].items():
        lines.append(f"| {name} | {f['count']} | {f['healthy_days']:.0f} | {f['upper95_per_day']:.4f} |")
    lines += ["", "## Detection", "", "| Fault | D0 | D0 lowered | D1 | D2 | Sensor | D2 median delay | D2 before or without D0 |", "|---|---|---|---|---|---|---|---|"]
    for name, per in r["detection"].items():
        cells = [f"{per[d]['detected']}/{per[d]['runs']}" for d in SCORED]
        delay = per["D2"]["delay_min"]
        shown = "" if delay is None else "{:.1f} h".format(delay["median"] / 60.0)
        vs = per["D2_vs_D0"]
        lines.append(f"| {name} | " + " | ".join(cells) + f" | {shown} | {vs['only_D2']} only D2, {vs['both']} both |")
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("stage", choices=("tune", "test"))
    parser.add_argument("--processes", type=int, default=None)
    a = parser.parse_args(argv)
    if a.stage == "tune":
        card = tune(processes=a.processes)
        print(json.dumps(card["chosen"], indent=1))
    else:
        result = test(processes=a.processes)
        print(markdown(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
