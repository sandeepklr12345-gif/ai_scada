"""AI layer 3, decision support: what the AI proposes about the running simulated plant, and what the operator answers.

It reads layer 2 (outage analysis, ``outage_ai.py``) for maintenance proposals and layer 1 (forecasting, ``forecast.py``)
for warnings that a forecast crosses an alarm limit.

It reads the one-minute mean of the readings, as the training data did, and only while the unit runs at a settled load:
starts, stops and ramps were not in that data. Where the AI did not pass its declared test, the hours baseline is shown
instead and says so. It never sends a command: a proposal is accepted or rejected by the operator, and both are logged.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Mapping, Optional

import numpy as np

from scripts.simulator.engine import RUNNING, TAGS, Engine, Refused
from scripts.simulator.forecast import HORIZONS, TARGETS, Forecaster
from scripts.simulator.lives import INPUTS, MEAN_OF
from scripts.simulator.outage_ai import MODEL, NOTE, REPORT, load_model
from scripts.simulator.wear import MACHINES

SETTLE_S, LOAD_MOVED_MW = 1200, 10.0  # three times the slowest lag of the plant (generator winding, 400 s)
LIKELY, CONFIRM, MAX_REASONS, SMALLEST_REASON_H, MAX_ADVICE = 0.5, 3, 3, 50.0, 100
OWN_READINGS = {  # a reason is looked for among the machine's own readings; the estimate itself uses all of them
    "boiler": ("feedwater_mismatch", "feedwater_flow", "steam_flow", "coal_flow", "spray_flow", "steam_temperature"),
    "turbine": ("turbine_vibration", "turbine_bearing_temperature", "turbine_speed"),
    "generator": ("generator_winding_temperature",),
    "pump": ("pump_vibration", "pump_current", "feedwater_flow"),
    "condenser": ("condenser_pressure",),  # not the cooling water: it follows the weather
    "mill": ("mill_vibration", "mill_current", "coal_flow"),
}
LEVELS = ("NONE", "SOON", "NOW")
DECISIONS = {"accept": "ACCEPTED", "reject": "REJECTED"}
LIMITS = {
    "reading": f"One-minute mean, at a load that has not moved more than {LOAD_MOVED_MW:g} MW for {SETTLE_S // 60} minutes of simulation time.",
    "proposal": f"SOON when an outage in 30 running days is at least {LIKELY:.0%} likely or the middle estimate is under 720 h; NOW at 7 days or 168 h. It must hold for {CONFIRM} readings. These limits are assumptions.",
    "forecast_warning": "A warning when a forecast of layer 1 passes an alarm limit that the value has not reached yet, at the nearest horizon, only where the AI passed its test for that tag and horizon. It proposes nothing and sends nothing.",
    "reasons": "Each of the machine's own readings is put back to its usual value at this load, one at a time; the effect is the change in the estimate, and effects do not add up. Cooling water is not named as a reason because it follows the weather. Usual is the median in the training data while the machine was far from its end.",
}


class Oracle:
    """The fixed model with its verdicts. ``missing`` says why there is none."""

    def __init__(self, model: Optional[Path] = MODEL, report: Path = REPORT) -> None:
        self.missing: Optional[str] = None if model else "no model is connected"
        self.verdicts: Dict[str, str] = {}
        self.tests: Dict[str, Any] = {}
        if model is None:
            return
        try:
            results = json.loads(report.read_text(encoding="utf-8"))
            self.bundle = load_model(model, results["model_sha256"])
            if self.bundle["inputs"] != INPUTS:
                raise ValueError("the model reads other inputs")
            self.verdicts = {m: results["machines"][m]["verdict"] for m in MACHINES}
            self.tests = {m: {k: v for k, v in results["machines"][m].items() if k != "verdict"} for m in MACHINES}
            self.cap = float(self.bundle["cap_hours"])
        except FileNotFoundError as error:
            self.missing = f"not trained or not tested yet ({Path(error.filename).name} is missing)"
        except Exception as error:
            self.missing = f"the model could not be loaded ({error})"

    def assess(self, readings: Mapping[str, float], hours: Mapping[str, float]) -> Dict[str, Dict[str, Any]]:
        x = np.array([[readings[t] for t in INPUTS]])
        return {m: self._one(m, x, hours[m]) for m in hours}

    def _one(self, machine: str, x: np.ndarray, hours: float) -> Dict[str, Any]:
        parts, use_ai = self.bundle["machines"][machine], self.verdicts[machine] != "FAILED"
        check = {"ai": self._estimate(parts["ai"], x), "hours": self._estimate(parts["hours"], np.array([[hours]]))}  # both, for validation.py
        shown = check["ai" if use_ai else "hours"]
        return {"basis": "AI" if use_ai else "HOURS", **shown, "check": check,
                "reasons": self._reasons(machine, parts, x, shown["remaining"]["middle"]) if use_ai else []}

    def _estimate(self, model: Any, table: np.ndarray) -> Dict[str, Any]:
        low, mid, high = model.remaining(table)[0]
        return {"remaining": {"low": round(low), "middle": round(mid), "high": round(high), "at_cap": bool(high >= self.cap)},
                "chance": {str(h): round(float(c), 4) for h, c in zip(self.bundle["outage_hours"], model.outage(table)[0])}}

    def _reasons(self, machine: str, parts: Mapping[str, Any], x: np.ndarray, mid: float) -> List[Dict[str, Any]]:
        usual = parts["usual"][np.digitize(x[0, INPUTS.index("power")], self.bundle["load_bins"])]
        tags = [i for i, t in enumerate(INPUTS) if t in OWN_READINGS[machine] and np.isfinite(usual[i])]
        if mid >= self.cap or not tags:
            return []
        trial = np.repeat(x, len(tags), axis=0)
        trial[np.arange(len(tags)), tags] = usual[tags]
        gain = parts["ai"].hours[1].predict(trial).clip(0.0, self.cap) - mid
        best = [k for k in np.argsort(-gain) if gain[k] >= SMALLEST_REASON_H][:MAX_REASONS]
        return [{"tag": INPUTS[tags[k]], "title": TAGS[INPUTS[tags[k]]][1], "unit": TAGS[INPUTS[tags[k]]][0], "value": round(float(x[0, tags[k]]), 2),
                 "usual": round(float(usual[tags[k]]), 2), "hours": round(float(gain[k]))} for k in best]


def level_of(found: Mapping[str, Any]) -> str:
    chance, mid = found["chance"], found["remaining"]["middle"]
    return "NOW" if chance["168"] >= LIKELY or mid < 168 else "SOON" if chance["720"] >= LIKELY or mid < 720 else "NONE"


class Advisor:
    """Watches one engine. Every method but ``compute`` must be called under the runner's lock."""

    def __init__(self, oracle: Oracle) -> None:
        self.oracle = oracle
        self.window: Deque[Dict[str, float]] = deque(maxlen=MEAN_OF)
        self.load: Optional[float] = None
        self.moving_until = float("-inf")
        self.found: Dict[str, Dict[str, Any]] = {}
        self.read_at: Optional[float] = None
        self.fault: Optional[str] = None
        self.advice: List[Dict[str, Any]] = []
        self.held: Dict[str, List[str]] = {m: [] for m in MACHINES}
        self.next_id = 1
        self.warnings: List[Dict[str, Any]] = []

    # ---- reading the plant

    def watch(self, e: Engine) -> None:
        """Once per engine step."""
        if e.state != RUNNING:
            self.load, self.moving_until = None, e.clock_s + SETTLE_S
            self.window.clear()
            return
        if self.load is None or abs(e.load_target - self.load) > LOAD_MOVED_MW:
            if self.load is not None:
                self.moving_until = e.clock_s + SETTLE_S
                self.window.clear()
            self.load = e.load_target
        if e.clock_s >= self.moving_until:
            self.window.append(e.tags)

    def blocked(self, e: Engine) -> Optional[str]:
        """Why there is no new reading now."""
        if self.oracle.missing:
            return self.oracle.missing
        if self.fault:
            return f"the AI stopped ({self.fault})"
        if e.state != RUNNING:
            return f"the unit is {e.state}; it is read only while it runs"
        if e.clock_s < self.moving_until:
            return f"the load has moved; {max(1, round((self.moving_until - e.clock_s) / 60))} min of simulation time until the readings have settled"
        if len(self.window) < MEAN_OF:
            return "collecting one minute of readings"
        return None

    def take(self, e: Engine) -> Optional[Dict[str, Any]]:
        """What the next reading needs, at most once per minute of simulation time."""
        if self.blocked(e) or (self.read_at is not None and e.clock_s - self.read_at < MEAN_OF):
            return None
        return {"clock_s": e.clock_s, "readings": {t: sum(r[t] for r in self.window) / len(self.window) for t in INPUTS},
                "hours": {m: v["service_hours"] for m, v in e.machines.items() if not v["failed"] and v["maintenance_hours_left"] is None}}

    def compute(self, job: Mapping[str, Any]) -> Dict[str, Any]:
        return self.oracle.assess(job["readings"], job["hours"])

    def put(self, e: Engine, job: Mapping[str, Any], found: Dict[str, Any]) -> None:
        self.read_at, self.found = job["clock_s"], found
        self.tidy(e)
        for machine in list(self.found):
            self._propose(e, machine, level_of(self.found[machine]))

    # ---- proposals

    def tidy(self, e: Engine) -> None:
        """A machine that failed or went into maintenance has no estimate, and its proposals are closed."""
        for m, v in e.machines.items():
            why = "the machine failed" if v["failed"] else "maintenance started" if v["maintenance_hours_left"] is not None else None
            if why:
                self.found.pop(m, None)
                self.held[m] = []
                for a in self._current(m):
                    self._close(e, a, "CLOSED", why)

    def _current(self, machine: str) -> List[Dict[str, Any]]:
        return [a for a in self.advice if a["machine"] == machine and a["status"] in ("OPEN", "ACCEPTED", "REJECTED")]

    def _close(self, e: Engine, a: Dict[str, Any], status: str, why: str) -> None:
        was_open, a["status"], a["closed"] = a["status"] == "OPEN", status, why
        if was_open:
            e.note("ADVICE", f"AI proposal {a['id']} {status.lower()}: {why}")

    def _propose(self, e: Engine, machine: str, level: str) -> None:
        held = self.held[machine] = (self.held[machine] + [level])[-CONFIRM:]
        if len(held) < CONFIRM:
            return
        steady, current = min(held, key=LEVELS.index), self._current(machine)
        if max(held, key=LEVELS.index) == "NONE":  # an unanswered proposal the readings no longer support
            for a in current:
                if a["status"] == "OPEN":
                    self._close(e, a, "WITHDRAWN", "the readings no longer support it")
            return
        if steady == "NONE" or any(LEVELS.index(a["level"]) >= LEVELS.index(steady) for a in current):
            return
        for a in current:
            self._close(e, a, "REPLACED", "the estimate became more urgent")
        cfg, found = e.cfg["machines"][machine], self.found[machine]
        days = 7 if steady == "NOW" else 30
        text = f"Plan a stop within {days} running days and do maintenance on the {cfg['title'].lower()} ({cfg['part']}), about {cfg['repair_hours']} h"
        self.advice.append({"id": self.next_id, "machine": machine, "title": cfg["title"], "level": steady, "text": text, "basis": found["basis"], "raised_s": round(e.clock_s, 1),
                            "remaining": found["remaining"], "chance": found["chance"], "reasons": found["reasons"], "status": "OPEN", "decided_by": None, "decided_s": None, "closed": None})
        self.advice = [a for i, a in enumerate(self.advice) if a["status"] == "OPEN" or i >= len(self.advice) - MAX_ADVICE]
        e.note("ADVICE", f"AI proposal {self.next_id}: {text}")
        self.next_id += 1

    def decide(self, e: Engine, operator: str, args: Mapping[str, Any]) -> str:
        """The operator's answer. It changes nothing in the plant."""
        if set(args) != {"advice", "decision"}:
            raise Refused("'advice' takes advice, decision")
        wanted, decision = args["advice"], args["decision"]
        if not isinstance(decision, str) or decision not in DECISIONS:
            raise Refused("decision must be accept or reject")
        a = next((a for a in self.advice if a["id"] == wanted and not isinstance(wanted, bool)), None)
        if a is None:
            raise Refused(f"no proposal {wanted!r}"[:80])
        if a["status"] != "OPEN":
            raise Refused(f"proposal {a['id']} is already {a['status'].lower()}")
        a["status"], a["decided_by"], a["decided_s"] = DECISIONS[decision], operator, round(e.clock_s, 1)
        text = f"AI proposal {a['id']} {DECISIONS[decision].lower()} by {operator}: {a['text']}"
        e.note("ADVICE", text)
        return text + ". Nothing in the plant was changed"

    # ---- forecasts (layer 1)

    def forecast(self, e: Engine, forecaster: Forecaster) -> None:
        """After each forecast: which alarm limits a passed forecast crosses before the value does. Onsets and ends are logged."""
        found: List[Dict[str, Any]] = []
        now = forecaster.latest["now"] if forecaster.latest else {}
        for alarm in e.cfg["alarms"]:
            tag = alarm["tag"]
            if tag not in TARGETS or tag not in now:
                continue
            past = (lambda v, a=alarm: v > a["limit"]) if alarm["op"] == ">" else (lambda v, a=alarm: v < a["limit"])
            if past(now[tag]):
                continue  # the alarm itself says it
            for minutes in HORIZONS:
                shown = forecaster.shown(tag, minutes)
                if shown and shown["source"] == "AI" and past(shown["point"]):
                    unit = TAGS[tag][0]
                    found.append({"id": alarm["id"], "tag": tag, "minutes": minutes, "limit": alarm["limit"], "point": round(shown["point"], 3),
                                  "low": round(shown["low"], 3), "high": round(shown["high"], 3), "severity": alarm["severity"],
                                  "text": f"{alarm['text']} forecast within {minutes} min: {shown['point']:.2f} {unit} against the limit {alarm['limit']:g} {unit}"})
                    break
        before, after = {w["id"] for w in self.warnings}, {w["id"] for w in found}
        for w in found:
            if w["id"] not in before:
                e.note("ADVICE", f"AI forecast warning: {w['text']}")
        for w in self.warnings:
            if w["id"] not in after:
                e.note("ADVICE", f"AI forecast warning ended: {w['text'].split(' forecast within')[0]}")
        self.warnings = found

    # ---- view

    def view(self, e: Engine) -> Dict[str, Any]:
        self.tidy(e)
        blocked = self.blocked(e)
        machines = []
        for m, v in e.machines.items():
            cfg = e.cfg["machines"][m]
            state = "FAILED" if v["failed"] else "IN MAINTENANCE" if v["maintenance_hours_left"] is not None else "IN SERVICE"
            machines.append({"id": m, "title": cfg["title"], "part": cfg["part"], "state": state, "service_hours": round(v["service_hours"], 1), "starts": v["starts"],
                             "maintenance_hours_left": None if v["maintenance_hours_left"] is None else round(v["maintenance_hours_left"], 1),
                             "repair_hours": cfg["repair_hours"], "verdict": self.oracle.verdicts.get(m), "test": self.oracle.tests.get(m), "estimate": self.found.get(m)})
        return {"note": NOTE, "limits": LIMITS, "missing": self.oracle.missing, "blocked": blocked, "read_at_s": self.read_at, "faults_active": bool(e.faults),
                "wear_factor": e.wear_factor, "speed": e.speed, "machines": machines, "advice": self.advice[::-1]}
