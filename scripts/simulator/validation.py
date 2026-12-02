"""Every AI output of the simulated plant, checked against what the plant then did. Read-only: nothing here acts.

``GET /sim/validation`` (see ``service.py``) scores the current run of the service, one section per AI output:

* forecasts (layer 1): each forecast of a value 2, 10 or 30 minutes ahead against the 2-minute mean of that value when
  its time came, next to persistence (the 2-minute mean at issue, held) on the same forecasts;
* machine estimates (layer 2): the remaining running hours and the outage chance within 168 and 720 running hours,
  from the AI and from the hours baseline, against the hour the machine then failed. A life that ends in maintenance
  says only that the machine lasted at least that long;
* maintenance proposals (layer 3): whether the machine failed within the proposal's window (168 running hours for NOW,
  720 for SOON), and how many failures came without a proposal;
* forecast warnings (layer 3): whether the value crossed the alarm limit within the warned minutes, and how many
  crossings came without a warning.

The truth is the simulator's own readings and wear clock: these scores say how well the AI reads this simulator, not a
real plant. Consecutive outputs overlap (one failing machine is behind many estimates), so the counts of independent
outcomes (lives ended, crossings) are given next to every score. Descriptive only: no pass mark is declared here.

``Tracker`` is called under the runner's lock and only queues rows; ``drain`` hands them to the store outside it.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from scripts.simulator.engine import RUNNING, Engine
from scripts.simulator.forecast import HORIZONS, TARGETS
from scripts.simulator.wear import MACHINES

MIN_PAIRS = 30
OUTAGE_HOURS = (168, 720)
WINDOW_H = {"NOW": 168, "SOON": 720}
WARN_LOOKBACK_S = max(HORIZONS) * 60  # a crossing counts as warned when a warning for its alarm was raised this long before
ESTIMATE_EVERY_H = 1.0  # one machine estimate kept per running hour of each machine
LOWER, NOT_LOWER, TOO_FEW = "LOWER_ERROR_THAN_BASELINE", "NOT_LOWER_ERROR_THAN_BASELINE", "TOO_FEW"
NOTE = ("Checked against the simulator's own readings and wear clock: it says how well the AI reads this simulator, not a "
        "real plant. Consecutive outputs overlap, so the number of independent outcomes is given with every score. "
        "Descriptive only, no declared pass mark.")


def _past(op: str, limit: float) -> Callable[[float], bool]:
    return (lambda v: v > limit) if op == ">" else (lambda v: v < limit)


class Tracker:
    """Follows one engine and queues (table, row) pairs for the store."""

    def __init__(self, alarms: Iterable[Mapping[str, Any]]) -> None:
        self.alarms = {a["id"]: {**a, "past": _past(a["op"], a["limit"])} for a in alarms if a["tag"] in TARGETS}
        self.outbox: List[Tuple[str, Dict[str, Any]]] = []
        self.life = {m: 0 for m in MACHINES}
        self.ended = {m: False for m in MACHINES}
        self.kept_at: Dict[str, float] = {}
        self.advice_seen = 0
        self.warned: Dict[str, Dict[str, Any]] = {}  # active warnings by alarm id
        self.waiting: List[Dict[str, Any]] = []  # warnings whose outcome is not known yet
        self.last_warned: Dict[str, float] = {}
        self.was_past: Dict[str, bool] = {}

    def drain(self) -> List[Tuple[str, Dict[str, Any]]]:
        out, self.outbox = self.outbox, []
        return out

    # ---- machine lives (once per engine step)

    def step(self, e: Engine) -> None:
        for m, v in e.machines.items():
            closed = v["failed"] or v["maintenance_hours_left"] is not None
            if closed and not self.ended[m]:
                self.ended[m] = True
                self.outbox.append(("machine_lives", {"machine": m, "life": self.life[m], "clock_s": e.clock_s,
                                                      "end_hours": v["service_hours"], "how": "FAILED" if v["failed"] else "MAINTENANCE"}))
            elif not closed and self.ended[m]:
                self.ended[m], self.life[m] = False, self.life[m] + 1
                self.kept_at.pop(m, None)

    # ---- forecasts (layer 1), each when its time comes

    def forecast(self, issued_s: float, tag: str, minutes: int, f: Mapping[str, float], truth: float) -> None:
        self.outbox.append(("forecast_checks", {"issued_s": issued_s, "tag": tag, "minutes": minutes, "ai": f["ai"], "ai_low": f["ai_low"],
                                                "ai_high": f["ai_high"], "persistence": f["persistence"], "truth": truth}))

    # ---- machine estimates and proposals (layers 2 and 3)

    def estimates(self, e: Engine, found: Mapping[str, Mapping[str, Any]], advice: Sequence[Mapping[str, Any]]) -> None:
        for m, one in found.items():
            v = e.machines[m]
            if self.ended[m] or v["service_hours"] - self.kept_at.get(m, -math.inf) < ESTIMATE_EVERY_H:
                continue
            self.kept_at[m] = v["service_hours"]
            models = one.get("check") or {"ai" if one["basis"] == "AI" else "hours": {"remaining": one["remaining"], "chance": one["chance"]}}
            row: Dict[str, Any] = {"machine": m, "life": self.life[m], "clock_s": e.clock_s, "hours": v["service_hours"], "basis": one["basis"]}
            for name in ("ai", "hours"):
                part = models.get(name)
                r, c = (part["remaining"], part["chance"]) if part else ({}, {})
                row.update({f"{name}_low": r.get("low"), f"{name}_mid": r.get("middle"), f"{name}_high": r.get("high"),
                            **{f"{name}_c{h}": c.get(str(h)) for h in OUTAGE_HOURS}})
            self.outbox.append(("machine_estimates", row))
        for a in advice:
            if a["id"] > self.advice_seen:
                self.advice_seen = a["id"]
                m = a["machine"]
                self.outbox.append(("advice_checks", {"advice_id": a["id"], "machine": m, "life": self.life[m], "clock_s": a["raised_s"],
                                                      "hours": e.machines[m]["service_hours"], "level": a["level"], "basis": a["basis"]}))

    # ---- forecast warnings (layer 3)

    def warnings(self, clock_s: float, current: Sequence[Mapping[str, Any]]) -> None:
        now = {w["id"]: w for w in current}
        for alarm, w in now.items():
            if alarm not in self.warned:
                self.last_warned[alarm] = clock_s
                self.waiting.append({"alarm": alarm, "tag": w["tag"], "minutes": w["minutes"], "clock_s": clock_s, "due_s": clock_s + w["minutes"] * 60})
        self.warned = dict(now)

    def sample(self, clock_s: float, row: Mapping[str, float], running: bool, forecasting: bool) -> None:
        """Every recorded sample (10 s): settles warnings and finds alarm-limit crossings."""
        still = []
        for w in self.waiting:
            a = self.alarms.get(w["alarm"])
            outcome = ("CROSSED" if a and a["past"](row[w["tag"]]) else "CUT" if not running else "NOT_CROSSED" if clock_s > w["due_s"] else None)
            if outcome is None:
                still.append(w)
            else:
                self.outbox.append(("warning_checks", {**{k: w[k] for k in ("alarm", "tag", "minutes", "clock_s")}, "outcome": outcome, "settled_s": clock_s}))
        self.waiting = still
        if not running:
            self.was_past.clear()
            return
        for alarm, a in self.alarms.items():
            past = a["past"](row[a["tag"]])
            if past and self.was_past.get(alarm) is False and forecasting:
                warned = self.last_warned.get(alarm, -math.inf) >= clock_s - WARN_LOOKBACK_S
                self.outbox.append(("alarm_crossings", {"alarm": alarm, "tag": a["tag"], "clock_s": clock_s, "warned": int(warned)}))
            self.was_past[alarm] = past


# --------------------------------------------------------------------------
# scoring (pure functions of the stored rows)
# --------------------------------------------------------------------------

def _compare(model: Optional[float], baseline: Optional[float]) -> str:
    return TOO_FEW if model is None or baseline is None else LOWER if model < baseline else NOT_LOWER


def _skill(model: Optional[float], baseline: Optional[float]) -> Optional[float]:
    return None if model is None or not baseline else 1 - model / baseline


def forecast_scores(aggregates: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """One entry per value and horizon, from the store's sums (``Store.forecast_sums``)."""
    got = {(a["tag"], a["minutes"]): a for a in aggregates}
    out = []
    for tag in TARGETS:
        for h in HORIZONS:
            a, entry = got.get((tag, h)), {"tag": tag, "minutes": h, "n": 0, "ai": None, "persistence": None, "inside_ai": None,
                                           "rmse_skill": None, "comparison": TOO_FEW}
            if a:
                entry["n"] = a["n"]
            if a and a["n"] >= MIN_PAIRS:
                ai = {"mae": a["ai_mae"], "rmse": math.sqrt(a["ai_mse"]), "bias": a["ai_bias"]}
                held = {"mae": a["p_mae"], "rmse": math.sqrt(a["p_mse"]), "bias": a["p_bias"]}
                entry.update(ai=ai, persistence=held, inside_ai=a["inside"], rmse_skill=_skill(ai["rmse"], held["rmse"]),
                             comparison=_compare(ai["rmse"], held["rmse"]) if held["rmse"] else NOT_LOWER)
            out.append(entry)
    return out


def _span(row: Mapping[str, Any], ends: Mapping[Tuple[str, int], Mapping[str, Any]], current: Mapping[str, Tuple[int, float]]) -> Tuple[Optional[str], Optional[float]]:
    """How the row's life ended (FAILED, MAINTENANCE or None while it runs) and the running hours seen after the row."""
    end = ends.get((row["machine"], row["life"]))
    if end:
        return end["how"], end["end_hours"] - row["hours"]
    life, hours = current.get(row["machine"], (None, None))
    return None, (hours - row["hours"]) if life == row["life"] else None


def _outcome(how: Optional[str], seen: Optional[float], window: float) -> Optional[int]:
    """1 if the machine failed within ``window`` running hours, 0 if it ran that long without failing, None if not known."""
    if seen is None:
        return None
    if how == "FAILED" and seen <= window:
        return 1
    return 0 if seen >= window else None


def machine_scores(estimates: Sequence[Mapping[str, Any]], lives: Sequence[Mapping[str, Any]], current: Mapping[str, Tuple[int, float]],
                   cap: Optional[float]) -> List[Dict[str, Any]]:
    """Per machine: the remaining-hours error and range coverage on lives that ended in failure, and the Brier score of
    the outage chance where its outcome is known, for the AI and the hours baseline on the same rows."""
    ends = {(r["machine"], r["life"]): r for r in lives}
    out = []
    for m in MACHINES:
        rows = [r for r in estimates if r["machine"] == m]
        failed_lives = sum(1 for r in lives if r["machine"] == m and r["how"] == "FAILED")
        entry: Dict[str, Any] = {"machine": m, "estimates": len(rows), "lives_failed": failed_lives,
                                 "lives_maintained": sum(1 for r in lives if r["machine"] == m and r["how"] == "MAINTENANCE")}
        spans = [_span(r, ends, current) for r in rows]
        remaining: Dict[str, Any] = {}
        known = [(r, min(seen, cap) if cap else seen) for r, (how, seen) in zip(rows, spans)
                 if how == "FAILED" and r["ai_mid"] is not None and r["hours_mid"] is not None]
        for name in ("ai", "hours"):
            pairs = known
            remaining[name] = None if len(pairs) < MIN_PAIRS else {
                "n": len(pairs), "mae_hours": sum(abs(r[f"{name}_mid"] - t) for r, t in pairs) / len(pairs),
                "inside": sum(r[f"{name}_low"] <= t <= r[f"{name}_high"] for r, t in pairs) / len(pairs)}
        entry["remaining"] = {**remaining, "n_rows": len(known),
                              "comparison": _compare(*(remaining[k]["mae_hours"] if remaining[k] else None for k in ("ai", "hours")))}
        chance = {}
        for h in OUTAGE_HOURS:
            seen_rows = [(r, y) for r, (how, seen) in zip(rows, spans) if (y := _outcome(how, seen, h)) is not None]
            both = [(r, y) for r, y in seen_rows if r[f"ai_c{h}"] is not None and r[f"hours_c{h}"] is not None]
            events = sum(y for _, y in both)
            ok = len(both) >= MIN_PAIRS and 0 < events < len(both)
            brier = {k: sum((r[f"{k}_c{h}"] - y) ** 2 for r, y in both) / len(both) if ok else None for k in ("ai", "hours")}
            chance[str(h)] = {"n": len(both), "failed_within": events, "brier_ai": brier["ai"], "brier_hours": brier["hours"],
                              "mean_ai": sum(r[f"ai_c{h}"] for r, _ in both) / len(both) if ok else None,
                              "brier_skill": _skill(brier["ai"], brier["hours"]), "comparison": _compare(brier["ai"], brier["hours"])}
        entry["chance"] = chance
        out.append(entry)
    return out


def advice_scores(proposals: Sequence[Mapping[str, Any]], lives: Sequence[Mapping[str, Any]], current: Mapping[str, Tuple[int, float]]) -> Dict[str, Any]:
    """Each proposal's outcome, and the failures no proposal came before."""
    ends = {(r["machine"], r["life"]): r for r in lives}
    counts = {level: {"CONFIRMED": 0, "NOT_CONFIRMED": 0, "CUT_BY_MAINTENANCE": 0, "PENDING": 0} for level in WINDOW_H}
    for p in proposals:
        how, seen = _span(p, ends, current)
        y = _outcome(how, seen, WINDOW_H[p["level"]])
        state = "CONFIRMED" if y == 1 else "NOT_CONFIRMED" if y == 0 else "CUT_BY_MAINTENANCE" if how == "MAINTENANCE" else "PENDING"
        counts[p["level"]][state] += 1
    warned_lives = {(p["machine"], p["life"]) for p in proposals}
    failures = [r for r in lives if r["how"] == "FAILED"]
    for level, c in counts.items():
        settled = c["CONFIRMED"] + c["NOT_CONFIRMED"]
        c["confirmed_share"] = c["CONFIRMED"] / settled if settled else None
    return {"levels": counts, "failures": len(failures), "failures_with_proposal": sum((r["machine"], r["life"]) in warned_lives for r in failures)}


def warning_scores(warnings: Sequence[Mapping[str, Any]], crossings: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    settled = [w for w in warnings if w["outcome"] != "CUT"]
    crossed = sum(w["outcome"] == "CROSSED" for w in settled)
    return {"warnings": len(warnings), "crossed": crossed, "not_crossed": len(settled) - crossed, "cut": len(warnings) - len(settled),
            "crossed_share": crossed / len(settled) if settled else None,
            "crossings": len(crossings), "crossings_warned": sum(c["warned"] for c in crossings),
            "warned_share": sum(c["warned"] for c in crossings) / len(crossings) if crossings else None}
