"""HTTP service of the simulated plant. Run it on this computer only:

    python -X utf8 -m scripts.simulator.service

It is separate from ``scripts/api`` on purpose: that API has no control path and keeps none. This one controls only the
simulated plant. It opens no database but its own SQLite files and has no network client. A command needs a signed-in
operator account whose role allows it (see ``access.py``); the log names that account. It still listens on this computer
only: the sign-in is for the people at this desk, not a reason to open it to a network.
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from scripts.simulator import access
from scripts.simulator import validation as V
from scripts.simulator.access import ID_RULE, Denied, Roster
from scripts.simulator.advice import Advisor, Oracle
from scripts.simulator.engine import ACTIONS, GT_TAGS, RUNNING, TAGS, Engine, Refused
from scripts.simulator.forecast import Forecaster
from scripts.simulator.store import Store, default_path
from scripts.simulator.transformer_live import Cooling

# Loopback only. The Docker image sets AI_SCADA_SIM_HOST=0.0.0.0 inside its container, and compose publishes the port on
# the host's loopback only, so the service is still reachable from this computer alone.
HOST, PORT = os.environ.get("AI_SCADA_SIM_HOST", "127.0.0.1"), 8001
ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
HOSTS = ["127.0.0.1", "localhost"]
DATA_MODE = "SIMULATED_PLANT"
NOTE = "Simulated plant. No real unit, sensor or controller is connected, and no value here was measured."
SETPOINT_TAGS = {loop: f"{loop}_setpoint" for loop in Engine.MEASURED}  # kept in the history, not readings
SERIES_TAGS = {*TAGS, *GT_TAGS, *SETPOINT_TAGS.values()}
TICK_S, SAMPLE_S, MAX_STEPS, MAX_BODY = 0.25, 10, 60, 4096
ADVICE_S = 1.0
ALL_ACTIONS = {**ACTIONS, "advice": ["advice", "decision"], "cooling_advice": ["advice", "decision"]}


class Runner:
    """Moves the engine in real time and keeps its history. Everything that touches the engine takes ``lock``."""

    def __init__(self, store: Store, seed: int = 1, oracle: Optional[Oracle] = None, roster: Optional[Roster] = None,
                 forecaster: Optional[Forecaster] = None, cooling: bool = False) -> None:
        self.store = store
        self.roster = roster or Roster(":memory:")
        self.lock = threading.RLock()
        self.engine = Engine(seed=seed, on_event=store.add_event)
        self.advisor = Advisor(oracle or Oracle(None))
        self.forecaster = forecaster or Forecaster(None)
        self.tracker = V.Tracker(self.engine.cfg["alarms"])
        self.forecaster.on_scored = self.tracker.forecast
        self.cooling = Cooling(self.engine, seed, enabled=cooling)
        self.fault: Optional[str] = None
        self.lagging = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._adviser: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="simulated-plant", daemon=True)
        self._thread.start()
        self._adviser = threading.Thread(target=self._advise, name="simulated-plant-ai", daemon=True)
        self._adviser.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in (self._thread, self._adviser):
            if thread:
                thread.join(timeout=5)

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        owed, last = 0.0, time.monotonic()
        try:
            while not self._stop.wait(TICK_S):
                now = time.monotonic()
                passed, last = now - last, now
                with self.lock:
                    owed = 0.0 if self.engine.paused else owed + passed * self.engine.speed
                    steps = min(int(owed), MAX_STEPS)
                    owed -= steps
                    self.lagging = owed > 2 * self.engine.speed
                    if self.lagging:  # the computer was asleep or too slow: run on from here, never jump
                        owed = 0.0
                    rows = self.advance(steps)
                if rows:
                    self.store.add_samples(rows)
                self.flush()
        except Exception as error:  # the service stays up and says the plant has stopped
            self.fault = type(error).__name__

    def flush(self) -> None:
        """The validation rows queued under the lock, written outside it."""
        with self.lock:
            checks = self.tracker.drain() + self.cooling.drain()
        if checks:
            self.store.add_checks(checks)

    def _advise(self) -> None:
        while not self._stop.wait(ADVICE_S):
            self.read_cooling()
            self.read_forecast()
            self.read_machines()

    def read_cooling(self) -> bool:
        """Fits the transformer cooling monitor once, on its own 14 days of history, outside the lock (a few seconds)."""
        with self.lock:
            if not self.cooling.needs_model:
                return False
        try:
            model = self.cooling.prepare()
        except Exception as error:
            with self.lock:
                self.cooling.fault = type(error).__name__
            return False
        with self.lock:
            self.cooling.ready(model)
        return True

    def read_forecast(self) -> bool:
        """Layer 1, then the warnings of layer 3 that read it. As with the outage AI, the model works outside the lock."""
        try:
            with self.lock:
                job = self.forecaster.take()
            if job is None:
                return False
            found = self.forecaster.compute(job)
            with self.lock:
                self.forecaster.put(job, found)
                self.advisor.forecast(self.engine, self.forecaster)
                self.tracker.warnings(self.engine.clock_s, self.advisor.warnings)
            return True
        except Exception as error:
            self.forecaster.fault = type(error).__name__
            return False

    def read_machines(self) -> bool:
        """One reading by the AI. The model works outside the lock, so the plant never waits for it; a fault in the AI
        stops the AI and nothing else."""
        try:
            with self.lock:
                job = self.advisor.take(self.engine)
            if job is None:
                return False
            found = self.advisor.compute(job)
            with self.lock:
                self.advisor.put(self.engine, job, found)
                self.tracker.estimates(self.engine, found, self.advisor.advice)
            return True
        except Exception as error:
            self.advisor.fault = type(error).__name__
            return False

    def advance(self, steps: int) -> List[Any]:
        rows = []
        for _ in range(steps):
            self.engine.step()
            self.advisor.watch(self.engine)
            self.tracker.step(self.engine)
            if self.cooling.fault is None:
                try:
                    self.cooling.watch(self.engine)
                except Exception as error:  # a fault in the monitor stops the monitor and nothing else
                    self.cooling.fault = type(error).__name__
            if int(self.engine.clock_s) % SAMPLE_S == 0:
                setpoints = {SETPOINT_TAGS[n]: lp.setpoint for n, lp in self.engine.loops.items()}
                row = {**self.engine.tags, **setpoints}
                rows.append((self.engine.clock_s, row))
                running = self.engine.state == RUNNING
                self.forecaster.add(self.engine.clock_s, row, running)
                self.tracker.sample(self.engine.clock_s, row, running, self.forecaster.latest is not None)
        return rows

    def command(self, operator: str, action: str, args: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            command_id = self.store.begin_command(self.engine.clock_s, operator, action, args)
            try:
                # Validate the displayed occurrence under the same lock as the write. Keep the
                # original arguments in the audit record, including refusals. Older clients
                # may still submit the original alarm-only command.
                if action == "acknowledge" and ("run" in args or "occurrence" in args):
                    alarm_id = args.get("alarm")
                    alarm = self.engine.alarms.get(alarm_id) if isinstance(alarm_id, str) else None
                    if (set(args) != {"alarm", "run", "occurrence"} or args["run"] != self.store.run
                            or type(args["occurrence"]) is not int or alarm is None
                            or alarm.get("occurrence") != args["occurrence"] or alarm["acknowledged"]):
                        raise Refused("The alarm changed. Review the current occurrence before acknowledging.")
                    args = {"alarm": alarm_id}
                if action == "advice":
                    text, result = self.advisor.decide(self.engine, operator, args), "ACCEPTED"
                elif action == "cooling_advice":
                    text, result = self.cooling.decide(self.engine, operator, args), "ACCEPTED"
                else:
                    text, result = self.engine.command(action, args), "ACCEPTED"
            except Refused as refused:
                text, result = str(refused), "REFUSED"
            except Exception as error:
                self.store.end_command(command_id, "FAILED", type(error).__name__)
                raise
            self.store.end_command(command_id, result, text)
        return {"id": command_id, "result": result, "text": text}


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: str = Field(min_length=1, max_length=30)
    args: Dict[str, Any] = Field(default_factory=dict, max_length=4)


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operator_id: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=access.MAX_PASSWORD)


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid")


def bearer(request: Request) -> Optional[str]:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() or None if scheme.lower() == "bearer" else None


def create_app(make_runner: Callable[[], Runner], run: bool = True) -> FastAPI:
    runner = make_runner()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if run:
            runner.start()
        yield
        runner.stop()
        runner.store.close()
        runner.roster.close()

    app = FastAPI(title="AI-SCADA simulated plant", lifespan=lifespan)
    app.state.runner = runner

    @app.middleware("http")
    async def guard(request: Request, call_next):
        """A command must come from the dashboard's own page. A web page elsewhere cannot set its own Origin."""
        refused = None
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            length = request.headers.get("content-length", "")
            if request.headers.get("origin") not in ORIGINS:
                refused = (403, "commands are accepted only from the dashboard on this computer")
            elif request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                refused = (415, "send JSON")
            elif not length.isdigit() or int(length) > MAX_BODY:
                refused = (413, f"the command must be at most {MAX_BODY} bytes, with a Content-Length")
        response = JSONResponse({"detail": refused[1]}, refused[0]) if refused else await call_next(request)
        response.headers["X-Data-Mode"] = DATA_MODE
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(CORSMiddleware, allow_origins=list(ORIGINS), allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"],
                       expose_headers=["X-Data-Mode"])
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)

    def wrap(**body: Any) -> Dict[str, Any]:
        return {"data_mode": DATA_MODE, "run": runner.store.run, **body}

    @app.get("/sim/status")
    def status() -> Dict[str, Any]:
        with runner.lock:
            e = runner.engine
            return wrap(note=NOTE, running=runner.alive, fault=runner.fault, lagging=runner.lagging, state=e.state, clock_s=round(e.clock_s, 1),
                        speed=e.speed, wear_factor=e.wear_factor, paused=e.paused)

    @app.get("/sim/state")
    def state() -> Dict[str, Any]:
        with runner.lock:
            return wrap(running=runner.alive, fault=runner.fault, **runner.engine.snapshot())

    @app.get("/sim/tags")
    def tags() -> Dict[str, Any]:
        setpoint = {tag: SETPOINT_TAGS[loop] for loop, tag in Engine.MEASURED.items()}
        return wrap(tags=[{"id": k, "unit": u, "title": t, "setpoint": setpoint.get(k), "group": "transformer" if k in GT_TAGS else "plant"}
                          for k, (u, t, _) in {**TAGS, **GT_TAGS}.items()])

    @app.get("/sim/limits")
    def limits() -> Dict[str, Any]:
        e = runner.engine
        cfg = e.cfg
        return wrap(status=cfg["status"], actions=ALL_ACTIONS, loops={k: {f: v[f] for f in ("title", "unit", "output", "setpoint_min", "setpoint_max", "rate")} for k, v in cfg["loops"].items()},
                    alarms=e.alarm_rules, trips=e.trip_rules, faults=e.fault_titles, speeds=cfg["speeds"], wear_factors=cfg["wear_factors"],
                    load_ramp_mw_per_min=cfg["load_ramp_mw_per_min"],
                    machines={k: {f: v[f] for f in ("title", "part", "repair_hours")} for k, v in cfg["machines"].items()})

    @app.get("/sim/series")
    def series(tags: str = Query(max_length=400), minutes: float = Query(60, gt=0, le=20_000), points: int = Query(500, ge=2, le=2000),
               until_s: Optional[float] = Query(None, ge=0, allow_inf_nan=False)) -> Dict[str, Any]:
        wanted = list(dict.fromkeys(t for t in tags.split(",") if t))
        unknown = [t for t in wanted if t not in SERIES_TAGS]
        if unknown or not wanted:
            raise HTTPException(422, f"unknown tags: {', '.join(unknown) or 'none given'}")
        end = runner.engine.clock_s if until_s is None else min(until_s, runner.engine.clock_s)
        return wrap(tags=wanted, sample_s=SAMPLE_S, rows=runner.store.series(wanted, end - minutes * 60, points, end))

    @app.get("/sim/alarms")
    def alarms() -> Dict[str, Any]:
        with runner.lock:
            snap = runner.engine.snapshot()
        return wrap(first_out=snap["first_out"], alarms=snap["alarms"])

    @app.get("/sim/health")
    def health() -> Dict[str, Any]:
        with runner.lock:
            return wrap(clock_s=round(runner.engine.clock_s, 1), state=runner.engine.state, **runner.advisor.view(runner.engine))

    @app.get("/sim/forecast")
    def forecast() -> Dict[str, Any]:
        """AI layer 1: the latest forecasts, the live error so far, and the warnings decision support takes from them."""
        with runner.lock:
            return wrap(clock_s=round(runner.engine.clock_s, 1), state=runner.engine.state, warnings=runner.advisor.warnings, **runner.forecaster.view())

    @app.get("/sim/transformer")
    def transformer() -> Dict[str, Any]:
        """The step-up transformer: its readings and cooler groups, the cooling monitor's status and evidence, its advisories
        and the study's verdict. The monitor advises only."""
        with runner.lock:
            e = runner.engine
            return wrap(clock_s=round(e.clock_s, 1), state=e.state, **runner.cooling.show(e))

    @app.get("/sim/ai")
    def ai_layers() -> Dict[str, Any]:
        """The simulated plant at the base and the three AI layers on top of it, each with its state."""
        with runner.lock:
            e, f, a = runner.engine, runner.forecaster, runner.advisor
            outage = a.oracle.missing or (f"the AI stopped ({a.fault})" if a.fault else "ready")
            open_ = sum(1 for x in a.advice if x["status"] == "OPEN")
            layers = [
                {"layer": 0, "name": "Simulated plant", "reads": None, "status": "stopped" if runner.fault else e.state,
                 "detail": "Process, six control loops, trips, alarms, faults and machine wear, stepped once a second."},
                {"layer": 1, "name": "Forecasting", "reads": "the plant's samples", "status": f.status(), "page": "forecast",
                 "detail": f"{sum(v == 'PASSED' for v in f.verdicts.values())} of {len(f.verdicts) or 24} tag and horizon pairs passed their test; persistence is shown for the rest."},
                {"layer": 2, "name": "Outage analysis", "reads": "the plant's settled readings", "status": outage, "page": "health",
                 "detail": f"{sum(v != 'FAILED' for v in a.oracle.verdicts.values())} of {len(a.oracle.verdicts) or 6} machines passed their test; the hours baseline is shown for the rest."},
                {"layer": 3, "name": "Decision support", "reads": "layers 1 and 2", "status": "ready" if not (a.oracle.missing and f.missing) else "no layer below it is ready",
                 "page": "health", "detail": f"{open_} open maintenance proposal{'s' if open_ != 1 else ''} and {len(a.warnings)} forecast warning{'s' if len(a.warnings) != 1 else ''}. The operator answers; nothing is sent to the plant."},
            ]
            return wrap(clock_s=round(e.clock_s, 1), layers=layers)

    @app.get("/sim/validation")
    def validation() -> Dict[str, Any]:
        """Every AI output of this run checked against what the simulated plant then did (``validation.py``)."""
        runner.flush()
        with runner.lock:
            e, t = runner.engine, runner.tracker
            clock_s, waiting = round(e.clock_s, 1), len(t.waiting)
            current = {m: (t.life[m], v["service_hours"]) for m, v in e.machines.items() if not t.ended[m]}
            cooling = runner.cooling.scores(runner.store.checks("cooling_faults"), runner.store.checks("cooling_episodes"))
        store, cap = runner.store, getattr(runner.advisor.oracle, "cap", None)
        lives = store.checks("machine_lives")
        return wrap(clock_s=clock_s, note=V.NOTE, min_pairs=V.MIN_PAIRS, outage_hours=list(V.OUTAGE_HOURS), windows_hours=V.WINDOW_H,
                    forecasts=V.forecast_scores(store.forecast_sums()),
                    machines=V.machine_scores(store.checks("machine_estimates"), lives, current, cap),
                    advice=V.advice_scores(store.checks("advice_checks"), lives, current),
                    warnings={**V.warning_scores(store.checks("warning_checks"), store.checks("alarm_crossings")), "waiting": waiting},
                    cooling=cooling)

    @app.get("/sim/events")
    def events(limit: int = Query(200, ge=1, le=2000), kind: Optional[str] = Query(None, pattern="^(TRIP|ALARM|SEQUENCE|COMMAND|MAINTENANCE|ADVICE|ACCESS)$"),
               until_s: Optional[float] = Query(None, ge=0, allow_inf_nan=False)) -> Dict[str, Any]:
        return wrap(events=runner.store.events(limit, kind, until_s))

    @app.get("/sim/commands")
    def command_log(limit: int = Query(200, ge=1, le=2000)) -> Dict[str, Any]:
        return wrap(commands=runner.store.commands(limit), operator_note="Each command is logged under the signed-in operator account that sent it.")

    def access_event(text: str) -> None:
        with runner.lock:
            clock_s = runner.engine.clock_s
        runner.store.add_event({"clock_s": clock_s, "kind": "ACCESS", "text": text})

    @app.post("/sim/session")
    def sign_in(body: SignIn) -> JSONResponse:
        typed = body.operator_id.strip().upper()
        shown = typed if ID_RULE.match(typed) else "an ID that is not valid"
        try:
            who = runner.roster.sign_in(typed, body.password)
        except Denied as denied:
            access_event(f"Sign-in refused for {shown}: {denied}")
            return JSONResponse(wrap(detail=str(denied)), 401)
        access_event(f"{who['name']} ({who['id']}) signed in as {who['role']}")
        return JSONResponse(wrap(**who))

    @app.get("/sim/session")
    def session(request: Request) -> JSONResponse:
        try:
            return JSONResponse(wrap(**runner.roster.who(bearer(request))))
        except Denied as denied:
            return JSONResponse(wrap(detail=str(denied)), 401)

    @app.post("/sim/session/end")
    def sign_out(request: Request, _: Empty) -> Dict[str, Any]:
        token = bearer(request)
        try:
            who = runner.roster.who(token)
            access_event(f"{who['name']} ({who['id']}) signed out")
        except Denied:
            pass
        runner.roster.sign_out(token)
        return wrap(signed_in=False)

    @app.post("/sim/commands")
    def command(request: Request, body: Command) -> JSONResponse:
        try:
            who = runner.roster.who(bearer(request))
        except Denied as denied:
            return JSONResponse(wrap(detail=str(denied)), 401)
        if body.action not in who["actions"]:
            text = f"{body.action} needs a role that {who['role']} does not have."
            access_event(f"{who['name']} ({who['id']}) refused: {text}")
            return JSONResponse(wrap(detail=text), 403)
        outcome = runner.command(f"{who['name']} ({who['id']})", body.action, body.args)
        return JSONResponse(wrap(**outcome), 200 if outcome["result"] == "ACCEPTED" else 409)

    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(lambda: Runner(Store(default_path()), oracle=Oracle(), roster=Roster(access.default_path()), forecaster=Forecaster(),
                                          cooling=True)), host=HOST, port=PORT)


if __name__ == "__main__":
    main()
