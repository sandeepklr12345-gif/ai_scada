"""The simulated unit: plant, loops, start/stop sequence, trips, alarms, faults, wear and operator commands.

Deterministic for a seed. No clock, thread, file or network is used here; ``service.py`` adds those. Every command goes
through ``command`` and is checked here, so no caller can bypass a limit or a trip.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from scripts.simulator import plant as P
from scripts.simulator import wear as W
from scripts.simulator.controls import AUTO, MANUAL, Loop

SETTINGS = Path(__file__).resolve().parents[2] / "config" / "simulated_plant.json"
RUNNING, STARTING, STOPPING, OFFLINE, TRIPPED = "RUNNING", "STARTING", "STOPPING", "OFFLINE", "TRIPPED"
ACTIVE, CLEARED = "ACTIVE", "CLEARED"
SEQUENCE_LOOPS = ("load", "pressure", "temperature")  # owned by the start/stop sequence when the unit is off the grid
FAULT_RAMP_S = {"tube_leak": 900.0, "bearing_wear": 900.0, "condenser_fouling": 900.0, "mill_blockage": 300.0, "sensor_drift": 600.0}
ONE_SHOT = {"load_rejection"}
CURES = {"boiler": ("tube_leak",), "turbine": ("bearing_wear", "stuck_governor"), "condenser": ("condenser_fouling",),
         "mill": ("mill_blockage",), "pump": ("stuck_feedwater",), "generator": ()}

TAGS: Dict[str, Tuple[str, str, float]] = {  # tag: (unit, title, noise standard deviation)
    "power": ("MW", "Generator power", 0.4), "load_target": ("MW", "Ramped load target", 0.0),
    "steam_pressure": ("MPa", "Steam pressure", 0.01), "steam_temperature": ("°C", "Steam temperature", 0.3),
    "steam_flow": ("t/h", "Steam flow", 3.0), "feedwater_flow": ("t/h", "Feedwater flow", 3.0),
    "feedwater_mismatch": ("t/h", "Feedwater minus steam, smoothed", 0.0), "drum_level": ("mm", "Drum level", 1.0),
    "coal_flow": ("t/h", "Coal flow", 0.8), "oxygen": ("%", "Flue gas O2", 0.03), "spray_flow": ("t/h", "Spray flow", 1.0),
    "condenser_pressure": ("kPa", "Condenser pressure (absolute)", 0.03), "cw_in": ("°C", "Cooling water in", 0.05),
    "cw_out": ("°C", "Cooling water out", 0.05), "turbine_speed": ("rpm", "Turbine speed", 0.5),
    "turbine_vibration": ("mm/s", "Turbine vibration", 0.08), "turbine_bearing_temperature": ("°C", "Turbine bearing temperature", 0.2),
    "generator_winding_temperature": ("°C", "Generator winding temperature", 0.3), "pump_vibration": ("mm/s", "Feedwater pump vibration", 0.06),
    "pump_current": ("A", "Feedwater pump current", 2.0), "mill_vibration": ("mm/s", "Coal mill vibration", 0.08),
    "mill_current": ("A", "Coal mill current", 0.5),
}

ACTIONS: Dict[str, List[str]] = {
    "setpoint": ["loop", "value"], "follow": ["loop"], "mode": ["loop", "mode"], "output": ["loop", "value"], "start": [], "stop": [],
    "emergency_stop": [], "reset_trip": [], "acknowledge": ["alarm"], "fault": ["fault", "on"], "maintenance": ["machine"],
    "speed": ["value"], "wear_factor": ["value"], "pause": ["on"],
}


class Refused(Exception):
    """A command the plant does not accept; the message is for the operator."""


def load_settings() -> Dict[str, Any]:
    return json.loads(SETTINGS.read_text(encoding="utf-8"))


class Engine:
    MEASURED = {"load": "power", "pressure": "steam_pressure", "temperature": "steam_temperature", "level": "drum_level",
                "oxygen": "oxygen", "vacuum": "condenser_pressure"}

    def __init__(self, seed: int = 1, power: float = 440.0, settings: Optional[Dict[str, Any]] = None,
                 on_event: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self.cfg = settings or load_settings()
        self.rng = random.Random(seed)
        self.on_event = on_event
        self.plant = P.Plant(power, self.cfg["physics"])
        self.clock_s = 0.0
        self.wear_hours = 0.0
        self.speed, self.wear_factor, self.paused = 1, 1, False
        self.state, self.stage, self.stage_s = RUNNING, None, 0.0
        self.first_out: Optional[Dict[str, Any]] = None
        self.load_target = power
        self.faults: Dict[str, float] = {}
        self._held: Dict[str, float] = {}
        self._timers: Dict[str, float] = {}
        self.alarms: Dict[str, Dict[str, Any]] = {}
        self.mismatch = 0.0
        self.seq = 0
        self.machines = {m: self._new_machine(m, used=True) for m in W.MACHINES}
        self.loops = self._new_loops(power)
        self.tags: Dict[str, float] = {}
        self._measure(1.0)
        for _ in range(1800):  # settle on the starting load before anyone looks
            self._step(1.0, settling=True)
        self.clock_s = 0.0

    # ---- construction

    def _new_machine(self, name: str, used: bool) -> Dict[str, Any]:
        rate = math.exp(self.rng.gauss(0.0, 0.25))
        damage = self.rng.uniform(0.1, 0.5) if used else 0.0
        return {"damage": damage, "rate": rate, "service_hours": damage * self.cfg["machines"][name]["life_hours"] / rate,
                "starts": 0, "failed": False, "maintenance_hours_left": None}

    def _new_loops(self, power: float) -> Dict[str, Loop]:
        steam, c = self.plant.steam, self.cfg["loops"]
        ox, pr = P.oxygen_curve(power), P.pressure_curve(power)
        coal = self.plant.coal
        return {
            "load": Loop("load", c["load"], power, steam / (P.STEAM_VALVE * pr) * 100, False, 1),
            "pressure": Loop("pressure", c["pressure"], pr, coal / P.COAL_MAX * 100, True, 1),
            "temperature": Loop("temperature", c["temperature"], 538.0, self.plant.spray / P.SPRAY_MAX * 100, False, -1),
            "level": Loop("level", c["level"], 0.0, self.plant.feed / P.FEED_MAX * 100, False, 1),
            "oxygen": Loop("oxygen", c["oxygen"], ox, coal * P.lambda_of(ox) / P.AIR_MAX * 100, True, 1),
            "vacuum": Loop("vacuum", c["vacuum"], 6.5, 70.0, False, -1),
        }

    # ---- one step

    def step(self, seconds: int = 1) -> None:
        for _ in range(seconds):
            self._step(1.0)

    def _step(self, dt: float, settling: bool = False) -> None:
        self.clock_s += dt
        self.stage_s += dt
        for fault in self.faults:
            self.faults[fault] += dt
        self._sequence(dt)
        self._control(dt)
        self.plant.advance(self._valves(), self._effects(), dt, self.clock_s)
        self._measure(dt)
        if not settling:
            self._age(dt)
            self._protect(dt)
            self._alarms(dt)

    def _fault_share(self, fault: str) -> float:
        return min(1.0, self.faults[fault] / FAULT_RAMP_S[fault]) if fault in self.faults else 0.0

    def _symptoms(self) -> Dict[str, float]:
        s = W.symptoms({m: v["damage"] for m, v in self.machines.items()})
        for machine, fault in (("boiler", "tube_leak"), ("turbine", "bearing_wear"), ("condenser", "condenser_fouling")):
            s[machine] = max(s[machine], self._fault_share(fault))
        return s

    def _effects(self) -> P.Effects:
        s = self._symptoms()
        return P.Effects(leak=120.0 * s["boiler"], fouling=s["condenser"], turbine=s["turbine"], generator=s["generator"], pump=s["pump"],
                         mill=s["mill"], mill_blockage=0.4 * self._fault_share("mill_blockage"))

    def _feedforward(self, loop: str) -> float:
        p = self.plant
        steam = P.steam_for(self.load_target, p.pressure, self.loops["temperature"].setpoint, p.condenser_pressure, p.cfg)
        if loop == "load":
            return steam / (P.STEAM_VALVE * max(p.pressure, 2.0)) * 100
        if loop == "pressure":
            return (P.coal_for(steam, p.pressure, self.loops["temperature"].setpoint, p.cfg)
                    + p.cfg["boiler_loss_kw_k"] * max(0.0, P.T.boiling_c(p.pressure*1000)-p.cfg["ambient_c"])
                    * 3.6 / (p.cfg["boiler_efficiency"]*p.cfg["fuel_lhv_kj_kg"])) / P.COAL_MAX * 100
        if loop == "temperature":
            return P.spray_for(p.steam + p.bypass, p.pressure, self.loops["temperature"].setpoint, p.cfg) / P.SPRAY_MAX * 100
        if loop == "level":
            return max(0.0, p.steam + p.bypass + p.relief + p.blowdown - p.spray) / P.FEED_MAX * 100
        if loop == "oxygen":
            return max(p.coal, 40.0) * P.lambda_of(self.loops["oxygen"].setpoint) / P.AIR_MAX * 100
        return 55.0

    def _control(self, dt: float) -> None:
        on_grid = self.state in (RUNNING, STOPPING) and self.plant.breaker
        if on_grid:
            goal = self.cfg["loops"]["load"]["setpoint_min"] if self.state == STOPPING else self.loops["load"].setpoint
            ramp = self.cfg["load_ramp_mw_per_min"] / 60.0 * dt
            self.load_target += min(ramp, max(-ramp, goal - self.load_target))
        for name, loop in self.loops.items():
            if loop.follow:
                loop.setpoint = P.pressure_curve(self.load_target) if name == "pressure" else P.oxygen_curve(self.load_target if on_grid else 280.0)
            measured = self.tags[self.MEASURED[name]]
            if name in SEQUENCE_LOOPS and not on_grid:
                if name == "temperature":
                    # Startup/bypass attemperation replaces the former forced
                    # 500 C off-grid temperature. Spray is real mass and energy.
                    p = self.plant
                    out = (P.STEAM_VALVE*self.loops["load"].output/100*p.pressure if p.turbine_latched else 0.0)
                    out += min(900.0,max(0.0,p.pressure-6.2)*400)+max(0.0,p.pressure-18.8)*3000+self._effects().leak
                    hot = P.T.state_pt(p.pressure,max(P.T.boiling_c(p.pressure*1000)+.01,p.free_temperature)).h
                    target = P.T.state_pt(p.pressure,500.0).h
                    cold = P.feed_state(p.pressure,p.cfg).h
                    spray = max(0.0,min(P.SPRAY_MAX,out*(hot-target)/max(1.0,hot-cold)))
                    loop.move_by_sequence(spray/P.SPRAY_MAX*100,dt)
                continue
            if name == "oxygen" and self.plant.coal < 5.0 and loop.mode == AUTO:
                loop.move_by_sequence(25.0, dt)
                continue
            if name == "load":  # the loop follows the ramped target, the operator sees the setpoint
                shown, loop.setpoint = loop.setpoint, self.load_target
                loop.step(measured, self._feedforward(name), dt)
                loop.setpoint = shown
            else:
                loop.step(measured, self._feedforward(name), dt)

    def _valves(self) -> Dict[str, float]:
        o = {k: v.output for k, v in self.loops.items()}
        valves = {"governor": o["load"], "coal": o["pressure"], "spray": o["temperature"], "feedwater": o["level"],
                  "damper": o["oxygen"], "cooling": o["vacuum"]}
        for fault, valve in (("stuck_governor", "governor"), ("stuck_feedwater", "feedwater")):
            if fault in self.faults:
                valves[valve] = self._held.setdefault(fault, valves[valve])
            else:
                self._held.pop(fault, None)
        return valves

    def _measure(self, dt: float) -> None:
        p, s = self.plant, self._symptoms()
        blocked = self._fault_share("mill_blockage")
        load, spin = p.power / P.RATED_MW, p.speed / 3000.0
        pump_on, mill_on = p.feed / P.FEED_MAX, p.coal / P.COAL_MAX
        self.mismatch += (p.feed + p.spray - p.steam - p.bypass - p.relief - p.blowdown - self.mismatch) * dt / 120.0
        true = {
            "power": p.power, "load_target": self.load_target, "steam_pressure": p.pressure,
            "steam_temperature": p.steam_temperature - 25.0 * self._fault_share("sensor_drift"),
            "steam_flow": p.steam, "feedwater_flow": p.feed, "feedwater_mismatch": self.mismatch, "drum_level": p.level,
            "coal_flow": p.coal, "oxygen": p.oxygen, "spray_flow": p.spray, "condenser_pressure": p.condenser_pressure,
            "cw_in": p.cw_in, "cw_out": p.cw_out, "turbine_speed": p.speed,
            "turbine_vibration": (1.6 + 0.6 * load + 9.5 * s["turbine"]) * spin * spin,
            "turbine_bearing_temperature": p.bearing, "generator_winding_temperature": p.winding,
            "pump_vibration": (1.4 + 1.0 * pump_on + 8.0 * s["pump"]) * min(1.0, pump_on * 4),
            "pump_current": P.T.pump_current(p.feed + p.spray, p.pressure, p.cfg, s["pump"]),
            "mill_vibration": (2.0 + 1.5 * mill_on + 7.0 * s["mill"] + 5.0 * blocked) * min(1.0, mill_on * 5),
            "mill_current": 28.0 + 40.0 * mill_on * (1.0 + 0.25 * s["mill"] + 0.5 * blocked) if mill_on > 0.02 else 0.0,
        }
        self.tags = {k: v + (self.rng.gauss(0.0, TAGS[k][2]) if TAGS[k][2] else 0.0) for k, v in true.items()}

    # ---- wear

    def _age(self, dt: float) -> None:
        hours = dt / 3600.0 * self.wear_factor
        self.wear_hours += hours
        p = self.plant
        running = {"boiler": p.coal > 5, "mill": p.coal > 5, "pump": p.feed > 20, "condenser": p.steam + p.bypass > 20,
                   "turbine": p.speed > 500, "generator": p.breaker}
        for name, m in self.machines.items():
            cfg = self.cfg["machines"][name]
            if m["maintenance_hours_left"] is not None:
                m["maintenance_hours_left"] -= hours
                if m["maintenance_hours_left"] <= 0:
                    self.machines[name] = {**self._new_machine(name, used=False), "starts": m["starts"]}
                    for fault in CURES[name]:
                        self.faults.pop(fault, None)
                    self._event("MAINTENANCE", f"{cfg['title']}: maintenance finished, returned as new")
                continue
            if not running[name] or m["failed"]:
                continue
            stress = W.stress(name, p.power / P.RATED_MW, p.steam_temperature, p.oxygen, p.feed)
            m["damage"] = W.grow(m["damage"], hours, cfg["life_hours"], m["rate"], stress)
            m["service_hours"] += hours
            if m["damage"] >= 1.0:
                m["failed"] = True
                self._trip({"id": f"{name}_failed", "text": f"{cfg['title']} failed ({cfg['part']})"})

    # ---- protection

    def _when(self, rule: Dict[str, Any]) -> bool:
        need, p = rule.get("when"), self.plant
        return need is None or (need == "online" and p.breaker) or (need == "fired" and p.fuel and p.coal > 5) or (need == "latched" and p.turbine_latched)

    def _beyond(self, rule: Dict[str, Any]) -> bool:
        v = self.tags[rule["tag"]]
        return v > rule["limit"] if rule["op"] == ">" else v < rule["limit"]

    def _protect(self, dt: float) -> None:
        for rule in self.cfg["trips"]:
            key = "trip:" + rule["id"]
            bad = self._when(rule) and self._beyond(rule)
            self._timers[key] = self._timers.get(key, 0.0) + dt if bad else 0.0
            if bad and self._timers[key] > rule["delay_s"]:
                self._trip(rule)

    def _trip(self, rule: Dict[str, Any]) -> None:
        if self.state == TRIPPED:
            return
        self.state, self.stage, self.stage_s = TRIPPED, None, 0.0
        value = round(self.tags[rule["tag"]], 2) if rule.get("tag") else None
        self.first_out = {"id": rule["id"], "text": rule["text"], "clock_s": self.clock_s, "value": value, "limit": rule.get("limit")}
        self._shut_down()
        self._event("TRIP", f"UNIT TRIP, first out: {rule['text']}" + ("" if value is None else f" ({value}, limit {rule['limit']})"))

    def _shut_down(self) -> None:
        p = self.plant
        p.fuel, p.turbine_latched, p.breaker = False, False, False
        for name in SEQUENCE_LOOPS:
            self.loops[name].output, self.loops[name].mode = 0.0, AUTO

    def _alarms(self, dt: float) -> None:
        for rule in self.cfg["alarms"]:
            key, a = "alarm:" + rule["id"], self.alarms.get(rule["id"])
            bad = self._when(rule) and self._beyond(rule)
            self._timers[key] = self._timers.get(key, 0.0) + dt if bad else 0.0
            if bad and self._timers[key] > rule.get("delay_s", 5) and (a is None or a["state"] == CLEARED):
                value = round(self.tags[rule["tag"]], 2)
                self.alarms[rule["id"]] = {"id": rule["id"], "text": rule["text"], "severity": rule["severity"], "state": ACTIVE, "acknowledged": False,
                                           "since_s": self.clock_s, "tag": rule["tag"], "limit": rule["limit"], "value": value}
                self._event("ALARM", f"{rule['text']} ({value}, limit {rule['limit']})")
            elif a is not None and a["state"] == ACTIVE:
                a["value"] = round(self.tags[rule["tag"]], 2)
                margin = 0.01 * max(abs(rule["limit"]), 1.0)
                back = a["value"] < rule["limit"] - margin if rule["op"] == ">" else a["value"] > rule["limit"] + margin
                if back or not self._when(rule):
                    a["state"] = CLEARED
                    if a["acknowledged"]:
                        del self.alarms[rule["id"]]

    # ---- start and stop

    def _go(self, stage: Optional[str]) -> None:
        self.stage, self.stage_s = stage, 0.0
        if stage:
            self._event("SEQUENCE", f"Start: {stage}")

    def _sequence(self, dt: float) -> None:
        p, loops = self.plant, self.loops
        if self.state in (TRIPPED, OFFLINE):
            return
        if self.state in (RUNNING, STOPPING) and not p.breaker:
            # Load rejected: the turbine's overspeed control shuts the governor valve. A stuck valve leaves the steam on
            # and the overspeed trip has to act.
            if "stuck_governor" not in self.faults:
                self._shut_down()
                self.state, self.stage = OFFLINE, None
                self._event("SEQUENCE", "Breaker opened, turbine valve closed, unit off the grid")
            return
        if self.state == STOPPING:
            floor = self.cfg["loops"]["load"]["setpoint_min"]
            if self.load_target <= floor + 0.1 and p.power < floor + 8:
                self._shut_down()
                self.state, self.stage = OFFLINE, None
                self._event("SEQUENCE", "Unit stopped, off the grid")
            return
        if self.state != STARTING:
            return
        if self.stage == "PURGE" and self.stage_s > 120:
            p.fuel = True
            self._go("FIRE AND RAISE PRESSURE")
        elif self.stage == "FIRE AND RAISE PRESSURE":
            loops["pressure"].move_by_sequence(22.0, dt)
            if p.pressure >= 6.0 and p.steam_temperature > 400.0:
                p.turbine_latched = True
                self._go("ROLL TURBINE")
        elif self.stage == "ROLL TURBINE":
            loops["pressure"].move_by_sequence(26.0, dt)
            goal = min(3000.0, 300.0 + 8.0 * self.stage_s)
            loops["load"].output = min(8.0, max(0.0, 0.02 * (goal - p.speed) + P.steam_for((3.0*(p.speed/3000.0)**2+0.3)*0.6*P.RATED_MW*14.0/3000.0, p.pressure, p.steam_temperature, p.condenser_pressure, p.cfg) / (P.STEAM_VALVE*p.pressure) * 100))  # steam that only turns the rotor
            if abs(p.speed - 3000.0) < 15.0 and self.stage_s > 360:
                self._synchronise()

    def _synchronise(self) -> None:
        self.plant.breaker = True
        self.load_target = 40.0
        for name, m in self.machines.items():
            m["starts"] += 1
            m["damage"] += W.start_damage(self.cfg["machines"][name])
        self.loops["pressure"].setpoint = P.pressure_curve(self.load_target) if self.loops["pressure"].follow else self.loops["pressure"].setpoint
        for name in SEQUENCE_LOOPS:
            target = self.load_target if name == "load" else self.loops[name].setpoint
            self.loops[name].rebase(self._feedforward(name), target - self.tags[self.MEASURED[name]])
        self.state = RUNNING
        self._go(None)
        self._event("SEQUENCE", "Breaker closed, unit on the grid")

    # ---- events and commands

    def _event(self, kind: str, text: str) -> None:
        self.seq += 1
        if self.on_event:
            self.on_event({"seq": self.seq, "clock_s": round(self.clock_s, 1), "wear_hours": round(self.wear_hours, 1), "kind": kind, "text": text})

    note = _event  # the AI's lines in the same log

    def command(self, action: str, args: Dict[str, Any]) -> str:
        if action not in ACTIONS:
            raise Refused(f"unknown action '{action}'")
        if set(args) != set(ACTIONS[action]):
            raise Refused(f"'{action}' takes {', '.join(ACTIONS[action]) or 'no arguments'}")
        text = getattr(self, "_cmd_" + action)(**args)
        self._event("COMMAND", text)
        return text

    @staticmethod
    def _number(value: Any, low: float, high: float, what: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or abs(value) > 1e9:
            raise Refused(f"{what} must be a number")
        if not low <= value <= high:
            raise Refused(f"{what} must be between {low:g} and {high:g}")
        return float(value)

    @staticmethod
    def _flag(value: Any) -> bool:
        if not isinstance(value, bool):
            raise Refused("'on' must be true or false")
        return value

    @staticmethod
    def _one_of(value: Any, allowed: List[int], what: str) -> int:
        if isinstance(value, bool) or value not in allowed:
            raise Refused(f"{what} must be one of {allowed}")
        return int(value)

    @staticmethod
    def _known(value: Any, known: Any, what: str) -> str:
        if not isinstance(value, str) or value not in known:
            raise Refused(f"no {what} '{value}'")
        return value

    def _loop(self, name: Any) -> Loop:
        return self.loops[self._known(name, self.loops, "loop")]

    def _operable(self, name: str) -> Loop:
        lp = self._loop(name)
        if name in SEQUENCE_LOOPS and self.state != RUNNING:
            raise Refused(f"{lp.cfg['title']} is owned by the start/stop sequence until the unit is running")
        return lp

    def _cmd_setpoint(self, loop: Any, value: Any) -> str:
        lp = self._loop(loop)
        new = self._number(value, lp.cfg["setpoint_min"], lp.cfg["setpoint_max"], f"{lp.cfg['title']} setpoint")
        old, lp.setpoint, lp.follow = lp.setpoint, new, False
        return f"{lp.cfg['title']} setpoint {old:.2f} to {new:.2f} {lp.cfg['unit']}"

    def _cmd_follow(self, loop: Any) -> str:
        lp = self._loop(loop)
        if loop not in ("pressure", "oxygen"):
            raise Refused(f"{lp.cfg['title']} has no load curve")
        lp.follow = True
        return f"{lp.cfg['title']} setpoint follows the load curve"

    def _cmd_mode(self, loop: Any, mode: Any) -> str:
        lp = self._operable(loop)
        if mode not in (AUTO, MANUAL):
            raise Refused("mode must be AUTO or MANUAL")
        old = lp.mode
        lp.set_mode(mode, self._feedforward(loop))
        return f"{lp.cfg['title']} {old} to {mode}"

    def _cmd_output(self, loop: Any, value: Any) -> str:
        lp = self._operable(loop)
        new = self._number(value, 0.0, 100.0, lp.cfg["output"])
        if lp.mode != MANUAL:
            raise Refused(f"{lp.cfg['title']} is in AUTO; switch it to MANUAL first")
        old, lp.output = lp.output, new
        return f"{lp.cfg['output']} {old:.1f} to {new:.1f} %"

    def _cmd_start(self) -> str:
        if self.state != OFFLINE:
            raise Refused(f"the unit is {self.state}; it starts only from OFFLINE")
        for name, m in self.machines.items():
            if m["failed"] or m["maintenance_hours_left"] is not None:
                raise Refused(f"{self.cfg['machines'][name]['title']} is {'in maintenance' if m['maintenance_hours_left'] is not None else 'failed'}")
        self.state = STARTING
        self._go("PURGE")
        return "Start requested"

    def _cmd_stop(self) -> str:
        if self.state == STARTING:
            self._shut_down()
            self.state, self.stage = OFFLINE, None
            return "Start cancelled"
        if self.state != RUNNING:
            raise Refused(f"the unit is {self.state}")
        self.state = STOPPING
        for name in SEQUENCE_LOOPS:
            self.loops[name].set_mode(AUTO, self._feedforward(name))
        return "Normal stop requested"

    def _cmd_emergency_stop(self) -> str:
        if self.state in (TRIPPED, OFFLINE):
            raise Refused(f"the unit is already {self.state}")
        self._trip({"id": "emergency_stop", "text": "Emergency stop by the operator"})
        return "Emergency stop"

    def _cmd_reset_trip(self) -> str:
        if self.state != TRIPPED:
            raise Refused("there is no trip to reset")
        still = [r["text"] for r in self.cfg["trips"] if self._when(r) and self._beyond(r)]
        if still:
            raise Refused("cannot reset, still beyond the limit: " + ", ".join(still))
        self.state, self.first_out = OFFLINE, None
        return "Trip reset"

    def _cmd_acknowledge(self, alarm: Any) -> str:
        a = self.alarms[self._known(alarm, self.alarms, "alarm")]
        a["acknowledged"] = True
        if a["state"] == CLEARED:
            del self.alarms[alarm]
        return f"Acknowledged: {a['text']}"

    def _cmd_fault(self, fault: Any, on: Any) -> str:
        title, on = self.cfg["faults"][self._known(fault, self.cfg["faults"], "fault")], self._flag(on)
        if fault in ONE_SHOT:
            if not on or not self.plant.breaker:
                raise Refused("the breaker is already open" if on else f"'{title}' happens once and cannot be cleared")
            self.plant.breaker = False
        elif on:
            self.faults.setdefault(fault, 0.0)
        else:
            self.faults.pop(fault, None)
        return f"Instructor: {title} {'injected' if on else 'cleared'}"

    def _cmd_maintenance(self, machine: Any) -> str:
        m = self.machines[self._known(machine, self.machines, "machine")]
        cfg = self.cfg["machines"][machine]
        if self.state not in (OFFLINE, TRIPPED):
            raise Refused("stop the unit first: maintenance is done off the grid")
        if m["maintenance_hours_left"] is not None:
            raise Refused(f"{cfg['title']} is already in maintenance")
        m["maintenance_hours_left"] = float(cfg["repair_hours"])
        return f"{cfg['title']}: maintenance started, {cfg['repair_hours']} h on the wear clock"

    def _cmd_speed(self, value: Any) -> str:
        self.speed = self._one_of(value, self.cfg["speeds"], "speed")
        return f"Plant speed {self.speed}x"

    def _cmd_wear_factor(self, value: Any) -> str:
        self.wear_factor = self._one_of(value, self.cfg["wear_factors"], "wear acceleration")
        return f"Wear acceleration {self.wear_factor}x"

    def _cmd_pause(self, on: Any) -> str:
        self.paused = self._flag(on)
        return "Simulation paused" if self.paused else "Simulation resumed"

    # ---- view (hidden wear is never shown)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "clock_s": round(self.clock_s, 1), "wear_hours": round(self.wear_hours, 1), "speed": self.speed, "wear_factor": self.wear_factor,
            "paused": self.paused, "state": self.state, "stage": self.stage, "first_out": self.first_out, "breaker_closed": self.plant.breaker,
            "tags": {k: round(v, 3) for k, v in self.tags.items()},
            "loops": [lp.view(self.tags[self.MEASURED[n]]) for n, lp in self.loops.items()],
            "valves": {k: round(v, 2) for k, v in self._valves().items()},
            "alarms": sorted((dict(a) for a in self.alarms.values()), key=lambda a: -a["since_s"]),
            "faults": sorted(self.faults),
            "machines": [{"id": n, "title": self.cfg["machines"][n]["title"], "part": self.cfg["machines"][n]["part"],
                          "service_hours": round(m["service_hours"], 1), "starts": m["starts"], "failed": m["failed"],
                          "maintenance_hours_left": None if m["maintenance_hours_left"] is None else round(m["maintenance_hours_left"], 1)}
                         for n, m in self.machines.items()],
        }
