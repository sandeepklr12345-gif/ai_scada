"""The AI that reads the simulated plant: remaining service time and outage chance of each machine.

    python -X utf8 -m scripts.simulator.outage_ai train    # train and validation only; fixes the model file
    python -X utf8 -m scripts.simulator.outage_ai test     # each test set once, after the model file is fixed

Rules, baselines, measures and pass rules: ``config/simulated_lives_protocol.json``, declared before training. The inputs
are the plant's readings; machine hours are read by the baselines only and hidden wear by nothing. It is trained and
tested on simulated failures, so nothing here says anything about a real machine.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

from scripts.simulator.lives import INPUTS, OUT, PROTOCOL, ROOT, load_protocol
from scripts.simulator.wear import MACHINES

MODEL = ROOT / "models" / "simulated_lives" / "outage_ai.joblib"
CARD = MODEL.with_suffix(".json")
REPORT = ROOT / "reports" / "simulated_lives" / "outage_ai_report.json"
NOTE = "Trained and tested on simulated failures only. It shows that the AI can read this simulator; it says nothing about a real plant."
QUANTILES = (0.1, 0.5, 0.9)
REMAINING = {"max_iter": 150, "learning_rate": 0.08, "max_leaf_nodes": 31, "min_samples_leaf": 200, "early_stopping": False, "random_state": 0}
OUTAGE = {"max_iter": 600, "learning_rate": 0.03, "max_leaf_nodes": 15, "min_samples_leaf": 200, "early_stopping": True, "random_state": 0}
READING = ("The declared rule for test_out_of_range says 'the same three comparisons', which can be read with or without the range coverage. The code first left it out. "
           "After the one reading of the test sets the stricter reading was taken, as the approved plan has it; the verdicts were worked out again from the stored scores, "
           "without reading the data again. Under the looser reading all six machines would be PASSED; under the stricter one all six are PASSED_INSIDE_RANGE.")
TEST_SETS = ("test", "test_out_of_range")
LOAD_BINS = np.arange(280.0, 601.0, 20.0)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Rows:
    """One data set, with the rows each target may use."""

    def __init__(self, name: str, protocol: Mapping[str, Any], folder: Path = OUT) -> None:
        with np.load(folder / f"{name}.npz") as f:
            self.rows, names = f["rows"], list(f["columns"])
        self.column = {c: i for i, c in enumerate(names)}
        self.cap = float(protocol["targets"]["cap_hours"])
        self.readings = self.rows[:, [self.column[t] for t in INPUTS]].astype(np.float64)

    def hours(self, machine: str) -> np.ndarray:
        return self.rows[:, [self.column[f"{machine}_hours"]]].astype(np.float64)

    def _life(self, machine: str) -> Tuple[np.ndarray, np.ndarray]:
        return self.rows[:, self.column[f"{machine}_remaining"]].astype(np.float64), self.rows[:, self.column[f"{machine}_ended"]] == 1

    def remaining(self, machine: str) -> Tuple[np.ndarray, np.ndarray]:
        """Capped remaining hours, and the rows where they are known."""
        left, ended = self._life(machine)
        return np.minimum(left, self.cap), ended | (left >= self.cap)

    def outage(self, machine: str, horizon: float) -> Tuple[np.ndarray, np.ndarray]:
        left, ended = self._life(machine)
        return ended & (left <= horizon), ended | (left >= horizon)


class Model:
    """Three quantiles of the remaining hours and one outage chance per horizon, from one table of inputs."""

    def __init__(self, cap: float, horizons: Sequence[int]) -> None:
        self.cap, self.horizons, self.stretch = cap, tuple(horizons), 1.0

    def fit(self, data: Rows, machine: str, x: np.ndarray, val: Rows, x_val: np.ndarray) -> "Model":
        left, known = data.remaining(machine)
        self.hours = [HistGradientBoostingRegressor(loss="quantile", quantile=q, **REMAINING).fit(x[known], left[known]) for q in QUANTILES]
        self.chance = []
        for horizon in self.horizons:
            ends, seen = data.outage(machine, horizon)
            ends_val, seen_val = val.outage(machine, horizon)
            self.chance.append(HistGradientBoostingClassifier(**OUTAGE).fit(x[seen], ends[seen], X_val=x_val[seen_val], y_val=ends_val[seen_val]))
        return self

    def remaining(self, x: np.ndarray) -> np.ndarray:
        """Low, middle, high."""
        low, mid, high = (m.predict(x) for m in self.hours)
        low, high = np.minimum(low, mid), np.maximum(high, mid)
        return np.clip(np.column_stack([mid - self.stretch * (mid - low), mid, mid + self.stretch * (high - mid)]), 0.0, self.cap)

    def outage(self, x: np.ndarray) -> np.ndarray:
        """One column per horizon. A longer horizon is never less likely than a shorter one."""
        return np.maximum.accumulate(np.column_stack([m.predict_proba(x)[:, 1] for m in self.chance]), axis=1)

    def calibrate(self, data: Rows, machine: str, x: np.ndarray) -> "Model":
        """The stretch of the range that covers 80 % of the validation rows below the cap."""
        left, known = data.remaining(machine)
        use = known & (left < self.cap)
        x, left = x[use], left[use]
        low, high = 0.2, 5.0
        for _ in range(20):
            self.stretch = (low + high) / 2
            band = self.remaining(x)
            if np.mean((band[:, 0] <= left) & (left <= band[:, 2])) < 0.8:
                low = self.stretch
            else:
                high = self.stretch
        return self


class AverageLife:
    def __init__(self, mean: float, cap: float) -> None:
        self.mean, self.cap = mean, cap

    def fit(self, data: Rows, machine: str, horizons: Sequence[int]) -> "AverageLife":
        tenth = self._tenth(self.remaining(data.hours(machine)))
        self.share = []
        for horizon in horizons:
            ends, seen = data.outage(machine, horizon)
            self.share.append([float(ends[seen & (tenth == k)].mean()) if (seen & (tenth == k)).any() else 0.0 for k in range(10)])
        return self

    def _tenth(self, estimate: np.ndarray) -> np.ndarray:
        return np.minimum((estimate / self.cap * 10).astype(int), 9)

    def remaining(self, hours: np.ndarray) -> np.ndarray:
        return np.clip(self.mean - hours[:, 0], 0.0, self.cap)

    def outage(self, hours: np.ndarray) -> np.ndarray:
        return np.array(self.share).T[self._tenth(self.remaining(hours))]


def usual_readings(data: Rows, machine: str) -> np.ndarray:
    """Median reading per load bin while the machine has a long time left: what the reasons are measured against."""
    left, known = data.remaining(machine)
    fresh = known & (left >= data.cap)
    if fresh.sum() < 1000:  # a short-lived machine rarely has that long: use its youngest fifth instead
        hours = data.hours(machine)[:, 0]
        fresh = hours <= np.quantile(hours, 0.2)
    x = data.readings[fresh]
    where = np.digitize(x[:, INPUTS.index("power")], LOAD_BINS)
    return np.array([np.median(x[where == k], axis=0) if (where == k).sum() >= 20 else np.full(x.shape[1], np.nan) for k in range(len(LOAD_BINS) + 1)])


def score(data: Rows, machine: str, bundle: Mapping[str, Any], horizons: Sequence[int]) -> Dict[str, Any]:
    """The declared measures for the AI and both baselines, each on the same rows."""
    left, known = data.remaining(machine)
    hours, out = data.hours(machine), {}
    inputs = {"ai": data.readings, "hours": hours, "average_life": hours}
    below = left[known] < data.cap
    for name, x in inputs.items():
        guess = bundle[name].remaining(x[known])
        row: Dict[str, Any] = {"mae_hours": float(np.abs((guess if guess.ndim == 1 else guess[:, 1]) - left[known]).mean())}
        if guess.ndim == 2:
            inside = (guess[:, 0] <= left[known]) & (left[known] <= guess[:, 2])
            row["range_coverage"] = float(inside[below].mean())
            row["range_mean_width_hours"] = float((guess[:, 2] - guess[:, 0])[below].mean())
        chance = bundle[name].outage(x)
        for i, horizon in enumerate(horizons):
            ends, seen = data.outage(machine, horizon)
            row[f"brier_{horizon}"] = float(((chance[seen, i] - ends[seen]) ** 2).mean())
        out[name] = {k: round(v, 6) for k, v in row.items()}
    out["rows"] = {"remaining": int(known.sum()), "below_cap": int(below.sum()),
                   **{f"outage_{h}": int(data.outage(machine, h)[1].sum()) for h in horizons}, **{f"outages_{h}": int(data.outage(machine, h)[0].sum()) for h in horizons}}
    return out


def judge(scores: Mapping[str, Any], horizons: Sequence[int]) -> Dict[str, bool]:
    """The declared comparisons. ``beats_baselines`` is all but the coverage."""
    ai, others = scores["ai"], (scores["hours"], scores["average_life"])
    checks = {k: all(ai[k] < o[k] for o in others) for k in ("mae_hours", *(f"brier_{h}" for h in horizons))}
    return {**checks, "range_coverage": 0.70 <= ai["range_coverage"] <= 0.90, "beats_baselines": all(checks.values())}


def verdict(test: Mapping[str, bool], far: Mapping[str, bool]) -> str:
    """The stricter reading of the declared rule: the out-of-range set must also keep its coverage. See ``READING``."""
    ok = [c["beats_baselines"] and c["range_coverage"] for c in (test, far)]
    return "PASSED" if all(ok) else "PASSED_INSIDE_RANGE" if ok[0] else "FAILED"


def train(data_folder: Path = OUT, model_path: Path = MODEL) -> Dict[str, Any]:
    protocol = load_protocol()
    manifest = json.loads((data_folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest["protocol_sha256"] != sha256(PROTOCOL):
        raise SystemExit("the data was made under another protocol")
    for name in ("train", "validation"):
        if manifest["sets"][name]["sha256"] != sha256(data_folder / f"{name}.npz"):
            raise SystemExit(f"{name}.npz is not the file in the manifest")
    cap, horizons = protocol["targets"]["cap_hours"], protocol["targets"]["outage_hours"]
    fit, val = Rows("train", protocol, data_folder), Rows("validation", protocol, data_folder)
    ended = np.genfromtxt(data_folder / "train_ended.csv", delimiter=",", names=True, dtype=None, encoding="utf-8")
    bundle: Dict[str, Any] = {"inputs": INPUTS, "cap_hours": cap, "outage_hours": horizons, "load_bins": LOAD_BINS, "machines": {}}
    validation: Dict[str, Any] = {}
    for machine in MACHINES:
        mean_life = float(ended["machine_hours"][ended["machine"] == machine].mean())
        parts = {
            "ai": Model(cap, horizons).fit(fit, machine, fit.readings, val, val.readings).calibrate(val, machine, val.readings),
            "hours": Model(cap, horizons).fit(fit, machine, fit.hours(machine), val, val.hours(machine)).calibrate(val, machine, val.hours(machine)),
            "average_life": AverageLife(mean_life, cap).fit(fit, machine, horizons),
            "usual": usual_readings(fit, machine),
        }
        bundle["machines"][machine] = parts
        validation[machine] = {**score(val, machine, parts, horizons), "stretch": {k: round(parts[k].stretch, 4) for k in ("ai", "hours")}, "mean_life_hours": round(mean_life, 1)}
        print(machine, json.dumps(validation[machine]), flush=True)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, model_path, compress=("xz", 6))
    card = {"data_mode": "SIMULATED_PLANT", "note": NOTE, "model_sha256": sha256(model_path), "protocol_sha256": sha256(PROTOCOL),
            "data_sha256": {n: manifest["sets"][n]["sha256"] for n in ("train", "validation")}, "inputs": INPUTS,
            "settings": {"remaining": REMAINING, "outage": OUTAGE, "quantiles": QUANTILES, "library": f"scikit-learn {sklearn.__version__}", "numpy": np.__version__, "python": platform.python_version()},
            "choices": "One setting for every machine and for the hours baseline. For the outage chance four settings were compared on validation (boiler, generator, condenser) and the third was taken, with early stopping on validation; one setting was tried for the remaining hours. The range is stretched on validation to cover 80 % of the rows below the cap. The tenths of the average-life estimate are ten equal parts of 0 to 8760 h.",
            "validation": validation}
    write_json(model_path.with_suffix(".json"), card)
    return card


def write_json(path: Path, body: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(body, indent=2) + "\n").encode("utf-8"))


def load_model(model_path: Path = MODEL, expected: str | None = None) -> Dict[str, Any]:
    """joblib runs code from the file it loads, so only a file with the recorded hash is opened."""
    want = expected or json.loads(model_path.with_suffix(".json").read_text(encoding="utf-8"))["model_sha256"]
    if sha256(model_path) != want:
        raise ValueError("the model file does not have the recorded hash")
    return joblib.load(model_path)


def test(data_folder: Path = OUT, model_path: Path = MODEL, report_path: Path = REPORT) -> Dict[str, Any]:
    if report_path.exists():
        raise SystemExit(f"{report_path.name} exists: each test set is read once")
    protocol, horizons = load_protocol(), load_protocol()["targets"]["outage_hours"]
    card = json.loads(model_path.with_suffix(".json").read_text(encoding="utf-8"))
    if card["protocol_sha256"] != sha256(PROTOCOL):
        raise SystemExit("the model was trained under another protocol")
    bundle = load_model(model_path)
    manifest = json.loads((data_folder / "manifest.json").read_text(encoding="utf-8"))
    results: Dict[str, Any] = {m: {} for m in MACHINES}
    for name in TEST_SETS:
        if manifest["sets"][name]["sha256"] != sha256(data_folder / f"{name}.npz"):
            raise SystemExit(f"{name}.npz is not the file in the manifest")
        data = Rows(name, protocol, data_folder)
        for m in MACHINES:
            scores = score(data, m, bundle["machines"][m], horizons)
            results[m][name] = {"scores": scores, "checks": judge(scores, horizons)}
    for m in MACHINES:
        results[m]["verdict"] = verdict(*(results[m][n]["checks"] for n in TEST_SETS))
    report = {"data_mode": "SIMULATED_PLANT", "note": NOTE, "model_sha256": card["model_sha256"], "protocol_sha256": card["protocol_sha256"],
              "data_sha256": {n: manifest["sets"][n]["sha256"] for n in TEST_SETS}, "pass_per_machine": protocol["pass_per_machine"], "reading_of_the_rule": READING, "machines": results}
    write_json(report_path, report)
    return report


def main(argv: List[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("train", "test"))
    if parser.parse_args(argv).what == "train":
        train()
    else:
        for m, r in test()["machines"].items():
            print(m, r["verdict"], json.dumps({n: r[n]["checks"] for n in TEST_SETS}))


if __name__ == "__main__":  # run through the module's own name, so that the saved classes can be found again
    from scripts.simulator.outage_ai import main as run

    run()
