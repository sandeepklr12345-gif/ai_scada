"""The cooling monitor inside the simulator service (plan step 5). It advises; it never starts or stops a cooler or opens
a breaker, and an answer to its advisory changes nothing in the plant.

* **Model.** When the service starts, the engine's own transformer (the same seed, so the same hidden sensor offsets and
  meter gains) runs through the 14 days before the live start at 1-minute steps, with a daily dispatch, and the monitor
  is fitted to that healthy history, as each study run learns from its own first 14 days. The run is made outside the
  plant's lock. A model fitted on another transformer carries that transformer's offsets (plan section 14, step 3).
* **Thresholds.** The values frozen by the study (``models/simulated_transformer/cooling_thresholds.json``). Without
  that file the provisional values of ``config/simulated_transformer.json`` are used, and the view says so.
* **Input.** 1-minute means of the engine's readings and cooler signals (``MinuteMeans``), as the monitor takes them.
* **Advisory.** One per kind (cooling, cooler signal, sensor) while the monitor's status shows it, with its evidence. The
  operator accepts or rejects it; both are logged. It is withdrawn, or closed once answered, when the evidence clears.
* **Scoring.** Each configured cooling fault is an episode. Scoring pauses while oil or electrical faults are active. A detector's alarm episode (on after an hour off)
  that begins during a fault is its detection, or a repeat; one that begins in healthy monitored time is a false alarm.
  Time within ``SETTLE_AFTER_S`` of a cleared fault is neither, since the oil and the sums take hours to return.
"""

from __future__ import annotations

import copy
import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from scipy import stats

from scripts.simulator import transformer as X
from scripts.simulator import transformer_monitor as M
from scripts.simulator.engine import GT_TAGS, Engine, Refused
from scripts.simulator.transformer_maintenance import SpillForecast, ThermalOutlook

ROOT = Path(__file__).resolve().parents[2]
FROZEN = ROOT / "models" / "simulated_transformer" / "cooling_thresholds.json"
REPORT = ROOT / "reports" / "simulated_transformer" / "cooling_study.json"
PROTOCOL = ROOT / "config" / "transformer_cooling_protocol.json"
HISTORY_DAYS = 14
TUNED = ("cusum_h", "sensor_h", "lowered_top_oil_c", "lowered_winding_c")
EPISODE_GAP_S = 3600.0  # an alarm off for less than an hour continues its episode (the study's definition)
SETTLE_AFTER_S = 6 * 3600.0
KINDS = {M.CHECKS["cooling"]: "cooling", M.CHECKS["signal"]: "signal", M.CHECKS["sensor"]: "sensor"}
DECISIONS = {"accept": "ACCEPTED", "reject": "REJECTED"}
MAX_ADVICE, DAY_S = 100, 86400.0
FAULTS_TABLE, EPISODES_TABLE = "cooling_faults", "cooling_episodes"
NOTE = ("Simulated transformer only. The monitor was fitted on 14 days of this simulated unit's own healthy history and "
        "its thresholds were set on simulated tuning runs: it shows how well it reads this simulator, not a real transformer.")


def thresholds(path: Path = FROZEN) -> Tuple[Dict[str, float], Optional[str]]:
    """The study's frozen thresholds, or none and why."""
    try:
        chosen = json.loads(path.read_text(encoding="utf-8"))["chosen"]
        return {k: float(chosen[k]) for k in TUNED}, None
    except FileNotFoundError:
        return {}, f"{path.name} is missing, so the provisional thresholds are used"
    except (KeyError, ValueError, TypeError) as error:
        return {}, f"{path.name} could not be read ({error}), so the provisional thresholds are used"


def verdict(path: Path = REPORT) -> Optional[Dict[str, Any]]:
    """The study's verdict, as the screens show it."""
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return {"claim": r["claim"], "pass_rules": r["pass_rules"], "false_alarms": r["false_alarms"], "note": r["note"],
            "report": "reports/simulated_transformer/cooling_study.md"}


def own_transformer(cfg: Mapping[str, Any], seed: int, days: float = HISTORY_DAYS, gross_mw: float = 0.0) -> X.Transformer:
    """The engine's transformer ``days`` before the live start: the engine's own random stream gives it the same hidden
    offsets and meter gains (they are its first draws), with its own weather from then on."""
    c = copy.deepcopy(dict(cfg))
    c["air"]["start_day"] = c["air"]["start_day"] - days
    return X.Transformer(c, random.Random(f"transformer:{seed}"), clock_s=0.0, gross_mw=gross_mw, energised=True, on_grid=True)


def history(cfg: Mapping[str, Any], seed: int, days: float = HISTORY_DAYS, protocol_path: Path = PROTOCOL) -> List[Dict[str, Any]]:
    """The monitor's records of the transformer's 14 healthy days before the live start: the study's daily dispatch
    (``config/transformer_cooling_protocol.json``) with its ramp, no stops, 1-minute means with the engine's noise."""
    d = json.loads(protocol_path.read_text(encoding="utf-8"))["runs"]["dispatch"]
    load, noise = random.Random(f"history-load:{seed}"), random.Random(f"history-noise:{seed}")
    levels: Dict[int, Tuple[float, float, float]] = {}

    def target(t: float) -> float:
        day, hour = int(t // DAY_S), t / 3600.0 % 24.0
        if day not in levels:
            levels[day] = (load.uniform(*d["night_share"]), load.uniform(*d["day_share"]), load.uniform(*d["peak_share"]))
        night, mid, peak = levels[day]
        return d["rated_gross_mw"] * (night if hour < 6 or hour >= 23 else peak if 17 <= hour < 22 else mid)

    gross = target(0.0)
    gt = own_transformer(cfg, seed, days, gross)
    ramp, records, t = d["ramp_mw_per_min"], [], 0.0
    sd = {k: GT_TAGS[k][2] / math.sqrt(60.0) for k in M.READINGS}
    for _ in range(int(round(days * 1440))):
        t += 60.0
        gross += max(-ramp, min(ramp, target(t) - gross))
        gt.advance(60.0, t, gross, True, True)
        reading = gt.instruments()
        records.append({"t": t - days * DAY_S, "energised": True, "commanded": [float(c) for c in gt.commanded],
                        "running": [float(g) for g in gt.running], **{k: reading[k] + noise.gauss(0.0, sd[k]) for k in M.READINGS}})
    return records


def upper95(n: int, days: float) -> Optional[float]:
    return float(stats.chi2.ppf(0.95, 2 * (n + 1)) / 2.0 / days) if days > 0 else None


class Cooling:
    """The live monitor, its advisories and its scoring for one engine. Every method but ``prepare`` must be called
    under the runner's lock. ``enabled=False`` keeps it off (tests of other parts, and a service without it)."""

    def __init__(self, engine: Engine, seed: int, enabled: bool = True, frozen: Path = FROZEN, report: Path = REPORT) -> None:
        self.thermal_outlook = ThermalOutlook()
        self.spill = SpillForecast(engine.gt_oil.cfg["access_area_warning_kg"])
        self.seed, self.gt_cfg = seed, engine.gt_cfg  # the engine's seed: its transformer's hidden offsets come from it
        self.missing: Optional[str] = None if enabled else "no cooling monitor is connected"
        self.fault: Optional[str] = None
        tuned, self.provisional = thresholds(frozen)
        self.cfg = copy.deepcopy(dict(engine.gt_cfg))
        self.cfg["monitor"] = {**self.cfg["monitor"], **tuned}
        self.study = verdict(report)
        self.monitor: Optional[M.Monitor] = None
        self.means = M.MinuteMeans(int(self.cfg["groups"]))
        self.view: Optional[Dict[str, Any]] = None
        self.advice: List[Dict[str, Any]] = []
        self.next_id = 1
        self.outbox: List[Tuple[str, Dict[str, Any]]] = []
        # scoring
        self.open_faults: Dict[str, Dict[str, Any]] = {}
        self.minute_has_other_fault = False
        self.minute_extrapolated = False
        self.other_transformer_fault = False
        self.cleared_s = -math.inf
        self.last_on: Dict[str, float] = {d: -math.inf for d in M.DETECTORS}
        self.healthy_minutes = 0
        self.false_alarms = {d: 0 for d in M.DETECTORS}

    # ---- the model, made outside the lock

    @property
    def needs_model(self) -> bool:
        return self.missing is None and self.fault is None and self.monitor is None

    def prepare(self) -> M.ThermalModel:
        return M.fit(history(self.gt_cfg, self.seed), self.cfg)

    def ready(self, model: M.ThermalModel) -> None:
        self.monitor = M.Monitor(model, self.cfg)

    # ---- once per engine step

    def watch(self, e: Engine) -> None:
        self.spill.update(e.clock_s, e.tags.get("gt_access_area_oil_kg"))
        if e.gt is None or self.missing:
            return
        record = self.means.add(e.clock_s, e.gt_energised, e.tags, e.gt.groups())
        # A completed record belongs to the preceding minute. Apply this tick's
        # fault transitions only after scoring that record.
        if record is not None:
            if self.monitor is not None:
                if self.minute_extrapolated:
                    view = self.monitor.update_signal_only(record)
                else:
                    view = self.monitor.update(record)
                    if not self.minute_has_other_fault:
                        self._score(e, view)
                self.view = view
                self._advise(e, view)
            self.minute_has_other_fault = False
            self.minute_extrapolated = False
        self.minute_extrapolated |= e.gt_oil.thermal_model_extrapolated
        low, high = self.cfg["monitor"]["ranges"]["gt_winding_c"]
        valid = (e.gt_energised and not self.minute_extrapolated and self.fault is None
                 and self.view is not None and self.view["status"] in ("NORMAL", "COOLING_WARNING")
                 and self.view.get("expected_top_oil_c") is not None
                 and self.view["detectors"].get("sensor") is None
                 and low <= e.tags.get("gt_winding_c", math.nan) <= high)
        self.thermal_outlook.update(e.clock_s, e.tags.get("gt_ageing_rate"), valid)
        self._faults(e)
        self.minute_has_other_fault |= self.other_transformer_fault

    def _faults(self, e: Engine) -> None:
        transformer_faults = e.faults.keys() & self.gt_cfg["faults"].keys()
        active = transformer_faults & e.cooling_fault_ids
        other = bool(transformer_faults - active)
        if self.other_transformer_fault and not other:
            self.cleared_s = e.clock_s
        self.other_transformer_fault = other
        for f in active - set(self.open_faults):
            self.open_faults[f] = {"fault": f, "on_s": e.clock_s, **{f"{d.lower()}_s": None for d in M.DETECTORS}}
        for f in set(self.open_faults) - active:
            row = self.open_faults.pop(f)
            self.outbox.append((FAULTS_TABLE, {**row, "off_s": e.clock_s}))
            self.cleared_s = e.clock_s

    def _score(self, e: Engine, view: Mapping[str, Any]) -> None:
        # Oil and electrical fault periods cannot establish cooling detection or healthy exposure.
        if self.other_transformer_fault:
            return
        t = view["t"]
        monitored = view["model"] is not None and view["status"] != "INSUFFICIENT_EVIDENCE"
        healthy = monitored and not self.open_faults and t - self.cleared_s >= SETTLE_AFTER_S
        self.healthy_minutes += healthy
        for d in M.DETECTORS:
            if view["detectors"][d] is None:
                continue
            # A fault's delay is the detector's first alarm while the fault is on, whether or not that alarm begins
            # a new episode: an alarm that came back within the hour still found this fault.
            fresh = [r for r in self.open_faults.values() if r[f"{d.lower()}_s"] is None]
            for r in fresh:
                r[f"{d.lower()}_s"] = t
            begins = t - self.last_on[d] > EPISODE_GAP_S
            self.last_on[d] = t
            if not begins:
                continue
            kind, fault, delay = None, None, None
            if self.open_faults:
                first = min(fresh, key=lambda r: r["on_s"]) if fresh else min(self.open_faults.values(), key=lambda r: r["on_s"])
                kind, fault, delay = ("DETECTION" if fresh else "REPEAT"), first["fault"], t - first["on_s"]
            elif healthy:
                kind = "FALSE"
                self.false_alarms[d] += 1
            elif monitored:
                kind = "AFTER_FAULT"
            if kind:
                self.outbox.append((EPISODES_TABLE, {"clock_s": t, "detector": d, "kind": kind, "fault": fault, "delay_s": delay}))

    # ---- advisories

    def _current(self, kind: str) -> List[Dict[str, Any]]:
        return [a for a in self.advice if a["kind"] == kind and a["status"] in ("OPEN", "ACCEPTED", "REJECTED")]

    def _advise(self, e: Engine, view: Mapping[str, Any]) -> None:
        shown = KINDS.get(view["check"]) if view["check"] else None
        for kind in set(KINDS.values()) - {shown}:
            for a in self._current(kind):
                was_open = a["status"] == "OPEN"
                a["status"], a["closed"] = ("WITHDRAWN" if was_open else "CLOSED"), view.get("reason") or "the evidence has cleared"
                e.note("ADVICE", f"Cooling advisory {a['id']} {a['status'].lower()}: {a['closed']}")
        if shown is None or self._current(shown):
            return
        evidence = {k: (round(v, 2) if isinstance(v, float) else v) for k, v in view.items()
                    if k in ("measured_top_oil_c", "expected_top_oil_c", "measured_winding_c", "measured_gradient_k", "expected_gradient_k",
                             "loading_pct", "air_c", "commanded", "running", "since_t")}
        evidence["band_c"] = [round(v, 2) for v in view["band_c"]] if view["band_c"] else None
        evidence["detectors"] = {d: s for d, s in view["detectors"].items() if s is not None}
        text = f"{view['status'].replace('_', ' ').capitalize()}: check {view['check'][0].lower()}{view['check'][1:]}"
        self.advice.append({"id": self.next_id, "kind": shown,"status_shown": view["status"], "component": M.COMPONENT,
                            "text": text, "raised_s": round(e.clock_s, 1), "evidence": evidence, "status": "OPEN",
                            "decided_by": None, "decided_s": None, "closed": None})
        self.advice = [a for i, a in enumerate(self.advice) if a["status"] == "OPEN" or i >= len(self.advice) - MAX_ADVICE]
        e.note("ADVICE", f"Cooling advisory {self.next_id}: {text}")
        self.next_id += 1

    def decide(self, e: Engine, operator: str, args: Mapping[str, Any]) -> str:
        """The operator's answer. It changes nothing in the plant and leaves the monitor's evidence as it is."""
        if set(args) != {"advice", "decision"}:
            raise Refused("'cooling_advice' takes advice, decision")
        wanted, decision = args["advice"], args["decision"]
        if not isinstance(decision, str) or decision not in DECISIONS:
            raise Refused("decision must be accept or reject")
        a = next((a for a in self.advice if a["id"] == wanted and not isinstance(wanted, bool)), None)
        if a is None:
            raise Refused(f"no cooling advisory {wanted!r}"[:80])
        if a["status"] != "OPEN":
            raise Refused(f"cooling advisory {a['id']} is already {a['status'].lower()}")
        a["status"], a["decided_by"], a["decided_s"] = DECISIONS[decision], operator, round(e.clock_s, 1)
        text = f"Cooling advisory {a['id']} {DECISIONS[decision].lower()} by {operator}: {a['text']}"
        e.note("ADVICE", text)
        return text + ". Nothing in the plant was changed"

    def drain(self) -> List[Tuple[str, Dict[str, Any]]]:
        out, self.outbox = self.outbox, []
        return out

    # ---- views

    def state(self) -> str:
        if self.missing:
            return self.missing
        if self.fault:
            return f"the monitor stopped ({self.fault})"
        if self.monitor is None:
            return f"fitting the model on {HISTORY_DAYS} days of this unit's healthy history"
        return "ready"

    def model_view(self) -> Optional[Dict[str, Any]]:
        if self.monitor is None or self.monitor.model is None:
            return None
        m = self.monitor.model
        return {"basis": f"Fitted when the service started, on {HISTORY_DAYS} days of this simulated unit's own healthy history ({m.minutes} minutes)",
                "rise_k": round(m.rise_k, 2), "oil_tau_min": round(m.oil_tau_min, 1), "air_offset_k": round(m.air_offset_k, 2),
                "sigma_k": round(m.sigma_k, 3), "gradient_k": round(m.gradient_k, 2), "gradient_sigma_k": round(m.gradient_sigma_k, 3)}

    def show(self, e: Engine) -> Dict[str, Any]:
        mon = self.cfg["monitor"]
        return {"note": NOTE, "monitor": self.state(), "energised": e.gt_energised,
                "spill_forecast": self.spill.view(e.clock_s),
                "thermal_outlook": self.thermal_outlook.view(e.clock_s),
                "previous_interruptions": list(e.previous_transformer_interruptions),
                "latest_interruption": e.transformer_outage_view(),
                "thermal_model_extrapolated": e.gt_oil.thermal_model_extrapolated,
                "readings": {k: round(e.tags[k], 3) for k in GT_TAGS if k in e.tags},
                "groups": e.gt.groups() if e.gt is not None else [], "view": self.view, "model": self.model_view(),
                "thresholds": {**{k: mon[k] for k in TUNED + ("cusum_k", "sensor_k", "band_z")},
                               "source": "frozen by the study" if not self.provisional else "provisional", "why": self.provisional},
                "study": self.study, "advice": self.advice[::-1]}

    def scores(self, faults: Sequence[Mapping[str, Any]], episodes: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """This run's live record: each fault episode with each detector's delay, and the false alarms in healthy time."""
        days = self.healthy_minutes / 1440.0
        rows = [dict(r) for r in faults] + [{**r, "off_s": None} for r in self.open_faults.values()]
        return {"healthy_days": round(days, 3),
                "false_alarms": {d: {"count": n, "upper95_per_day": upper95(n, days)} for d, n in self.false_alarms.items()},
                "faults": [{"fault": r["fault"], "on_s": r["on_s"], "off_s": r["off_s"],
                            "delay_s": {d: (None if r[f"{d.lower()}_s"] is None else r[f"{d.lower()}_s"] - r["on_s"]) for d in M.DETECTORS}}
                           for r in sorted(rows, key=lambda r: r["on_s"])],
                "episodes": [{k: r[k] for k in ("clock_s", "detector", "kind", "fault", "delay_s")} for r in episodes][-200:],
                "definitions": {"episode": "An alarm that was off for less than an hour continues its episode.",
                                "detection": "The first episode of a detector that begins while a cooling fault is active. Periods with oil or electrical faults are excluded. A fault's delay is the detector's first alarm while it is on, even when that alarm continues an earlier episode.",
                                "false_alarm": f"An episode that begins in healthy monitored time: no fault on, and none cleared in the last {SETTLE_AFTER_S / 3600:g} h."}}
