"""Operator answers to stored decisions: sign-in, level rules, one answer per decision, and no other effect."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.api import contract as C  # noqa: E402
from scripts.api import reviews as R  # noqa: E402
from scripts.simulator.access import Roster  # noqa: E402

PASSWORD = "correct horse 1"
EVENTS = {
    7: {"event_id": 7, "timestamp": "2026-10-07 07:35:47", "decision": {"level": "LEVEL_2", "action": "APPROVAL_REQUIRED", "reason": "r"}},
    8: {"event_id": 8, "timestamp": "2026-10-07 07:40:00", "decision": {"level": "LEVEL_3", "action": "HUMAN_ONLY", "reason": "r"}},
    9: {"event_id": 9, "timestamp": "2026-10-07 07:45:00", "decision": {"level": None, "action": None, "reason": None}},
}


@pytest.fixture()
def setup():
    roster = Roster(":memory:", iterations=1000)
    roster.add("OP-1", "Asha", "operator", PASSWORD)
    log = R.ReviewLog(":memory:")
    R.configure(EVENTS.get, roster=roster, log=log)
    app = FastAPI()
    app.include_router(R.router)
    C.install_contract(app)
    token = roster.sign_in("OP-1", PASSWORD)["token"]
    yield TestClient(app), {"Authorization": f"Bearer {token}"}, log


def answer(client, headers, event_id, value, note=""):
    return client.post("/decision/reviews", json={"event_id": event_id, "answer": value, "note": note}, headers=headers)


def test_an_answer_needs_a_sign_in(setup):
    client, _, log = setup
    for headers in ({}, {"Authorization": "Bearer made-up"}):
        assert answer(client, headers, 7, "APPROVE").status_code == 401
    assert log.recent(10) == []


def test_a_signed_in_operator_answer_is_logged_once_under_their_id(setup):
    client, headers, _ = setup
    r = answer(client, headers, 7, "APPROVE")
    assert r.status_code == 200 and r.headers["x-control-path"] == "none"
    review = r.json()["review"]
    assert (review["event_id"], review["answer"], review["operator_id"], review["operator_name"], review["level"]) == (7, "APPROVE", "OP-1", "Asha", "LEVEL_2")
    again = answer(client, headers, 7, "REJECT")
    assert again.status_code == 409 and "already" in again.json()["detail"]
    listed = client.get("/decision/reviews").json()["reviews"]
    assert [(x["event_id"], x["answer"]) for x in listed] == [(7, "APPROVE")]


@pytest.mark.parametrize("event_id,value,status", [
    (7, "ACKNOWLEDGE", 409), (8, "APPROVE", 409), (8, "REJECT", 409), (8, "ACKNOWLEDGE", 200), (9, "ACKNOWLEDGE", 409), (99, "ACKNOWLEDGE", 404)])
def test_each_level_takes_its_own_answers(setup, event_id, value, status):
    client, headers, _ = setup
    assert answer(client, headers, event_id, value).status_code == status


def test_an_override_needs_a_note(setup):
    client, headers, _ = setup
    assert answer(client, headers, 8, "OVERRIDE").status_code == 422
    assert answer(client, headers, 8, "OVERRIDE", "Held the load by hand").json()["review"]["note"] == "Held the load by hand"


def test_unknown_fields_and_answers_are_refused(setup):
    client, headers, _ = setup
    assert client.post("/decision/reviews", json={"event_id": 7, "answer": "DELETE"}, headers=headers).status_code == 422
    assert client.post("/decision/reviews", json={"event_id": 7, "answer": "APPROVE", "operator": "x"}, headers=headers).status_code == 422
    assert client.put("/decision/reviews", json={}).status_code == 405


def test_the_review_module_has_no_network_or_plant_path():
    """reviews.py is the one API module that writes, and only its own SQLite file; the read-only modules keep their scan."""
    import ast
    tree = ast.parse((Path(__file__).parent / "reviews.py").read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"psycopg2", "psycopg", "sqlalchemy", "paho", "socket", "subprocess", "requests", "httpx", "urllib", "ftplib", "smtplib"}
    assert "scripts.simulator.service" not in {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
