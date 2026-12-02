"""AI layer 1 of the simulated plant: eight process values forecast 2, 10 and 30 minutes ahead, by the research recipe.

    python -X utf8 -m scripts.simulator.forecast data     # episodes into data/simulated_forecast (not in git)
    python -X utf8 -m scripts.simulator.forecast train    # train and validation only; fixes the model file
    python -X utf8 -m scripts.simulator.forecast test     # the test episodes once, after the model file is fixed

Data, inputs, baseline and pass rules: ``config/simulated_forecast_protocol.json`` (version 2), declared before any data
was made. The model is the research page's 600 MW recipe (``scripts/modeling/freeze_600mw_models.py``): 2-minute rows,
every current reading, hour and minute, lags of 1, 2, 5 and 10 rows of the key readings, and one plain
LinearRegression per target predicting the absolute value.
The episodes are made by the live engine itself, so the forecaster reads the same samples in training and in the
running service. Where a tag and horizon did not pass its test, the live screen shows persistence and says so.
Layer 2 (outage analysis) is ``outage_ai.py``; layer 3 (decision support) is ``advice.py``. Nothing here sends a command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Deque, Dict, List, Mapping, Optional, Tuple

import joblib
import numpy as np
import sklearn
from sklearn.linear_model import LinearRegression

from scripts.simulator.engine import RUNNING, TAGS, Engine, Refused

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "config" / "simulated_forecast_protocol.json"
OUT = ROOT / "data" / "simulated_forecast"
MODEL = ROOT / "models" / "simulated_forecast" / "forecast_ai.joblib"
REPORT = ROOT / "reports" / "simulated_forecast" / "forecast_ai_report.json"
NOTE = "Trained and tested on the simulator only. It shows that the AI can read this simulator; it says nothing about a real plant."

SAMPLE_S, STEP = 10, 12  # a sample every 10 s; 12 samples are one 2-minute row, the research data's step
LAGS = (1, 2, 5, 10)  # rows back, as the research: 2, 4, 10 and 20 minutes
WINDOW = STEP * (max(LAGS) + 1)  # 132 samples: the 22 minutes an input reads
SETPOINTS = [f"{loop}_setpoint" for loop in Engine.MEASURED]
COLS = list(TAGS) + SETPOINTS  # what the service records; the inputs read the TAGS only
TARGETS = ("power", "steam_pressure", "steam_temperature", "drum_level", "oxygen", "condenser_pressure",
           "turbine_bearing_temperature", "generator_winding_temperature", "feedwater_mismatch")
LAG_TAGS = ("power", "feedwater_flow", "steam_pressure", "steam_temperature", "steam_flow", "oxygen",
            "drum_level", "condenser_pressure", "turbine_bearing_temperature", "generator_winding_temperature", "feedwater_mismatch")
LEAK = "tube_leak"  # its test rows are also scored apart, as the leak-trend measure
HORIZONS = (2, 10, 30)
INTERVAL = (0.1, 0.9)
MAE_SHARE, COVERAGE = 0.9, (0.75, 0.85)
LIVE_KEEP = 120  # scored forecasts kept per tag and horizon for the live error

_AT = {c: i for i, c in enumerate(COLS)}
_TAGS = np.array([_AT[t] for t in TAGS])
_TARGETS = np.array([_AT[t] for t in TARGETS])
_LAGGED = np.array([_AT[t] for t in LAG_TAGS])
FEATURES = list(TAGS) + ["hour", "minute"] + [f"{t}_lag_{k}" for t in LAG_TAGS for k in LAGS]


def load_protocol() -> Dict[str, Any]:
    return json.loads(PROTOCOL.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, body: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(body, indent=2) + "\n").encode("utf-8"))


def key(tag: str, minutes: int) -> str:
    return f"{tag}@{minutes}"


# ---- inputs: one function for the live window, one vectorised copy for the data (a test holds them equal)

def _inputs(now: np.ndarray, lagged: np.ndarray, clock_s: np.ndarray) -> np.ndarray:
    """``now``: the origin's row (columns COLS); ``lagged``: the rows LAGS back, shape (..., len(LAGS), len(COLS))."""
    day = np.asarray(clock_s, float) % 86400.0
    time = np.stack([day // 3600.0, (day % 3600.0) // 60.0], axis=-1)
    lags = np.swapaxes(lagged[..., _LAGGED], -1, -2)  # tag-major, as the research columns
    return np.concatenate([now[..., _TAGS], time, lags.reshape(*lags.shape[:-2], -1)], axis=-1)


def features(window: np.ndarray, clock_s: float) -> np.ndarray:
    """The inputs at the newest of ``window`` (the last WINDOW samples, oldest first, columns COLS)."""
    n = len(window)
    row = lambda back: window[n - STEP * (back + 1):n - STEP * back].mean(0)  # noqa: E731
    return _inputs(row(0), np.stack([row(k) for k in LAGS]), np.asarray(clock_s, float))


def row_means(samples: np.ndarray) -> np.ndarray:
    """Row j is the mean of samples j-11 to j (the 2 minutes ending at j); rows 0 to 10 are not used."""
    total = np.cumsum(np.vstack([np.zeros((1, samples.shape[1])), samples.astype(float)]), axis=0)
    out = np.full(samples.shape, np.nan)
    out[STEP - 1:] = (total[STEP:] - total[:-STEP]) / STEP
    return out


def episode_rows(samples: np.ndarray, first_clock_s: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Inputs, the origin's rows of the targets, and the targets (NaN past the episode's end)."""
    mean, n = row_means(samples), len(samples)
    origins = np.arange(WINDOW - 1, n, STEP)
    if len(origins) == 0:
        return np.empty((0, len(FEATURES))), np.empty((0, len(TARGETS))), np.empty((0, len(TARGETS), len(HORIZONS)))
    lagged = np.stack([mean[origins - STEP * k] for k in LAGS], axis=1)
    x = _inputs(mean[origins], lagged, first_clock_s + origins * SAMPLE_S)
    y = np.full((len(origins), len(TARGETS), len(HORIZONS)), np.nan)
    for k, minutes in enumerate(HORIZONS):
        ahead = origins + minutes * 60 // SAMPLE_S
        ok = ahead < n
        y[ok, :, k] = mean[ahead[ok]][:, _TARGETS]
    return x, mean[origins][:, _TARGETS], y


# ---- data

def episode(seed: int, data: Mapping[str, Any]) -> Tuple[np.ndarray, float, Optional[str], int]:
    """One episode of the live engine under a random operator: its samples, the clock of the first one, its fault and
    the second the fault starts (-1 without one)."""
    rng, op = random.Random(seed), data["operator"]
    total = int(data["episode_hours"] * 3600)
    e = Engine(seed=seed, power=rng.uniform(*data["start_load_mw"]))
    e.clock_s = rng.uniform(0.0, 86400.0)
    plan: List[Tuple[int, str, Dict[str, Any]]] = []
    for name, loop, span, digits in (("load_setpoint", "load", "range_mw", 0), ("steam_temperature_setpoint", "temperature", "range_c", 1),
                                     ("condenser_pressure_setpoint", "vacuum", "range_kpa", 2)):
        spec, t = op[name], 0.0
        while (t := t + rng.expovariate(1.0 / (spec["mean_gap_minutes"] * 60.0))) < total:
            plan.append((int(t), "setpoint", {"loop": loop, "value": round(rng.uniform(*spec[span]), digits)}))
    fault, fault_at = None, -1
    if rng.random() < data["fault"]["chance_per_episode"]:
        fault = rng.choice(data["fault"]["one_of"])
        fault_at = int(rng.uniform(*data["fault"]["on_at_hours"]) * 3600)
        plan.append((fault_at, "fault", {"fault": fault, "on": True}))
    plan.sort(key=lambda p: p[0])
    first, rows, at = e.clock_s + SAMPLE_S, [], 0
    for second in range(total):
        while at < len(plan) and plan[at][0] <= second:
            try:
                e.command(plan[at][1], plan[at][2])
            except Refused:
                pass
            at += 1
        e.step()
        if e.state != RUNNING:
            break
        if (second + 1) % SAMPLE_S == 0:
            rows.append(record(e))
    return np.asarray(rows, np.float32).reshape(-1, len(COLS)), first, fault, fault_at


def record(e: Engine) -> List[float]:
    setpoints = {f"{n}_setpoint": lp.setpoint for n, lp in e.loops.items()}
    return [e.tags[c] if c in e.tags else setpoints[c] for c in COLS]


def _episode(seed: int) -> Tuple[np.ndarray, float, Optional[str], int]:
    return episode(seed, load_protocol()["data"])


def make_data(folder: Path = OUT) -> Dict[str, Any]:
    protocol = load_protocol()
    counts = protocol["data"]["episodes"]
    seeds = random.Random(protocol["data"]["seed"]).sample(range(1, 10**9), sum(counts.values()))
    folder.mkdir(parents=True, exist_ok=True)
    manifest: Dict[str, Any] = {"protocol_sha256": sha256(PROTOCOL), "columns": COLS, "sets": {}}
    start = 0
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
        for name, count in counts.items():
            mine = seeds[start:start + count]
            start += count
            done = list(pool.map(_episode, mine, chunksize=2))
            path = folder / f"{name}.npz"
            np.savez_compressed(path, samples=np.concatenate([d[0] for d in done]), lengths=np.array([len(d[0]) for d in done]),
                                first_clock_s=np.array([d[1] for d in done]), seeds=np.array(mine),
                                faults=np.array([d[2] or "" for d in done]), fault_at_s=np.array([d[3] for d in done]))
            hours = sum(len(d[0]) for d in done) * SAMPLE_S / 3600
            manifest["sets"][name] = {"sha256": sha256(path), "episodes": count, "hours": round(hours, 1),
                                      "tripped": sum(len(d[0]) < protocol["data"]["episode_hours"] * 360 for d in done),
                                      "with_fault": sum(d[2] is not None for d in done)}
            print(name, json.dumps(manifest["sets"][name]), flush=True)
    write_json(folder / "manifest.json", manifest)
    return manifest


def load_set(name: str, folder: Path = OUT) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest["protocol_sha256"] != sha256(PROTOCOL):
        raise SystemExit("the data was made under another protocol")
    path = folder / f"{name}.npz"
    if manifest["sets"][name]["sha256"] != sha256(path):
        raise SystemExit(f"{path.name} is not the file in the manifest")
    with np.load(path) as z:
        parts, at = [], 0
        for length, first in zip(z["lengths"], z["first_clock_s"]):
            parts.append(episode_rows(z["samples"][at:at + length], float(first)))
            at += length
    return tuple(np.concatenate([p[i] for p in parts]) for i in range(3))  # type: ignore[return-value]


def leak_rows(name: str, folder: Path = OUT) -> np.ndarray:
    """Per row of ``load_set(name)``: True where its episode has a tube leak and the origin is after the leak starts."""
    with np.load(folder / f"{name}.npz") as z:
        parts = []
        for length, fault, at in zip(z["lengths"], z["faults"], z["fault_at_s"]):
            origins = np.arange(WINDOW - 1, int(length), STEP)
            parts.append((str(fault) == LEAK) & ((origins + 1) * SAMPLE_S > int(at)))
    return np.concatenate(parts) if parts else np.zeros(0, bool)


# ---- model

def score(point: np.ndarray, low: np.ndarray, high: np.ndarray, truth: np.ndarray) -> Dict[str, float]:
    error = point - truth
    spread = float(np.sum((truth - truth.mean()) ** 2))
    return {"mae": round(float(np.mean(np.abs(error))), 5), "inside": round(float(np.mean((truth >= low) & (truth <= high))), 4), "n": int(len(truth)),
            "rmse": round(float(np.sqrt(np.mean(error ** 2))), 5), "r2": round(1.0 - float(np.sum(error ** 2)) / spread, 5) if spread > 0 else None}


def predict(bundle: Mapping[str, Any], x: np.ndarray, now: np.ndarray, tag: str, minutes: int) -> Dict[str, np.ndarray]:
    k, j = key(tag, minutes), TARGETS.index(tag)
    ai = bundle["models"][k].predict(x)
    a, p = bundle["interval"][k]["ai"], bundle["interval"][k]["persistence"]
    return {"ai": ai, "ai_low": ai + a[0], "ai_high": ai + a[1], "persistence": now[:, j], "p_low": now[:, j] + p[0], "p_high": now[:, j] + p[1]}


def judge(ai: Mapping[str, float], persistence: Mapping[str, float]) -> str:
    good = ai["mae"] <= MAE_SHARE * persistence["mae"] and COVERAGE[0] <= ai["inside"] <= COVERAGE[1]
    return "PASSED" if good else "FAILED"


def train(folder: Path = OUT, model_path: Path = MODEL) -> Dict[str, Any]:
    x, now, y = load_set("train", folder)
    xv, nowv, yv = load_set("validation", folder)
    bundle: Dict[str, Any] = {"columns": COLS, "features": FEATURES, "targets": TARGETS, "horizons": HORIZONS, "models": {}, "interval": {}}
    validation: Dict[str, Any] = {}
    for j, tag in enumerate(TARGETS):
        for h, minutes in enumerate(HORIZONS):
            k, ok, okv = key(tag, minutes), ~np.isnan(y[:, j, h]), ~np.isnan(yv[:, j, h])
            bundle["models"][k] = LinearRegression().fit(x[ok], y[ok, j, h])
            errors = yv[okv, j, h] - bundle["models"][k].predict(xv[okv])
            stay = yv[okv, j, h] - nowv[okv, j]
            bundle["interval"][k] = {"ai": [float(np.quantile(errors, q)) for q in INTERVAL], "persistence": [float(np.quantile(stay, q)) for q in INTERVAL]}
            validation[k] = {"mae_ai": round(float(np.mean(np.abs(errors))), 5), "mae_persistence": round(float(np.mean(np.abs(stay))), 5), "n": int(okv.sum())}
            print(k, json.dumps(validation[k]), flush=True)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, model_path, compress=("xz", 6))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    card = {"data_mode": "SIMULATED_PLANT", "layer": 1, "note": NOTE, "model_sha256": sha256(model_path), "protocol_sha256": sha256(PROTOCOL),
            "data_sha256": {n: manifest["sets"][n]["sha256"] for n in ("train", "validation")}, "features": FEATURES, "targets": TARGETS, "horizons_minutes": HORIZONS,
            "settings": {"model": "LinearRegression() with scikit-learn defaults", "step_minutes": 2, "lags_rows": LAGS, "interval": INTERVAL, "library": f"scikit-learn {sklearn.__version__}", "numpy": np.__version__, "python": platform.python_version()},
            "choices": "The research recipe (feature set D mapped to the simulator, plain LinearRegression), fixed before training; nothing was tuned. Validation set only the 80 % intervals.",
            "validation": validation}
    write_json(model_path.with_suffix(".json"), card)
    return card


def load_model(model_path: Path = MODEL, expected: Optional[str] = None) -> Dict[str, Any]:
    """joblib runs code from the file it loads, so only a file with the recorded hash is opened."""
    want = expected or json.loads(model_path.with_suffix(".json").read_text(encoding="utf-8"))["model_sha256"]
    if sha256(model_path) != want:
        raise ValueError("the model file does not have the recorded hash")
    return joblib.load(model_path)


def test(folder: Path = OUT, model_path: Path = MODEL, report_path: Path = REPORT) -> Dict[str, Any]:
    if report_path.exists():
        raise SystemExit(f"{report_path.name} exists: the test episodes are read once")
    card = json.loads(model_path.with_suffix(".json").read_text(encoding="utf-8"))
    if card["protocol_sha256"] != sha256(PROTOCOL):
        raise SystemExit("the model was trained under another protocol")
    bundle = load_model(model_path)
    x, now, y = load_set("test", folder)
    leak = leak_rows("test", folder)
    results: Dict[str, Any] = {}
    for j, tag in enumerate(TARGETS):
        for h, minutes in enumerate(HORIZONS):
            ok = ~np.isnan(y[:, j, h])
            f = predict(bundle, x[ok], now[ok], tag, minutes)
            ai, p = score(f["ai"], f["ai_low"], f["ai_high"], y[ok, j, h]), score(f["persistence"], f["p_low"], f["p_high"], y[ok, j, h])
            results[key(tag, minutes)] = {"ai": ai, "persistence": p, "verdict": judge(ai, p)}
            during = leak[ok]
            if during.any():  # reported only; the verdict above is the pass rule
                pick = lambda v: v[during]  # noqa: E731
                results[key(tag, minutes)]["during_tube_leak"] = {
                    "ai": score(pick(f["ai"]), pick(f["ai_low"]), pick(f["ai_high"]), pick(y[ok, j, h])),
                    "persistence": score(pick(f["persistence"]), pick(f["p_low"]), pick(f["p_high"]), pick(y[ok, j, h]))}
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    report = {"data_mode": "SIMULATED_PLANT", "layer": 1, "note": NOTE, "model_sha256": card["model_sha256"], "protocol_sha256": card["protocol_sha256"],
              "data_sha256": {"test": manifest["sets"]["test"]["sha256"]}, "pass_rule": load_protocol()["pass_per_tag_and_horizon"], "results": results}
    write_json(report_path, report)
    return report


# ---- live

class Forecaster:
    """Layer 1 in the running service. ``add`` is called under the runner's lock for every sample; ``take`` and ``put``
    are too, and ``compute`` runs outside it, so the plant never waits for the model."""

    def __init__(self, model: Optional[Path] = MODEL, report: Path = REPORT) -> None:
        self.missing: Optional[str] = None if model else "no model is connected"
        self.verdicts: Dict[str, str] = {}
        self.tests: Dict[str, Any] = {}
        self.bundle: Optional[Dict[str, Any]] = None
        self.fault: Optional[str] = None
        self.samples: Deque[Tuple[float, List[float]]] = deque(maxlen=WINDOW)
        self.pending: Deque[Dict[str, Any]] = deque()
        self.live: Dict[str, Deque[Tuple[float, float, bool]]] = {key(t, m): deque(maxlen=LIVE_KEEP) for t in TARGETS for m in HORIZONS}
        self.latest: Optional[Dict[str, Any]] = None
        self.on_scored: Optional[Any] = None  # called with (issued_s, tag, minutes, forecast, truth); see validation.py
        self._origin = -math.inf
        if model is None:
            return
        try:
            results = json.loads(report.read_text(encoding="utf-8"))
            self.bundle = load_model(model, results["model_sha256"])
            if list(self.bundle["columns"]) != COLS or list(self.bundle.get("features", [])) != FEATURES:
                raise ValueError("the model reads other columns")
            self.verdicts = {k: r["verdict"] for k, r in results["results"].items()}
            self.tests = {k: {"ai": r["ai"], "persistence": r["persistence"]} for k, r in results["results"].items()}
        except FileNotFoundError as error:
            self.missing = f"not trained or not tested yet ({Path(error.filename).name} is missing)"
        except Exception as error:
            self.missing = f"the model could not be loaded ({error})"

    def add(self, clock_s: float, row: Mapping[str, float], running: bool) -> None:
        if not running:  # a start, stop or trip breaks the window; forecasts that were waiting are not scored
            self.samples.clear(), self.pending.clear()
            self.latest, self._origin = None, -math.inf
            return
        values = [row[c] for c in COLS]
        self.samples.append((clock_s, values))
        if self.pending and len(self.samples) >= STEP:
            mean = np.mean([v for _, v in list(self.samples)[-STEP:]], axis=0)
            while self.pending and self.pending[0]["due"] <= clock_s + 0.5:
                f = self.pending.popleft()
                truth = float(mean[_AT[f["tag"]]])
                self.live[key(f["tag"], f["minutes"])].append((abs(f["ai"] - truth), abs(f["persistence"] - truth), f["ai_low"] <= truth <= f["ai_high"]))
                if self.on_scored:
                    self.on_scored(f["due"] - f["minutes"] * 60, f["tag"], f["minutes"], f, truth)

    def take(self) -> Optional[Dict[str, Any]]:
        if self.bundle is None or self.fault or len(self.samples) < WINDOW:
            return None
        clock = self.samples[-1][0]
        if clock < self._origin + STEP * SAMPLE_S - 0.5:
            return None
        self._origin = clock
        return {"clock_s": clock, "window": np.array([v for _, v in self.samples], float)}

    def compute(self, job: Mapping[str, Any]) -> Dict[str, Any]:
        assert self.bundle is not None
        x, now = features(job["window"], job["clock_s"])[None, :], job["window"][-STEP:].mean(0)[_TARGETS][None, :]
        return {key(t, m): {k: float(v[0]) for k, v in predict(self.bundle, x, now, t, m).items()} for t in TARGETS for m in HORIZONS}

    def put(self, job: Mapping[str, Any], found: Mapping[str, Mapping[str, float]]) -> None:
        if not self.samples or self.samples[-1][0] < job["clock_s"]:  # the window broke while the model ran
            return
        now = job["window"][-STEP:].mean(0)
        self.latest = {"origin_clock_s": job["clock_s"], "now": {t: float(now[_AT[t]]) for t in TARGETS}, "found": dict(found)}
        for k, f in found.items():
            tag, minutes = k.split("@")
            self.pending.append({"due": job["clock_s"] + int(minutes) * 60, "tag": tag, "minutes": int(minutes), **f})
        self.pending = deque(sorted(self.pending, key=lambda p: p["due"]))

    def shown(self, tag: str, minutes: int) -> Optional[Dict[str, Any]]:
        """What the screen shows for one tag and horizon: the AI where it passed, persistence where it did not."""
        if self.latest is None:
            return None
        f, verdict = self.latest["found"][key(tag, minutes)], self.verdicts.get(key(tag, minutes))
        use_ai = verdict == "PASSED"
        return {"minutes": minutes, "verdict": verdict, "source": "AI" if use_ai else "PERSISTENCE",
                "point": f["ai" if use_ai else "persistence"], "low": f["ai_low" if use_ai else "p_low"], "high": f["ai_high" if use_ai else "p_high"]}

    def status(self) -> str:
        if self.fault:
            return f"the forecaster stopped ({self.fault})"
        if self.missing:
            return self.missing
        if self.latest is None:
            return f"waiting: the unit must run {WINDOW * SAMPLE_S // 60} minutes without a stop before the first forecast"
        return "ready"

    def view(self) -> Dict[str, Any]:
        tags = []
        for tag in TARGETS:
            unit, title, _ = TAGS[tag]
            live = []
            for m in HORIZONS:
                kept = self.live[key(tag, m)]
                live.append({"minutes": m, "n": len(kept),
                             "mae_ai": round(float(np.mean([a for a, _, _ in kept])), 4) if kept else None,
                             "mae_persistence": round(float(np.mean([p for _, p, _ in kept])), 4) if kept else None,
                             "inside_ai": round(float(np.mean([i for _, _, i in kept])), 3) if kept else None})
            tags.append({"id": tag, "title": title, "unit": unit, "now": None if self.latest is None else round(self.latest["now"][tag], 4),
                         "forecasts": [s for m in HORIZONS if (s := self.shown(tag, m))], "test": {str(m): self.tests.get(key(tag, m)) for m in HORIZONS},
                         "verdicts": {str(m): self.verdicts.get(key(tag, m)) for m in HORIZONS}, "live": live})
        return {"layer": 1, "name": "Forecasting", "status": self.status(), "note": NOTE, "horizons_minutes": list(HORIZONS),
                "origin_clock_s": None if self.latest is None else self.latest["origin_clock_s"], "tags": tags,
                "step_minutes": STEP * SAMPLE_S // 60, "model": "Linear regression, the research page's recipe",
                "limits": {"reading": f"2-minute means: every current reading, hour and minute, and key readings 2, 4, 10 and 20 minutes back (the research recipe); a forecast every 2 minutes of simulation time while the unit runs.",
                           "interval": "80 % interval, set on validation episodes.",
                           "source": f"The AI is shown where it passed its declared test (error at most {MAE_SHARE:g} of persistence's, interval holding {COVERAGE[0]:.0%} to {COVERAGE[1]:.0%}); elsewhere persistence, and the screen says so.",
                           "live": f"Each forecast is scored when its time comes; the last {LIVE_KEEP} per tag and horizon are kept."}}


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("data", "train", "test"))
    what = parser.parse_args(argv).what
    if what == "data":
        make_data()
    elif what == "train":
        train()
    else:
        for k, r in test()["results"].items():
            print(k, r["verdict"], json.dumps({"ai": r["ai"], "persistence": r["persistence"]}))


if __name__ == "__main__":  # run through the module's own name, so that the saved classes can be found again
    from scripts.simulator.forecast import main as run

    run()
