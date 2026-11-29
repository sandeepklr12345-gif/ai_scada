"""The Research passcode: data routes answer only after the passcode is given, and a refusal holds no data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from scripts.api import contract as C
from scripts.api import research_lock as RL

PASSCODE = "test-passcode-for-ci"  # a test value only, never a real passcode
ORIGIN = "http://127.0.0.1:5173"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def lock(tmp_path, clock):
    lock = RL.Lock(tmp_path / "passcode.json", iterations=1000, clock=clock)
    lock.set_passcode(PASSCODE)
    RL.configure(lock)
    yield lock
    RL._Wiring.lock = None


def _app() -> FastAPI:
    """Built like main.py: the lock inside CORS, the contract guard outside both."""
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/runtime/latest")
    def latest():
        return {"status": "success", "measurement": {"power": 512.0}}

    app.include_router(RL.router)
    app.add_middleware(RL.ResearchLockMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    C.install_contract(app)
    return app


@pytest.fixture()
def client(lock):
    return TestClient(_app())


def unlock(client, passcode=PASSCODE):
    return client.post("/research/session", json={"passcode": passcode})


def test_data_routes_are_refused_without_the_passcode_and_the_refusal_holds_no_data(client):
    response = client.get("/runtime/latest", headers={"Origin": ORIGIN})
    assert response.status_code == 401 and response.json()["status"] == "locked"
    assert "512" not in response.text and "measurement" not in response.text
    assert response.headers["access-control-allow-origin"] == ORIGIN  # the page can read why it was refused


def test_open_paths_answer_without_the_passcode(client):
    assert client.get("/health").status_code == 200
    body = client.get("/research/session").json()
    assert body["status"] == "locked" and body["passcode_set"] is True and body["expires_utc"] is None


def test_the_right_passcode_unlocks_for_eight_hours_then_locks_again(client, clock):
    opened = unlock(client)
    assert opened.status_code == 200
    token = opened.json()["token"]
    headers = {RL.HEADER: token}
    assert client.get("/runtime/latest", headers=headers).json()["measurement"]["power"] == 512.0
    assert client.get("/research/session", headers=headers).json()["status"] == "unlocked"
    clock.now += RL.SESSION_S + 1
    assert client.get("/runtime/latest", headers=headers).status_code == 401


def test_lock_ends_the_unlock(client):
    headers = {RL.HEADER: unlock(client).json()["token"]}
    assert client.post("/research/session/end", headers=headers).json()["status"] == "locked"
    assert client.get("/runtime/latest", headers=headers).status_code == 401


def test_a_wrong_or_made_up_token_is_refused(client):
    unlock(client)
    assert client.get("/runtime/latest", headers={RL.HEADER: "made-up"}).status_code == 401


def test_a_wrong_passcode_is_refused_and_five_close_the_lock_for_fifteen_minutes(client, clock):
    for _ in range(RL.MAX_FAILURES - 1):
        assert unlock(client, "wrong-passcode").status_code == 401
    assert unlock(client).status_code == 200  # a right one resets the count
    for _ in range(RL.MAX_FAILURES):
        unlock(client, "wrong-passcode")
    closed = unlock(client)
    assert closed.status_code == 429 and closed.json()["token"] is None  # even the right passcode waits
    clock.now += RL.LOCK_S + 1
    assert unlock(client).status_code == 200


def test_a_new_passcode_ends_every_open_unlock(client, lock):
    headers = {RL.HEADER: unlock(client).json()["token"]}
    lock.set_passcode("another-passcode")
    assert client.get("/runtime/latest", headers=headers).status_code == 401
    assert unlock(client).status_code == 401
    assert unlock(client, "another-passcode").status_code == 200


def test_with_no_passcode_set_everything_stays_locked(client, lock):
    lock.clear()
    assert unlock(client).status_code == 503
    refused = client.get("/runtime/latest")
    assert refused.status_code == 401 and "research_lock set" in refused.json()["detail"]
    assert client.get("/research/session").json()["passcode_set"] is False


def test_a_damaged_passcode_file_locks_rather_than_opens(client, lock):
    lock.path.write_text("{ not json", encoding="utf-8")
    assert unlock(client).status_code == 503 and client.get("/runtime/latest").status_code == 401


def test_the_file_keeps_only_a_salted_hash(lock):
    stored = json.loads(lock.path.read_text(encoding="utf-8"))
    assert set(stored) == {"salt", "hash", "iterations", "set_utc"} and PASSCODE not in lock.path.read_text(encoding="utf-8")


def test_a_short_passcode_is_not_accepted(lock):
    with pytest.raises(ValueError):
        lock.set_passcode("abc")


def test_cors_preflight_for_the_token_header_passes_the_lock(client):
    response = client.options("/runtime/latest", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET",
                                                          "Access-Control-Request-Headers": RL.HEADER})
    assert response.status_code == 200


def test_main_installs_the_lock_before_cors():
    source = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
    assert 0 < source.index("research_lock.install(app)") < source.index("CORSMiddleware,")
