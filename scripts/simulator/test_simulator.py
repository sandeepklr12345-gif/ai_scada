"""Tests of the simulated plant and its service.

    python -X utf8 -m pytest scripts/simulator -q

No port is opened and no real database is touched: the service runs in-process with an in-memory SQLite store.
"""

from __future__ import annotations

import json
import math
import re
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.simulator import service as S  # noqa: E402
from scripts.simulator import wear as W  # noqa: E402
from scripts.simulator.advice import CONFIRM, MEAN_OF, Oracle  # noqa: E402
from scripts.simulator.engine import ACTIONS, OFFLINE, RUNNING, STARTING, TAGS, TRIPPED, Engine, Refused  # noqa: E402
from scripts.simulator.access import Roster  # noqa: E402
from scripts.simulator.store import Store  # noqa: E402

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
PASSWORD = "correct horse 1"


def roster() -> Roster:
    """Two test accounts; few hash rounds so the tests stay fast."""
    r = Roster(":memory:", iterations=1000)
    r.add("IN-TEST", "Test", "instructor", PASSWORD)
    r.add("OP-TEST", "Tester", "operator", PASSWORD)
    return r


def signed(client, operator_id="IN-TEST"):
    r = client.post("/sim/session", json={"operator_id": operator_id, "password": PASSWORD}, headers=ORIGIN)
    assert r.status_code == 200, r.text
    return {**ORIGIN, "Authorization": f"Bearer {r.json()['token']}"}


def cmd(e, action, **args):
    return e.command(action, args)


def manual(e, loop, value):
    cmd(e, "mode", loop=loop, mode="MANUAL")
    cmd(e, "output", loop=loop, value=value)


def until(e, done, limit_s=7200):
    for _ in range(limit_s):
        if done(e):
            return True
        e.step()
    return False


# ---- running


def test_load_steps_settle_and_stay_inside_the_real_ranges():
    events = []
    e = Engine(on_event=events.append)
    for target in (300, 460, 600, 300):
        cmd(e, "setpoint", loop="load", value=target)
        for _ in range(3600):
            e.step()
            t = e.tags
            # Coal: the real unit's range is 147 to 347 t/h. The IF97 cycle takes its feedwater heat from an outside
            # supply instead of turbine extraction steam, so it burns about 15 % less coal per MW and reaches about
            # 124 t/h on the step down to 300 MW. That known gap is held here, not hidden (docs/simulator_physics.md).
            assert 290 < t["power"] < 611 and 115 < t["coal_flow"] < 347 and 2.4 < t["oxygen"] < 8.9
            assert 8.5 < t["steam_pressure"] < 18.0 and 517 < t["steam_temperature"] < 546 and abs(t["drum_level"]) < 40
        powers = [(e.step(), e.tags["power"])[1] for _ in range(300)]
        assert abs(sum(powers) / 300 - target) < 2.0 and max(powers) - min(powers) < 8.0
    assert not [x for x in events if x["kind"] in ("TRIP", "ALARM")]


def test_an_hour_at_60x_holds_and_runs_faster_than_60x():
    e = Engine(seed=4)
    began = time.perf_counter()
    for hour in range(60):
        if hour % 4 == 0:
            cmd(e, "setpoint", loop="load", value=(300, 540, 420, 600)[hour // 4 % 4])
        e.step(3600)
        assert e.state == RUNNING and all(math.isfinite(v) for v in e.tags.values())
    assert time.perf_counter() - began < 3600
    e.step(7200)
    assert abs(e.tags["power"] - e.loops["load"].setpoint) < 4


def test_the_same_seed_and_commands_give_the_same_readings():
    def play(seed):
        e = Engine(seed=seed)
        cmd(e, "setpoint", loop="load", value=500)
        e.step(900)
        return e.tags

    assert play(7) == play(7) and play(7) != play(8)


def test_load_moves_no_faster_than_its_ramp():
    e = Engine(power=300)
    cmd(e, "setpoint", loop="load", value=600)
    e.step(600)
    assert e.load_target == pytest.approx(380, abs=0.5)


# ---- loops


@pytest.mark.parametrize("loop", ["load", "pressure", "temperature", "level", "oxygen", "vacuum"])
def test_changing_mode_never_jumps_the_valve(loop):
    e = Engine()
    lp = e.loops[loop]
    before = lp.output
    cmd(e, "mode", loop=loop, mode="MANUAL")
    e.step(30)
    assert lp.output == before
    cmd(e, "output", loop=loop, value=min(100.0, before + 4))
    e.step(60)
    held = lp.output
    cmd(e, "mode", loop=loop, mode="AUTO")
    e.step(5)
    assert abs(lp.output - held) < 1.5


def test_valves_move_no_faster_than_their_rate():
    e = Engine()
    cmd(e, "setpoint", loop="temperature", value=500)
    cmd(e, "setpoint", loop="oxygen", value=9)
    for _ in range(60):
        before = {n: lp.output for n, lp in e.loops.items()}
        e.step()
        assert all(abs(lp.output - before[n]) <= lp.cfg["rate"] + 1e-9 for n, lp in e.loops.items())


def test_pressure_and_oxygen_follow_the_load_until_the_operator_sets_them():
    e = Engine(power=440)
    start = e.loops["pressure"].setpoint
    cmd(e, "setpoint", loop="load", value=540)
    e.step(1800)
    assert e.loops["pressure"].setpoint > start + 1
    cmd(e, "setpoint", loop="pressure", value=14.0)
    e.step(3600)
    assert e.loops["pressure"].setpoint == 14.0 and abs(e.tags["steam_pressure"] - 14.0) < 0.4
    cmd(e, "follow", loop="pressure")
    e.step(1)
    assert e.loops["pressure"].setpoint > 16


# ---- trips


def vibrate(e):
    e.machines["turbine"].update(damage=0.999, rate=0.0)


def hot_winding(e):
    e.machines["generator"].update(damage=0.999, rate=0.0)
    cmd(e, "setpoint", loop="load", value=600)


def overspeed(e):
    cmd(e, "fault", fault="stuck_governor", on=True)
    e.step(5)
    cmd(e, "fault", fault="load_rejection", on=True)


def overpressure(e):
    manual(e, "pressure", 100)
    manual(e, "load", 40)


TRIP_CAUSES = {
    "steam_overpressure": overpressure, "steam_overtemperature": lambda e: manual(e, "temperature", 0),
    "drum_level_high": lambda e: manual(e, "level", 100), "drum_level_low": lambda e: manual(e, "level", 0), "overspeed": overspeed,
    "low_vacuum": lambda e: manual(e, "vacuum", 0), "high_vibration": vibrate,
    "bearing_temperature": lambda e: cmd(e, "fault", fault="bearing_wear", on=True), "generator_winding": hot_winding,
}


def test_every_trip_in_the_settings_has_a_cause_here():
    assert {t["id"] for t in Engine().cfg["trips"]} == set(TRIP_CAUSES)


@pytest.mark.parametrize("trip", sorted(TRIP_CAUSES))
def test_each_trip_fires_first_out_and_shuts_the_unit_down(trip):
    e = Engine()
    TRIP_CAUSES[trip](e)
    assert until(e, lambda x: x.state == TRIPPED)
    assert e.first_out["id"] == trip and e.first_out["limit"] is not None
    e.step(600)
    assert e.state == TRIPPED and e.first_out["id"] == trip  # later causes do not replace the first
    assert not e.plant.breaker and not e.plant.fuel and not e.plant.turbine_latched and e.tags["power"] < 3 and e.plant.coal < 1


def test_a_tripped_unit_ignores_the_valves_and_needs_a_reset_before_a_start():
    e = Engine()
    cmd(e, "emergency_stop")
    for action, args in (("start", {}), ("stop", {}), ("emergency_stop", {}), ("output", {"loop": "pressure", "value": 50}),
                         ("mode", {"loop": "load", "mode": "MANUAL"})):
        with pytest.raises(Refused):
            e.command(action, args)
    e.step(60)
    cmd(e, "reset_trip")
    assert e.state == OFFLINE and e.first_out is None


def test_a_trip_cannot_be_reset_while_its_cause_remains():
    e = Engine()
    cmd(e, "fault", fault="stuck_feedwater", on=True)
    cmd(e, "setpoint", loop="load", value=300)
    assert until(e, lambda x: x.state == TRIPPED)
    e.step(1800)
    assert e.tags["drum_level"] > 500
    with pytest.raises(Refused, match="Drum level"):
        cmd(e, "reset_trip")
    cmd(e, "fault", fault="stuck_feedwater", on=False)
    # The IF97 drum keeps every kilogram of the flood (the old model clipped it), so draining back below the reset
    # limit takes about 6400 s instead of under 2400 s. Reset stays refused until then, and then succeeds.
    e.step(2400)
    with pytest.raises(Refused, match="Drum level"):
        cmd(e, "reset_trip")

    def resettable(x):
        try:
            cmd(x, "reset_trip")
            return True
        except Refused:
            return False

    assert until(e, resettable, limit_s=5400) and e.state == OFFLINE


def test_a_later_trip_condition_does_not_replace_the_first():
    e = Engine()
    cmd(e, "fault", fault="stuck_feedwater", on=True)
    cmd(e, "emergency_stop")
    e.step(900)
    assert e.tags["drum_level"] > 250 and e.first_out["id"] == "emergency_stop"


def test_load_rejection_with_a_free_governor_valve_does_not_overspeed():
    e = Engine()
    cmd(e, "fault", fault="load_rejection", on=True)
    top = max((e.step(), e.tags["turbine_speed"])[1] for _ in range(300))
    assert e.state == OFFLINE and top < 3300


# ---- start and stop


def test_stop_then_cold_start_comes_back_to_load():
    e = Engine()
    cmd(e, "stop")
    assert until(e, lambda x: x.state == OFFLINE)
    e.step(7200)
    starts = e.machines["turbine"]["starts"]
    cmd(e, "start")
    assert e.state == STARTING
    assert until(e, lambda x: x.state == RUNNING, 4 * 3600)
    e.step(2 * 3600)
    assert e.state == RUNNING and abs(e.tags["power"] - 440) < 4 and e.machines["turbine"]["starts"] == starts + 1


def test_a_start_can_be_cancelled_and_cannot_be_hurried():
    e = Engine()
    cmd(e, "stop")
    assert until(e, lambda x: x.state == OFFLINE)
    cmd(e, "start")
    with pytest.raises(Refused, match="sequence"):
        cmd(e, "mode", loop="pressure", mode="MANUAL")
    cmd(e, "stop")
    assert e.state == OFFLINE


# ---- alarms and faults


def test_alarms_are_raised_acknowledged_and_cleared():
    e = Engine()
    cmd(e, "fault", fault="condenser_fouling", on=True)
    assert until(e, lambda x: "condenser_pressure_high" in x.alarms)
    cmd(e, "acknowledge", alarm="condenser_pressure_high")
    assert e.alarms["condenser_pressure_high"]["acknowledged"]
    cmd(e, "fault", fault="condenser_fouling", on=False)
    assert until(e, lambda x: "condenser_pressure_high" not in x.alarms)
    with pytest.raises(Refused):
        cmd(e, "acknowledge", alarm="condenser_pressure_high")


def test_an_alarm_that_clears_unseen_stays_listed_until_acknowledged():
    e = Engine()
    cmd(e, "fault", fault="condenser_fouling", on=True)
    assert until(e, lambda x: "condenser_pressure_high" in x.alarms)
    cmd(e, "fault", fault="condenser_fouling", on=False)
    assert until(e, lambda x: x.alarms["condenser_pressure_high"]["state"] == "CLEARED")
    cmd(e, "acknowledge", alarm="condenser_pressure_high")
    assert not e.alarms


def test_each_fault_changes_the_reading_it_should():
    def after(fault, seconds=1200):
        e = Engine()
        cmd(e, "fault", fault=fault, on=True)
        e.step(seconds)
        return e

    healthy = Engine()
    healthy.step(1200)
    assert "feedwater_mismatch" in after("tube_leak").alarms
    assert after("condenser_fouling").tags["condenser_pressure"] > healthy.tags["condenser_pressure"] + 3
    assert after("mill_blockage").tags["mill_vibration"] > healthy.tags["mill_vibration"] + 3
    drift = after("sensor_drift")
    assert drift.plant.steam_temperature > drift.tags["steam_temperature"] + 20  # the reading looks fine, the steam is hot
    assert after("bearing_wear", 400).tags["turbine_vibration"] > healthy.tags["turbine_vibration"] + 2


# ---- wear


def test_wear_is_monotonic_and_a_worn_out_machine_trips_the_unit_and_blocks_the_start():
    e = Engine()
    before = {m: v["damage"] for m, v in e.machines.items()}
    cmd(e, "wear_factor", value=1000)
    e.step(600)
    assert all(e.machines[m]["damage"] > before[m] for m in W.MACHINES)
    e.machines["mill"]["damage"] = 0.9999
    assert until(e, lambda x: x.state == TRIPPED, 60)
    assert e.first_out["id"] == "mill_failed"
    e.step(600)
    cmd(e, "reset_trip")
    with pytest.raises(Refused, match="failed"):
        cmd(e, "start")
    cmd(e, "maintenance", machine="mill")
    with pytest.raises(Refused, match="maintenance"):
        cmd(e, "start")
    assert until(e, lambda x: x.machines["mill"]["maintenance_hours_left"] is None, 600)
    assert e.machines["mill"]["damage"] == 0 and not e.machines["mill"]["failed"]
    cmd(e, "start")


def test_maintenance_needs_the_unit_off_the_grid():
    with pytest.raises(Refused, match="stop the unit"):
        cmd(Engine(), "maintenance", machine="boiler")


def test_worn_machines_show_symptoms_and_a_hotter_boiler_ages_faster():
    assert W.symptom(0) == 0 and W.symptom(1) == pytest.approx(1) and W.symptom(0.9) > W.symptom(0.5) > W.symptom(0.1)
    assert W.stress("boiler", 0.8, 550, 5, 1300) > W.stress("boiler", 0.8, 538, 5, 1300)


def test_hidden_wear_is_never_shown():
    text = json.dumps(Engine().snapshot()).lower()
    assert "damage" not in text and '"rate"' not in text and "life_hours" not in text


# ---- command checks


@pytest.mark.parametrize("action,args", [
    ("setpoint", {"loop": "load", "value": 601}), ("setpoint", {"loop": "load", "value": 0}), ("setpoint", {"loop": "load", "value": float("nan")}),
    ("setpoint", {"loop": "load", "value": 10 ** 400}), ("setpoint", {"loop": "load", "value": "500"}), ("setpoint", {"loop": "load", "value": True}),
    ("setpoint", {"loop": ["load"], "value": 500}), ("setpoint", {"loop": "nope", "value": 1}), ("setpoint", {"loop": "load"}),
    ("setpoint", {"loop": "load", "value": 500, "force": True}), ("output", {"loop": "load", "value": 50}), ("output", {"loop": "load", "value": 101}),
    ("mode", {"loop": "load", "mode": "OFF"}), ("follow", {"loop": "load"}), ("speed", {"value": 600}), ("speed", {"value": True}),
    ("wear_factor", {"value": 7}), ("pause", {"on": 1}), ("fault", {"fault": "fire", "on": True}), ("fault", {"fault": "load_rejection", "on": False}),
    ("maintenance", {"machine": "reactor"}), ("acknowledge", {"alarm": "none"}), ("bypass_trip", {}), ("__init__", {}), ("start", {}), ("reset_trip", {}),
])
def test_bad_commands_are_refused_and_change_nothing(action, args):
    e = Engine()
    before = json.dumps(e.snapshot())
    with pytest.raises(Refused):
        e.command(action, args)
    assert json.dumps(e.snapshot()) == before


def test_every_action_has_a_handler_and_nothing_else_is_reachable():
    handlers = {n[5:] for n in dir(Engine) if n.startswith("_cmd_")}
    assert handlers == set(ACTIONS) and not [a for a in ACTIONS if "trip" in a and a != "reset_trip"]


# ---- service


@pytest.fixture()
def client():
    app = S.create_app(lambda: S.Runner(Store(":memory:"), roster=roster()), run=False)
    with TestClient(app, base_url="http://127.0.0.1:8001") as c:
        c.runner = app.state.runner
        yield c


def post(client, action, args=None, headers=None, **extra):
    return client.post("/sim/commands", json={"action": action, "args": args or {}, **extra}, headers=signed(client) if headers is None else headers)


def test_every_route_says_it_is_simulated(client):
    for path in ("status", "state", "tags", "limits", "alarms", "events", "commands", "series?tags=power"):
        r = client.get("/sim/" + path)
        assert r.status_code == 200 and r.headers["x-data-mode"] == "SIMULATED_PLANT" and r.json()["data_mode"] == "SIMULATED_PLANT", path
        assert "damage" not in r.text and "life_hours" not in r.text, path


def test_a_command_is_applied_and_logged_with_who_old_and_new(client):
    r = post(client, "setpoint", {"loop": "load", "value": 500})
    assert r.status_code == 200 and r.json()["result"] == "ACCEPTED" and "440.00 to 500.00" in r.json()["text"]
    row = client.get("/sim/commands").json()["commands"][0]
    assert row["operator"] == "Test (IN-TEST)" and row["args"] == {"loop": "load", "value": 500} and row["result"] == "ACCEPTED" and row["utc"]
    assert client.runner.engine.loops["load"].setpoint == 500


def test_a_refused_command_is_logged_too(client):
    r = post(client, "setpoint", {"loop": "load", "value": 900})
    assert r.status_code == 409 and "between 280 and 600" in r.json()["text"]
    assert client.get("/sim/commands").json()["commands"][0]["result"] == "REFUSED"


@pytest.mark.parametrize("headers", [{}, {"Origin": "http://evil.example"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:5173.evil.example"}])
def test_a_command_from_another_page_is_refused_and_not_run(client, headers):
    assert post(client, "emergency_stop", headers=headers).status_code == 403
    assert client.runner.engine.state == RUNNING and client.get("/sim/commands").json()["commands"] == []


def test_another_host_name_is_refused(client):
    assert client.get("/sim/state", headers={"Host": "plant.example"}).status_code == 400


def test_only_small_json_with_known_fields_is_read(client):
    assert client.post("/sim/commands", content="{}", headers={**ORIGIN, "Content-Type": "text/plain"}).status_code == 415
    assert post(client, "start", {"x": "y" * 5000}).status_code == 413
    assert post(client, "start", extra_field=1).status_code == 422
    assert post(client, "stop", operator="typed name").status_code == 422  # the name comes from the sign-in, never the body
    assert client.runner.engine.state == RUNNING


def test_no_other_route_takes_a_command(client):
    writes = [(r.path, m) for r in client.app.routes for m in (getattr(r, "methods", None) or ()) if m not in ("GET", "HEAD", "OPTIONS")]
    assert sorted(writes) == [("/sim/commands", "POST"), ("/sim/session", "POST"), ("/sim/session/end", "POST")]


def test_series_are_thinned_and_refuse_unknown_tags(client):
    with client.runner.lock:
        client.runner.store.add_samples(client.runner.advance(3000))
    body = client.get("/sim/series?tags=power,drum_level&minutes=60&points=50").json()
    assert 2 <= len(body["rows"]) <= 50 and set(body["rows"][0]) == {"clock_s", "power", "drum_level"} and body["rows"][-1]["clock_s"] == 3000
    assert client.get("/sim/series?tags=power;drop").status_code == 422 and client.get("/sim/series?tags=damage").status_code == 422
    rows = client.get("/sim/series?tags=power,load_setpoint,pressure_setpoint&minutes=60").json()["rows"]
    assert rows and all(280 <= r["load_setpoint"] <= 600 and 6 <= r["pressure_setpoint"] <= 17.5 for r in rows)
    tags = {t["id"]: t["setpoint"] for t in client.get("/sim/tags").json()["tags"]}
    assert tags["power"] == "load_setpoint" and tags["steam_flow"] is None


def test_history_cutoff_scopes_samples_and_events_without_rewinding(client):
    with client.runner.lock:
        client.runner.store.add_samples(client.runner.advance(180))
    post(client, "emergency_stop")
    history = client.get("/sim/series?tags=power&minutes=1&until_s=120").json()
    assert [row["clock_s"] for row in history["rows"]] == list(range(60, 121, 10))
    assert client.get("/sim/events?kind=TRIP&until_s=120").json()["events"] == []
    assert client.get("/sim/events?kind=TRIP&until_s=180").json()["events"]
    assert client.get("/sim/state").json()["clock_s"] == 180
    for cutoff in ("-1", "inf", "nan"):
        for path in ("events?", "series?tags=power&"):
            assert client.get(f"/sim/{path}until_s={cutoff}").status_code == 422


def test_events_reach_the_log(client):
    post(client, "emergency_stop")
    kinds = [x["kind"] for x in client.get("/sim/events").json()["events"]]
    assert "TRIP" in kinds and client.get("/sim/events?kind=TRIP").json()["events"][0]["text"].startswith("UNIT TRIP")
    assert client.get("/sim/state").json()["first_out"]["id"] == "emergency_stop"


def test_a_command_that_cannot_be_logged_is_not_carried_out():
    runner = S.Runner(Store(":memory:"), roster=roster())
    runner.store.close()
    with pytest.raises(Exception):
        runner.command("Test", "emergency_stop", {})
    assert runner.engine.state == RUNNING


def test_the_real_time_thread_moves_the_plant_and_pauses():
    runner = S.Runner(Store(":memory:"), roster=roster())
    runner.command("Test", "speed", {"value": 60})
    runner.start()
    try:
        time.sleep(1.5)
        with runner.lock:
            moved = runner.engine.clock_s
        assert 30 < moved < 150 and runner.alive and runner.fault is None
        runner.command("Test", "pause", {"on": True})
        held = runner.engine.clock_s
        time.sleep(0.6)
        assert runner.engine.clock_s == held
    finally:
        runner.stop()


def test_a_fault_in_the_loop_is_reported_not_hidden():
    runner = S.Runner(Store(":memory:"), roster=roster())
    runner.advance = lambda steps: 1 / 0
    runner.start()
    time.sleep(0.7)
    assert not runner.alive and runner.fault == "ZeroDivisionError"


# ---- separation from the real data


def test_the_simulator_imports_no_database_broker_or_network_client():
    banned = re.compile(r"^\s*(?:import|from)\s+(psycopg|paho|requests|httpx|urllib|socket|aiohttp|scripts\.api|scripts\.storage|database)", re.M)
    for path in (PROJECT_ROOT / "scripts" / "simulator").glob("*.py"):
        if not path.name.startswith("test_"):
            assert not banned.search(path.read_text(encoding="utf-8")), path.name


def test_the_service_listens_on_this_computer_only():
    assert S.HOST == "127.0.0.1" and S.HOSTS == ["127.0.0.1", "localhost"] and all("127.0.0.1" in o or "localhost" in o for o in S.ORIGINS)


def test_the_read_only_api_does_not_know_the_simulator():
    """The API shares only the operator accounts (for the review log); it never imports the plant, its state or commands."""
    for path in (PROJECT_ROOT / "scripts" / "api").glob("*.py"):
        if path.name.startswith("test_"):
            continue
        used = set(re.findall(r"scripts\.simulator(?:\.\w+)?", path.read_text(encoding="utf-8")))
        assert used <= {"scripts.simulator.access"}, (path.name, used)


def test_every_alarm_and_trip_reads_a_known_tag():
    cfg = Engine().cfg
    assert all(r["tag"] in TAGS for r in cfg["alarms"] + cfg["trips"]) and set(cfg["machines"]) == set(W.MACHINES)


# ---- AI advice


class Said(Oracle):
    """Says what the test tells it, in place of the trained model."""

    def __init__(self):
        super().__init__(None)
        self.missing, self.verdicts, self.seen = None, {m: "PASSED" for m in W.MACHINES}, []
        self.chance = 0.0

    def assess(self, readings, hours):
        self.seen.append((readings, hours))
        one = {"basis": "AI", "remaining": {"low": 400, "middle": 900, "high": 1500, "at_cap": False}, "reasons": []}
        return {m: {**one, "chance": {"168": 0.0, "720": self.chance if m == "turbine" else 0.0}} for m in hours}


@pytest.fixture
def advised():
    runner = S.Runner(Store(":memory:"), oracle=Said(), roster=roster())

    def read(times=1):
        for _ in range(times):
            runner.advance(MEAN_OF)
            assert runner.read_machines()

    with TestClient(S.create_app(lambda: runner, run=False), base_url="http://127.0.0.1") as client:
        yield runner, client, read


def answer(client, **args):
    return client.post("/sim/commands", json={"action": "advice", "args": args}, headers=signed(client, "OP-TEST"))


def raise_one(runner, read):
    runner.advisor.oracle.chance = 0.9
    read(CONFIRM)
    return runner.advisor.advice[-1]["id"]


def test_the_ai_reads_a_one_minute_mean_of_the_declared_inputs_and_never_the_wear(advised):
    runner, client, read = advised
    read()
    readings, hours = runner.advisor.oracle.seen[0]
    assert set(readings) == set(TAGS) - {"load_target"} and set(hours) == set(W.MACHINES)
    assert readings["power"] == pytest.approx(440, abs=1.5)
    text = client.get("/sim/health").text
    assert "damage" not in text and "rate\"" not in text
    body = client.get("/sim/health").json()
    assert body["data_mode"] == "SIMULATED_PLANT" and "says nothing about a real plant" in body["note"]
    assert runner.read_machines() is False  # not twice in one minute


def test_the_ai_is_silent_while_the_load_moves_and_while_the_unit_is_off(advised):
    runner, client, read = advised
    read()
    cmd(runner.engine, "setpoint", loop="load", value=520)
    runner.advance(300)
    assert runner.read_machines() is False and "load has moved" in client.get("/sim/health").json()["blocked"]
    runner.advance(2400)
    assert client.get("/sim/health").json()["blocked"] is None and runner.read_machines()
    cmd(runner.engine, "emergency_stop")
    runner.advance(120)
    body = client.get("/sim/health").json()
    assert runner.read_machines() is False and "TRIPPED" in body["blocked"]
    assert body["machines"][0]["estimate"] and body["read_at_s"] < body["clock_s"]  # the last reading stays, with its time


def test_a_proposal_needs_several_readings_and_is_raised_once(advised):
    runner, client, read = advised
    runner.advisor.oracle.chance = 0.9
    read(CONFIRM - 1)
    assert runner.advisor.advice == []
    read(5)
    assert [(a["machine"], a["level"], a["status"]) for a in runner.advisor.advice] == [("turbine", "SOON", "OPEN")]
    assert [e["kind"] for e in client.get("/sim/events?kind=ADVICE").json()["events"]] == ["ADVICE"]


@pytest.mark.parametrize("decision,status", [("accept", "ACCEPTED"), ("reject", "REJECTED")])
def test_an_answer_is_logged_and_moves_nothing(advised, decision, status):
    runner, client, read = advised
    number = raise_one(runner, read)
    before = {k: v for k, v in runner.engine.snapshot().items()}
    assert answer(client, advice=number, decision=decision).status_code == 200
    assert runner.engine.snapshot() == before
    a = client.get("/sim/health").json()["advice"][0]
    assert (a["status"], a["decided_by"]) == (status, "Tester (OP-TEST)")
    assert f"{status.lower()} by Tester" in client.get("/sim/events?kind=ADVICE").json()["events"][0]["text"]
    log = client.get("/sim/commands").json()["commands"][0]
    assert (log["action"], log["operator"], log["result"]) == ("advice", "Tester (OP-TEST)", "ACCEPTED")
    assert answer(client, advice=number, decision=decision).status_code == 409  # once only
    read(CONFIRM + 1)
    assert len(runner.advisor.advice) == 1  # not asked again


@pytest.mark.parametrize("args", [{"advice": 99, "decision": "accept"}, {"advice": 1, "decision": "maybe"}, {"advice": True, "decision": "accept"},
                                  {"advice": 1}, {"advice": 1, "decision": ["accept"]}, {"advice": [1], "decision": "accept"}])
def test_a_bad_answer_is_refused_and_logged(advised, args):
    runner, client, read = advised
    raise_one(runner, read)
    assert answer(client, **args).status_code == 409
    assert runner.advisor.advice[0]["status"] == "OPEN"
    assert client.get("/sim/commands").json()["commands"][0]["result"] == "REFUSED"


def test_an_unanswered_proposal_is_withdrawn_when_the_readings_recover(advised):
    runner, _, read = advised
    raise_one(runner, read)
    runner.advisor.oracle.chance = 0.0
    read(CONFIRM)
    assert runner.advisor.advice[0]["status"] == "WITHDRAWN"


def test_maintenance_closes_the_proposal_and_the_estimate(advised):
    runner, client, read = advised
    raise_one(runner, read)
    cmd(runner.engine, "emergency_stop")
    cmd(runner.engine, "maintenance", machine="turbine")
    body = client.get("/sim/health").json()
    turbine = next(m for m in body["machines"] if m["id"] == "turbine")
    assert turbine["estimate"] is None and turbine["state"] == "IN MAINTENANCE" and body["advice"][0]["status"] == "CLOSED"


def test_without_a_model_the_service_says_so_and_runs_on(client):
    body = client.get("/sim/health").json()
    assert body["missing"] and all(m["estimate"] is None for m in body["machines"]) and body["advice"] == []


def test_a_fault_in_the_ai_stops_the_ai_and_not_the_plant(advised):
    runner, client, _ = advised
    runner.advisor.oracle.assess = lambda *a: 1 / 0
    runner.advance(MEAN_OF)
    assert runner.read_machines() is False
    assert "ZeroDivisionError" in client.get("/sim/health").json()["blocked"]
    runner.advance(MEAN_OF)
    assert runner.fault is None


def test_a_missing_or_changed_model_file_is_not_opened(tmp_path):
    (tmp_path / "m.joblib").write_bytes(b"not the model")
    assert "missing" in Oracle(tmp_path / "m.joblib", tmp_path / "none.json").missing
    (tmp_path / "r.json").write_text(json.dumps({"model_sha256": "0" * 64, "machines": {}}), encoding="utf-8")
    assert "hash" in Oracle(tmp_path / "m.joblib", tmp_path / "r.json").missing
