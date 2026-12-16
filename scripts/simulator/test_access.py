"""Operator accounts of the simulated plant: who may sign in, what each role may send, and what is logged."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.simulator import access as A  # noqa: E402
from scripts.simulator import service as S  # noqa: E402
from scripts.simulator.engine import RUNNING  # noqa: E402
from scripts.simulator.store import Store  # noqa: E402

ORIGIN = {"Origin": "http://127.0.0.1:5173"}
PASSWORD = "correct horse 1"


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def setup():
    clock = Clock()
    roster = A.Roster(":memory:", iterations=1000, clock=clock)
    roster.add("op-1", "Asha", "operator", PASSWORD)
    roster.add("IN-1", "Ravi", "INSTRUCTOR", PASSWORD)
    app = S.create_app(lambda: S.Runner(Store(":memory:"), roster=roster), run=False)
    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        yield client, roster, clock, app.state.runner


def sign_in(client, operator_id="OP-1", password=PASSWORD):
    return client.post("/sim/session", json={"operator_id": operator_id, "password": password}, headers=ORIGIN)


def auth(token):
    return {**ORIGIN, "Authorization": f"Bearer {token}"}


def command(client, token, action, args=None):
    return client.post("/sim/commands", json={"action": action, "args": args or {}}, headers=auth(token) if token else ORIGIN)


def test_no_account_exists_until_one_is_added():
    assert A.Roster(":memory:", iterations=1000).accounts() == []


def test_a_command_without_a_sign_in_is_refused_and_not_logged(setup):
    client, _, _, runner = setup
    for token in (None, "made-up-token"):
        assert command(client, token, "emergency_stop").status_code == 401
    assert runner.engine.state == RUNNING and client.get("/sim/commands").json()["commands"] == []


def test_a_signed_in_operator_is_named_in_the_log_and_the_password_is_not_kept(setup):
    client, roster, _, runner = setup
    r = sign_in(client, "op-1")
    assert r.status_code == 200 and r.json()["id"] == "OP-1" and r.json()["role"] == "OPERATOR" and "fault" not in r.json()["actions"]
    assert command(client, r.json()["token"], "setpoint", {"loop": "load", "value": 500}).status_code == 200
    assert client.get("/sim/commands").json()["commands"][0]["operator"] == "Asha (OP-1)"
    assert runner.engine.loops["load"].setpoint == 500
    stored = roster._db.execute("SELECT * FROM operators").fetchall()
    assert all(PASSWORD.encode() not in bytes(row["hash"]) and PASSWORD not in str(dict(row)) for row in stored)


def test_wrong_id_and_wrong_password_get_the_same_answer(setup):
    client = setup[0]
    unknown, wrong = sign_in(client, "NOBODY-9"), sign_in(client, "OP-1", "wrong password")
    assert unknown.status_code == wrong.status_code == 401 and unknown.json()["detail"] == wrong.json()["detail"] == A.WRONG
    assert "token" not in wrong.json()


def test_an_operator_cannot_drive_the_training_scenario_but_an_instructor_can(setup):
    client = setup[0]
    operator, instructor = sign_in(client, "OP-1").json()["token"], sign_in(client, "IN-1").json()["token"]
    refused = command(client, operator, "fault", {"fault": "feedwater_pump_trip", "on": True})
    assert refused.status_code == 403 and "INSTRUCTOR" not in refused.json()["detail"] and "OPERATOR" in refused.json()["detail"]
    assert command(client, instructor, "speed", {"value": 10}).status_code == 200
    events = [e["text"] for e in client.get("/sim/events?kind=ACCESS").json()["events"]]
    assert any("Asha (OP-1) refused" in t for t in events) and any("Ravi (IN-1) signed in as INSTRUCTOR" in t for t in events)


def test_five_wrong_passwords_lock_the_account_for_fifteen_minutes(setup):
    client, _, clock, _ = setup
    for _ in range(A.MAX_FAILURES - 1):
        assert sign_in(client, "OP-1", "wrong password").json()["detail"] == A.WRONG
    assert "Locked" in sign_in(client, "OP-1", "wrong password").json()["detail"]
    assert sign_in(client, "OP-1").status_code == 401  # the right password does not help while locked
    clock.now += A.LOCK_S + 1
    assert sign_in(client, "OP-1").status_code == 200


def test_a_sign_in_ends_at_sign_out_after_a_shift_or_when_the_account_is_disabled(setup):
    client, roster, clock, _ = setup
    token = sign_in(client).json()["token"]
    assert client.get("/sim/session", headers=auth(token)).json()["name"] == "Asha"
    assert client.post("/sim/session/end", json={}, headers=auth(token)).status_code == 200
    assert command(client, token, "acknowledge", {"alarm": "x"}).status_code == 401

    token = sign_in(client).json()["token"]
    clock.now += A.SHIFT_S + 1
    assert client.get("/sim/session", headers=auth(token)).status_code == 401

    token = sign_in(client).json()["token"]
    roster.set_active("OP-1", False)
    assert command(client, token, "stop").status_code == 401
    assert sign_in(client).json()["detail"] == "This account is disabled."


def test_account_rules():
    roster = A.Roster(":memory:", iterations=1000)
    for bad in (("x", "Name", "operator", PASSWORD), ("OP-2", "<b>", "operator", PASSWORD), ("OP-2", "Name", "admin", PASSWORD),
                ("OP-2", "Name", "operator", "short"), ("OP-2", "Name", "operator", "my op-2 pass")):
        with pytest.raises(ValueError):
            roster.add(*bad)
    roster.add("OP-2", "Name", "operator", PASSWORD)
    with pytest.raises(ValueError):
        roster.add("OP-2", "Other", "operator", PASSWORD)
    roster.set_password("OP-2", "another pass 2")
    assert roster.sign_in("OP-2", "another pass 2")["id"] == "OP-2"
    roster.remove("OP-2")
    assert roster.accounts() == []


def test_a_role_change_applies_to_the_open_sign_in_at_once(setup):
    client, roster = setup[0], setup[1]
    token = sign_in(client, "OP-1").json()["token"]
    assert command(client, token, "fault", {"fault": "tube_leak", "on": True}).status_code == 403
    roster.set_role("op-1", "instructor")
    assert command(client, token, "fault", {"fault": "tube_leak", "on": True}).status_code == 200
    assert client.get("/sim/session", headers=auth(token)).json()["role"] == "INSTRUCTOR"
    with pytest.raises(ValueError, match="the role is one of"):
        roster.set_role("OP-1", "ADMIN")
    with pytest.raises(ValueError):
        roster.set_role("NOBODY", "OPERATOR")


def test_the_role_command_line(tmp_path, monkeypatch, capsys):
    file = tmp_path / "accounts.sqlite3"
    monkeypatch.setattr(A, "default_path", lambda: file)
    seed = A.Roster(file, iterations=1000)
    seed.add("OP-7", "Mira", "OPERATOR", PASSWORD)
    seed.close()
    assert A.main(["role", "op-7", "instructor"]) == 0 and "Done: role OP-7" in capsys.readouterr().out
    assert A.Roster(file, iterations=1000).accounts()[0]["role"] == "INSTRUCTOR"
    assert A.main(["role", "OP-9", "OPERATOR"]) == 1 and "there is no OP-9" in capsys.readouterr().err


def test_occurrence_acknowledgement_is_atomic_scoped_to_run_and_audited(setup):
    client, _, _, runner = setup
    operator = sign_in(client).json()["token"]
    instructor = sign_in(client, "IN-1").json()["token"]

    def inject(on):
        assert command(client, instructor, "fault", {"fault": "cooler_supply_lost", "on": on}).status_code == 200
        runner.engine.step(50)
        return client.get("/sim/state").json()

    state = inject(True)
    group = {a["id"]: a for a in state["alarms"]}
    first, second = group["gt_no_cooler"], group["gt_cooler_not_running"]
    assert first["incident"]["fault"] == "cooler_supply_lost"
    assert first["incident"] == second["incident"] and first["occurrence"] != second["occurrence"]
    args = {"alarm": first["id"], "run": state["run"], "occurrence": first["occurrence"]}
    for change in ({"run": "old"}, {"occurrence": True}, {"occurrence": second["occurrence"]}, {"extra": 1}):
        assert command(client, operator, "acknowledge", {**args, **change}).status_code == 409
    assert command(client, None, "acknowledge", args).status_code == 401
    assert command(client, operator, "acknowledge", args).status_code == 200
    assert not runner.engine.alarms[second["id"]]["acknowledged"]
    assert command(client, operator, "acknowledge", args).status_code == 409
    inject(False)
    again = next(a for a in inject(True)["alarms"] if a["id"] == first["id"])
    assert again["incident"] != first["incident"] and again["occurrence"] != first["occurrence"]
    assert command(client, operator, "acknowledge", args).status_code == 409
    assert not runner.engine.alarms[first["id"]]["acknowledged"]
    row = client.get("/sim/commands").json()["commands"][0]
    assert row["result"] == "REFUSED" and row["args"] == args


def test_concurrent_cooler_failures_are_not_grouped_and_trips_have_no_ack_command(setup):
    client, _, _, runner = setup
    token = sign_in(client, "IN-1").json()["token"]
    for fault in ("cooler_fails", "cooler_supply_lost"):
        assert command(client, token, "fault", {"fault": fault, "on": True}).status_code == 200
    runner.engine.step(50)
    alarms = client.get("/sim/alarms").json()["alarms"]
    assert len(alarms) >= 2 and all(a["incident"] is None for a in alarms)
    assert command(client, token, "emergency_stop").status_code == 200
    state = client.get("/sim/state").json()
    trip = state["first_out"]
    assert trip["occurrence"] > max(a["occurrence"] for a in alarms)
    args = {"alarm": trip["id"], "run": state["run"], "occurrence": trip["occurrence"]}
    assert command(client, token, "acknowledge", args).status_code == 409
