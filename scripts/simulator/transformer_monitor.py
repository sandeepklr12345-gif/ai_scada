"""Cooling monitor of the simulated step-up transformer (plan section 6). It advises; it never starts or stops a cooler or
opens a breaker.

It reads only what a plant's SCADA would see, as one record per minute (``INPUT_KEYS``): the 1-minute means of the
loading, top-oil, winding and air readings, whether the transformer is energised, and each cooler group's commanded and
running share of the minute. Nameplate values come from ``config/simulated_transformer.json``. It never reads the true
state, the per-run true values or the instructor's faults, and it imports neither the engine nor the transformer model
(a test checks both).

Detectors:

* D0, fixed alarm: the configured top-oil and winding alarm limits.
* D0_lowered: the same readings with lower limits. The study sets them on tuning runs so that its false-alarm rate equals
  D2's, to answer "would a lower fixed alarm do just as well?". Until then they are provisional.
* D1, running-signal rule: a group commanded but not running for at least half the minute (30 s), or no group running.
* D2, thermal model: the expected top oil from the measured loading, the air reading and the running groups. Its own
  values (rated rise, oil time constant, air offset, natural cooling) are fitted to healthy history by least squares on
  the open-loop error. The residual over its healthy standard deviation feeds a one-sided CUSUM.
* sensor check: winding minus top oil against the gradient expected for the loading. A cooling fault heats both readings
  alike; a drifting sensor moves one. Two-sided CUSUM.

Status: LEARNING, NORMAL, COOLING_WARNING, SENSOR_SUSPECT or INSUFFICIENT_EVIDENCE (a reading missing, stale for the
configured time or out of range, a gap in the records, or the transformer de-energised). On energising, and after any
such break, the expected temperatures start from the measured ones.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import least_squares

SETTINGS = Path(__file__).resolve().parents[2] / "config" / "simulated_transformer.json"
MODEL = Path(__file__).resolve().parents[2] / "models" / "simulated_transformer" / "cooling_monitor.json"
READINGS = ("gt_load_pct", "gt_top_oil_c", "gt_winding_c", "gt_air_c")
INPUT_KEYS = frozenset(("t", "energised", "commanded", "running", "age_s") + READINGS)
STATUSES = ("LEARNING", "NORMAL", "COOLING_WARNING", "SENSOR_SUSPECT", "INSUFFICIENT_EVIDENCE")
DETECTORS = ("D0", "D0_lowered", "D1", "D2", "sensor")
COMPONENT = "Transformer cooling"
CHECKS = {
    "cooling": "Cooler effectiveness: radiator valves, fins, fan airflow",
    "signal": "Cooler groups: supply, pumps and fans of each group commanded but not running",
    "sensor": "Top-oil and winding temperature sensors: compare with a hand-held reading",
}
NOTE = "Fitted and tested on the simulator only. It shows how well the monitor reads this simulator, not a real transformer."


def load_settings(path: Path = SETTINGS) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Nameplate:
    """What the monitor takes from the transformer's settings: the nameplate and the standard's constants, and the
    starting guesses of the values it fits for itself."""

    groups: int
    duty_groups: int
    loss_r: float  # load loss at rated current over core loss
    x: float
    y: float
    k21: float
    k22: float
    winding_tau_min: float
    oil_tau_min: float
    rise_k: float
    gradient_k: float
    natural: float
    alarm_top_oil_c: float
    alarm_winding_c: float

    @classmethod
    def of(cls, cfg: Mapping[str, Any]) -> "Nameplate":
        limit = {a["tag"]: a["limit"] for a in cfg["alarms"]}
        return cls(int(cfg["groups"]), int(cfg["duty_groups"]), cfg["load_loss_kw"] / cfg["core_loss_kw"], cfg["x"], cfg["y"],
                   cfg["k21"], cfg["k22"], cfg["winding_time_constant_min"], cfg["oil_time_constant_min"],
                   cfg["top_oil_rise_k"], cfg["hot_spot_gradient_k"], cfg["natural_cooling"],
                   limit["gt_top_oil_c"], limit["gt_winding_c"])


@dataclass(frozen=True)
class ThermalModel:
    """D2's and the sensor check's fitted values, and their healthy residual spread."""

    rise_k: float
    oil_tau_min: float
    air_offset_k: float
    natural: float
    sigma_k: float
    daily_k: Tuple[float, float, float, float]  # the daily cycle: sine and cosine of 24 and 12 hours
    gradient_k: float
    gradient_offset_k: float
    gradient_sigma_k: float
    minutes: int  # healthy minutes fitted
    source: str  # "learned" (each run's own history) or "loaded" (a stored fit of the nominal transformer)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ThermalModel":
        return cls(**{**d, "daily_k": tuple(d["daily_k"]), "source": "loaded"})


# ---- the records

def check(record: Mapping[str, Any], groups: int, m: Mapping[str, Any], *, signal_only: bool = False) -> Optional[str]:
    """Why a record cannot be used, or None. A key outside ``INPUT_KEYS`` is refused outright: the monitor takes the
    readings a plant would have, nothing else."""
    extra = set(record) - INPUT_KEYS
    if extra:
        raise ValueError(f"not a SCADA reading of the transformer: {sorted(extra)}")
    if not record.get("energised"):
        return "The transformer is de-energised."
    for key in (() if signal_only else READINGS):
        v = record.get(key)
        if v is None or not math.isfinite(v):
            return f"{key} is missing."
        low, high = m["ranges"][key]
        if not low <= v <= high:
            return f"{key} is out of range ({v:.1f})."
    for key, age in (record.get("age_s") or {}).items():
        if age >= m["stale_s"] and (not signal_only or key not in READINGS):
            return f"{key} has not updated for {age:.0f} s."
    for key in ("commanded", "running"):
        v = record.get(key)
        if v is None or len(v) != groups or not all(0.0 <= s <= 1.0 for s in v):
            return f"The cooler group {key} signals are missing."
    return None


class _Series:
    """A history of usable records as arrays; ``start`` marks the first record after a break."""

    def __init__(self, records: Sequence[Mapping[str, Any]], plate: Nameplate, m: Mapping[str, Any]) -> None:
        rows, start, last_t, broken = [], [], None, True
        for r in records:
            if check(r, plate.groups, m) is not None:
                broken = True
                continue
            t = float(r["t"])
            gap = last_t is None or t - last_t > m["stale_s"]
            dt = 60.0 if gap else t - last_t
            rows.append((t, dt, r["gt_load_pct"] / 100.0, r["gt_top_oil_c"], r["gt_winding_c"], r["gt_air_c"], sum(r["running"])))
            start.append(broken or gap)
            last_t, broken = t, False
        a = np.array(rows, dtype=np.float64).reshape(-1, 7)
        self.t, self.dt, self.k, self.oil, self.winding, self.air, self.running = a.T
        self.start = np.array(start, dtype=bool)
        self.ratio = (1.0 + plate.loss_r * self.k * self.k) / (1.0 + plate.loss_r)
        self.harmonics = _harmonics(self.t)


def _daily(d: Sequence[float], t: float) -> float:
    """The fitted daily cycle at one time, as ``d @ _harmonics(t)``."""
    w = 2.0 * math.pi * (t % 86400.0) / 86400.0
    return d[0] * math.sin(w) + d[1] * math.cos(w) + d[2] * math.sin(2.0 * w) + d[3] * math.cos(2.0 * w)


def _harmonics(t: Any) -> np.ndarray:
    """Sine and cosine of the time of day, over 24 and 12 hours; the plant clock's 0 is midnight."""
    w = 2.0 * np.pi * (np.asarray(t, dtype=np.float64) % 86400.0) / 86400.0
    return np.stack([np.sin(w), np.cos(w), np.sin(2 * w), np.cos(2 * w)])


def _cooling(plate: Nameplate, natural: float, running: Any) -> Any:
    return natural + (1.0 - natural) / plate.duty_groups * running


def _oil_steady(plate: Nameplate, rise: float, offset: float, natural: float, air: Any, ratio: Any, running: Any) -> Tuple[Any, Any]:
    c = _cooling(plate, natural, running)
    return air + offset + rise * (ratio / c) ** plate.x, c


def _expected_oil(p: Sequence[float], s: _Series, plate: Nameplate) -> np.ndarray:
    rise, tau, offset, natural = p[:4]
    ss, c = _oil_steady(plate, rise, offset, natural, s.air + np.asarray(p[4:8]) @ s.harmonics, s.ratio, s.running)
    decay = np.exp(-s.dt * c / (tau * 60.0))
    out, th = np.empty_like(ss), 0.0
    for n, (start, oil, target, a) in enumerate(zip(s.start.tolist(), s.oil.tolist(), ss.tolist(), decay.tolist())):
        th = oil if start else target + (th - target) * a
        out[n] = th
    return out


def _gradient_parts(plate: Nameplate, gradient: float, k: float) -> Tuple[float, float]:
    rise = gradient * k ** plate.y
    return plate.k21 * rise, (plate.k21 - 1.0) * rise


def _expected_gradient(p: Sequence[float], s: _Series, plate: Nameplate) -> np.ndarray:
    gradient, offset = p
    w = np.exp(-s.dt / (plate.k22 * plate.winding_tau_min * 60.0)).tolist()
    o = np.exp(-s.dt / (plate.oil_tau_min * 60.0 / plate.k22)).tolist()
    measured = (s.winding - s.oil).tolist()
    out, h1, h2 = np.empty(len(measured)), 0.0, 0.0
    for n, (start, k) in enumerate(zip(s.start.tolist(), s.k.tolist())):
        if start:
            h1, h2 = _restart_gradient(plate, gradient, k, measured[n] - offset)
        else:
            t1, t2 = _gradient_parts(plate, gradient, k)
            h1, h2 = t1 + (h1 - t1) * w[n], t2 + (h2 - t2) * o[n]
        out[n] = offset + h1 - h2
    return out


def _restart_gradient(plate: Nameplate, gradient: float, k: float, gap: float) -> Tuple[float, float]:
    """The fast part (winding, minutes) at its steady value for the loading; the slow part (oil, an hour or more) takes
    whatever the measured gradient leaves, so a restart in the middle of a load change starts on the measured value."""
    h1 = _gradient_parts(plate, gradient, k)[0]
    return h1, h1 - gap


def fit(records: Sequence[Mapping[str, Any]], cfg: Optional[Mapping[str, Any]] = None) -> ThermalModel:
    """Fit D2 and the sensor check to healthy history (records as ``Monitor.update`` takes them)."""
    cfg = cfg or load_settings()
    plate, m = Nameplate.of(cfg), cfg["monitor"]
    s = _Series(records, plate, m)
    used = ~s.start
    if used.sum() < m["fit_min_minutes"]:
        raise ValueError(f"too little healthy history to fit: {int(used.sum())} usable minutes")
    with_natural = lambda p: (p[0], p[1], p[2], plate.natural, *p[3:])
    oil = least_squares(lambda p: (s.oil - _expected_oil(with_natural(p), s, plate))[used],
                        x0=(plate.rise_k, plate.oil_tau_min, 0.0, 0.0, 0.0, 0.0, 0.0),
                        bounds=((5.0, 10.0, -5.0, -8.0, -8.0, -8.0, -8.0), (120.0, 600.0, 5.0, 8.0, 8.0, 8.0, 8.0)),
                        x_scale=(10.0, 30.0, 1.0, 1.0, 1.0, 1.0, 1.0))
    measured = s.winding - s.oil
    grad = least_squares(lambda p: (measured - _expected_gradient(p, s, plate))[used],
                         x0=(plate.gradient_k, 0.0), bounds=((1.0, -20.0), (80.0, 20.0)))
    rise, tau, offset, *daily = (float(v) for v in oil.x)
    floor = m["sigma_floor_k"]
    return ThermalModel(rise, tau, offset, plate.natural, max(floor, float(np.std(oil.fun, ddof=7))), tuple(daily),
                        float(grad.x[0]), float(grad.x[1]), max(floor, float(np.std(grad.fun, ddof=2))), int(used.sum()), "learned")


def load_model(path: Path = MODEL) -> ThermalModel:
    return ThermalModel.from_dict(json.loads(path.read_text(encoding="utf-8"))["model"])


# ---- live

class _Cusum:
    """One-sided CUSUM of standardised residuals, capped so that it clears in a bounded time once the residual is back."""

    def __init__(self, k: float, h: float, cap: float) -> None:
        self.k, self.h, self.cap = k, h, cap
        self.reset()

    def reset(self) -> None:
        self.s, self.began = 0.0, None

    def add(self, t: float, z: float) -> bool:
        if self.s == 0.0:
            self.began = t  # the change-point estimate: the last time the sum was empty
        self.s = min(self.cap * self.h, max(0.0, self.s + z - self.k))
        return self.s > self.h


class Monitor:
    """Feed it one record a minute with ``update``. With no model it learns from its own first ``learn_days``."""

    def __init__(self, model: Optional[ThermalModel] = None, cfg: Optional[Mapping[str, Any]] = None) -> None:
        self.cfg = dict(cfg or load_settings())
        self.plate, self.m = Nameplate.of(self.cfg), self.cfg["monitor"]
        self.model = model
        self.history: List[Mapping[str, Any]] = []
        self.first_t: Optional[float] = None
        m = self.m
        self.d2 = _Cusum(m["cusum_k"], m["cusum_h"], m["cusum_cap"])
        self.sensor_hi = _Cusum(m["sensor_k"], m["sensor_h"], m["cusum_cap"])
        self.sensor_lo = _Cusum(m["sensor_k"], m["sensor_h"], m["cusum_cap"])
        self.since: Dict[str, Optional[float]] = {d: None for d in DETECTORS}
        self.last_t: Optional[float] = None
        self.broken = True
        self.oil = self.h1 = self.h2 = 0.0
        self.z: Optional[float] = None
        self.zg: Optional[float] = None

    def reset(self) -> None:
        """The operator's acknowledgement after the proposed check: the evidence so far is set aside and the expected
        temperatures start again from the measured ones. The thermal model is kept."""
        self._restart()

    def _restart(self) -> None:
        self.broken = True
        for c in (self.d2, self.sensor_hi, self.sensor_lo):
            c.reset()
        self.since = {d: None for d in DETECTORS}

    def update(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        why = check(record, self.plate.groups, self.m)
        t = float(record["t"])
        self.z = self.zg = None
        if self.first_t is None:
            self.first_t = t
        if self.model is None:
            self.history.append(dict(record))
            if t - self.first_t + 60.0 >= self.m["learn_days"] * 86400.0:  # each record covers the minute up to its t
                self.model = fit(self.history, self.cfg)
                self.history, self.broken = [], True
        if why is not None:
            self._restart()
            self.last_t = t
            return self._view(t, "INSUFFICIENT_EVIDENCE", record, why=why)
        if self.last_t is not None and t - self.last_t > self.m["stale_s"]:
            self._restart()
        dt = t - self.last_t if self.last_t is not None and not self.broken else 60.0
        self.last_t = t
        active = self._detectors(t, dt, record)
        for d in DETECTORS:
            if not active[d]:
                self.since[d] = None
            elif self.since[d] is None:
                self.since[d] = self.d2.began if d == "D2" else t
        return self._view(t, self._status(), record)

    def _signal_mismatch(self, r: Mapping[str, Any]) -> bool:
        share = self.m["signal_share"]
        return any(c - g >= share for c, g in zip(r["commanded"], r["running"])) or sum(r["running"]) < share

    def update_signal_only(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        """Discard the thermal history of this interval while retaining direct cooler feedback."""
        t = float(record["t"])
        why = check(record, self.plate.groups, self.m, signal_only=True)
        since = self.since["D1"] if self.last_t is not None and t - self.last_t <= self.m["stale_s"] else None
        self._restart()
        self.last_t = t
        self.z = self.zg = None
        if why is not None:
            return self._view(t, "INSUFFICIENT_EVIDENCE", record, why=why)
        status = "INSUFFICIENT_EVIDENCE"
        if self._signal_mismatch(record):
            self.since["D1"] = t if since is None else since
            status = "COOLING_WARNING"
        return self._view(t, status, record, why="Oil inventory was outside the simulated thermal model range.")

    def _detectors(self, t: float, dt: float, r: Mapping[str, Any]) -> Dict[str, bool]:
        m, plate, oil, winding = self.m, self.plate, r["gt_top_oil_c"], r["gt_winding_c"]
        active = {
            "D0": oil > plate.alarm_top_oil_c or winding > plate.alarm_winding_c,
            "D0_lowered": oil > m["lowered_top_oil_c"] or winding > m["lowered_winding_c"],
            "D1": self._signal_mismatch(r),
            "D2": False,
            "sensor": False,
        }
        model = self.model
        if model is None:
            self.broken = False
            return active
        k = r["gt_load_pct"] / 100.0
        ratio = (1.0 + plate.loss_r * k * k) / (1.0 + plate.loss_r)
        ambient = r["gt_air_c"] + _daily(model.daily_k, t)
        target, c = _oil_steady(plate, model.rise_k, model.air_offset_k, model.natural, ambient, ratio, sum(r["running"]))
        measured_gradient = winding - oil
        if self.broken:
            self.oil = oil
            self.h1, self.h2 = _restart_gradient(plate, model.gradient_k, k, measured_gradient - model.gradient_offset_k)
            self.broken = False
            self.gradient_expected = measured_gradient
            return active
        self.oil = target + (self.oil - target) * math.exp(-dt * c / (model.oil_tau_min * 60.0))
        t1, t2 = _gradient_parts(plate, model.gradient_k, k)
        self.h1 = t1 + (self.h1 - t1) * math.exp(-dt / (plate.k22 * plate.winding_tau_min * 60.0))
        self.h2 = t2 + (self.h2 - t2) * math.exp(-dt / (plate.oil_tau_min * 60.0 / plate.k22))
        self.gradient_expected = model.gradient_offset_k + self.h1 - self.h2
        self.z = z = (oil - self.oil) / model.sigma_k
        self.zg = zg = (measured_gradient - self.gradient_expected) / model.gradient_sigma_k
        active["D2"] = self.d2.add(t, z)
        hi, lo = self.sensor_hi.add(t, zg), self.sensor_lo.add(t, -zg)
        active["sensor"] = hi or lo
        return active

    def _status(self) -> str:
        """D1 needs no thermal model and no trusted temperature, so it warns even while learning or with a suspect
        sensor. A suspect sensor makes the temperature detectors' evidence doubtful, so it outranks them."""
        on = {d for d, s in self.since.items() if s is not None}
        if "D1" in on:
            return "COOLING_WARNING"
        if self.model is None:
            return "COOLING_WARNING" if "D0" in on else "LEARNING"
        if "sensor" in on:
            return "SENSOR_SUSPECT"
        return "COOLING_WARNING" if on & {"D0", "D2"} else "NORMAL"

    def _view(self, t: float, status: str, r: Mapping[str, Any], why: Optional[str] = None) -> Dict[str, Any]:
        model, usable = self.model, why is None and self.model is not None and not self.broken
        band = self.m["band_z"] * model.sigma_k if model else None
        view: Dict[str, Any] = {
            "t": t,
            "status": status,
            "component": COMPONENT,
            "model": model.source if model else None,
            "reason": why,
            "measured_top_oil_c": r.get("gt_top_oil_c"),
            "measured_winding_c": r.get("gt_winding_c"),
            "expected_top_oil_c": self.oil if usable else None,
            "band_c": [self.oil - band, self.oil + band] if usable else None,
            "measured_gradient_k": (r["gt_winding_c"] - r["gt_top_oil_c"]) if why is None else None,
            "expected_gradient_k": self.gradient_expected if usable else None,
            "loading_pct": r.get("gt_load_pct"),
            "air_c": r.get("gt_air_c"),
            "commanded": sum(1 for s in r.get("commanded") or () if s >= 0.5),
            "running": sum(1 for s in r.get("running") or () if s >= 0.5),
            "detectors": {d: self.since[d] for d in DETECTORS},
            "since_t": self.since["D2"],
            "residual_z": self.z,  # what fed the CUSUMs this minute; None when they were not fed
            "gradient_z": self.zg,
            "check": None,
        }
        if status == "COOLING_WARNING":
            view["check"] = CHECKS["signal"] if self.since["D1"] is not None else CHECKS["cooling"]
        elif status == "SENSOR_SUSPECT":
            view["check"] = CHECKS["sensor"]
        return view


def cusum_on(z: Sequence[Optional[float]], k: float, h: float, cap: float) -> np.ndarray:
    """Minute by minute, whether a one-sided CUSUM of ``z`` is above ``h``, exactly as ``_Cusum`` adds: a None empties
    the sum (a restart) and the sum is capped at ``cap`` times ``h``."""
    out, s, top = [], 0.0, cap * h
    append = out.append
    for v in z:
        if v is None:
            s = 0.0
            append(False)
            continue
        s = s + v - k  # the same order of addition as _Cusum, so the sums agree to the last bit
        if s < 0.0:
            s = 0.0
        elif s > top:
            s = top
        append(s > h)
    return np.array(out, dtype=bool)


def trace(views: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The part of a monitor's views that ``replay`` needs, compact enough to keep for a 45-day run."""
    usable = np.array([v["status"] != "INSUFFICIENT_EVIDENCE" for v in views])
    return {
        "usable": usable,
        "learning": np.array([v["model"] is None for v in views]),
        "oil": np.array([v["measured_top_oil_c"] if u else np.nan for v, u in zip(views, usable)], dtype=np.float64),
        "winding": np.array([v["measured_winding_c"] if u else np.nan for v, u in zip(views, usable)], dtype=np.float64),
        "D1": np.array([u and v["detectors"]["D1"] is not None for v, u in zip(views, usable)]),
        "z": [v["residual_z"] for v in views],
        "zg": [v["gradient_z"] for v in views],
    }


def replay(tr: Mapping[str, Any], settings: Mapping[str, float], plate: Nameplate) -> Dict[str, np.ndarray]:
    """The detectors and status minute by minute, as ``Monitor`` would give them with these thresholds (``cusum_h``,
    ``sensor_h``, ``cusum_k``, ``sensor_k``, ``cusum_cap``, ``lowered_top_oil_c``, ``lowered_winding_c``), from the
    ``trace`` of one pass of a monitor whose thresholds were out of reach. The expected temperatures do not depend on
    the thresholds, so one pass serves every threshold the study tries. A test holds it to ``Monitor``."""
    oil, winding, cap = tr["oil"], tr["winding"], settings["cusum_cap"]
    on = {
        "D0": (oil > plate.alarm_top_oil_c) | (winding > plate.alarm_winding_c),
        "D0_lowered": (oil > settings["lowered_top_oil_c"]) | (winding > settings["lowered_winding_c"]),
        "D1": tr["D1"],
        "D2": cusum_on(tr["z"], settings["cusum_k"], settings["cusum_h"], cap),
        "sensor": cusum_on(tr["zg"], settings["sensor_k"], settings["sensor_h"], cap)
                  | cusum_on([None if v is None else -v for v in tr["zg"]], settings["sensor_k"], settings["sensor_h"], cap),
    }
    status = np.full(len(oil), "NORMAL", dtype=object)
    status[on["D0"] | on["D2"]] = "COOLING_WARNING"
    status[on["sensor"]] = "SENSOR_SUSPECT"
    status[tr["learning"]] = np.where(on["D0"][tr["learning"]], "COOLING_WARNING", "LEARNING")
    status[on["D1"]] = "COOLING_WARNING"
    status[~tr["usable"]] = "INSUFFICIENT_EVIDENCE"
    return {**on, "status": status}


class MinuteMeans:
    """Turns the 1-second readings and cooler signals into the monitor's 1-minute records. A minute counts as energised
    only if every second of it was."""

    def __init__(self, groups: int = 4) -> None:
        self.groups = groups
        self.minute: Optional[int] = None
        self._clear()

    def _clear(self) -> None:
        self.n, self.energised = 0, True
        self.sums = dict.fromkeys(READINGS, 0.0)
        self.commanded, self.running = [0.0] * self.groups, [0.0] * self.groups

    def add(self, t: float, energised: bool, tags: Mapping[str, float], groups: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        """``t`` is the time at the end of the second. Returns the record of a minute once it is complete."""
        minute = int(math.ceil(t / 60.0))
        done = None
        if self.minute is not None and minute != self.minute and self.n:
            done = self._record()
            self._clear()
        self.minute = minute
        self.n += 1
        self.energised = self.energised and energised
        for key in READINGS:
            self.sums[key] += tags[key]
        for g, s in enumerate(groups):
            self.commanded[g] += bool(s["commanded"])
            self.running[g] += bool(s["running"])
        return done

    def _record(self) -> Dict[str, Any]:
        n = float(self.n)
        return {"t": self.minute * 60.0, "energised": self.energised, **{k: v / n for k, v in self.sums.items()},
                "commanded": [c / n for c in self.commanded], "running": [r / n for r in self.running]}
