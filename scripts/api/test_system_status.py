"""Tests for ``GET /system/status`` (``scripts/api/system_status.py`` and the route in ``main.py``).

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

No database, broker or server is used: the storage object is a fake and the clock is a list the test moves by hand.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.encoders import jsonable_encoder

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import system_status as S  # noqa: E402
from scripts.api.test_plant_contract import _from_main  # noqa: E402


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Storage:
    """The one read method the status uses. ``rows`` is consumed one per call; an Exception in it is raised."""

    def __init__(self, *rows) -> None:
        self.rows, self.calls = list(rows), []

    def get_latest_measurement(self, **keys):
        self.calls.append(keys)
        row = self.rows.pop(0) if len(self.rows) > 1 else self.rows[0]
        if isinstance(row, Exception):
            raise row
        return row


def row(measurement_id: int) -> dict:
    return {"measurement_id": measurement_id, "timestamp": "t", "value": 500.0, "quality_status": "GOOD"}


def test_a_first_look_is_watching_and_never_a_change():
    clock = Clock()
    watch = S.FeedWatch(clock, window_seconds=180)
    feed = watch.observe(41)
    assert feed == {"state": "WATCHING", "watched_seconds": 0, "seconds_since_new_row": None, "window_seconds": 180}


def test_a_new_id_inside_the_window_is_updating_and_goes_idle_after_it():
    clock = Clock()
    watch = S.FeedWatch(clock, window_seconds=180)
    watch.observe(41)
    clock.now += 10
    feed = watch.observe(42)
    assert feed["state"] == "UPDATING" and feed["seconds_since_new_row"] == 0 and feed["watched_seconds"] == 10
    clock.now += 100
    assert watch.observe(42)["state"] == "UPDATING" and watch.observe(42)["seconds_since_new_row"] == 100
    clock.now += 81
    idle = watch.observe(42)
    assert idle["state"] == "IDLE" and idle["seconds_since_new_row"] == 181


def test_no_change_for_the_whole_window_is_idle_and_not_before():
    clock = Clock()
    watch = S.FeedWatch(clock, window_seconds=180)
    watch.observe(41)
    clock.now += 179
    assert watch.observe(41)["state"] == "WATCHING"
    clock.now += 1
    idle = watch.observe(41)
    assert idle["state"] == "IDLE" and idle["seconds_since_new_row"] is None


def test_a_row_found_after_nobody_looked_for_a_while_is_not_called_recent():
    clock = Clock()
    watch = S.FeedWatch(clock, window_seconds=180)
    watch.observe(41)
    clock.now += 3600
    feed = watch.observe(42)  # the row may be an hour old
    assert feed["state"] == "WATCHING" and feed["seconds_since_new_row"] is None and feed["watched_seconds"] == 0
    clock.now += 10
    assert watch.observe(43)["state"] == "UPDATING"


def test_an_empty_table_never_counts_as_a_change():
    clock = Clock()
    watch = S.FeedWatch(clock, window_seconds=60)
    for _ in range(3):
        clock.now += 30
        feed = watch.observe(None)
    assert feed["state"] == "IDLE" and feed["seconds_since_new_row"] is None


def test_read_reports_online_with_the_newest_id_and_asks_for_the_power_tag_of_the_600mw_lane():
    storage = Storage(row(7))
    status = S.read(storage, S.FeedWatch(Clock()))
    assert status.database == {"state": "ONLINE", "detail": None, "newest_measurement_id": 7}
    assert status.feed["state"] == "WATCHING" and status.feed["what_this_is"] == S.FEED_NOTE
    assert storage.calls[0]["parameter_id"] == S.POWER_PARAMETER_ID == 1
    assert set(storage.calls[0]) == {"source_id", "equipment_id", "parameter_id"}


def test_an_empty_database_is_online_with_no_id():
    status = S.read(Storage(None), S.FeedWatch(Clock()))
    assert status.database == {"state": "ONLINE", "detail": None, "newest_measurement_id": None}


def test_a_database_fault_returns_the_class_name_only_and_never_the_message():
    secret = 'connection to server at "db.internal" (10.1.2.3), port 5432 failed: FATAL: password authentication failed for user "postgres"'

    class OperationalError(Exception):
        pass

    status = S.read(Storage(OperationalError(secret)), S.FeedWatch(Clock()))
    assert status.database == {"state": "NOT_ANSWERING", "detail": "OperationalError", "newest_measurement_id": None}
    assert status.feed["state"] == "UNKNOWN" and status.feed["watched_seconds"] is None
    text = repr(jsonable_encoder(status))
    assert "password" not in text and "10.1.2.3" not in text and "postgres" not in text


def test_the_route_keeps_its_keys_and_stamps_status_in_the_system_lane():
    watch = S.FeedWatch(Clock())
    fn = _from_main("system_status", {"system_status_view": S, "postgres_storage": Storage(row(3)), "feed_watch": watch})
    body = fn()
    assert set(body) == {"status", "checked_utc", "database", "feed", "contract"}
    assert body["status"] == "success" and body["database"]["state"] == "ONLINE"
    contract = body["contract"]
    assert contract["value_origin"] == "STATUS" and contract["lane"] == "system" and contract["control_path"] is False
    assert contract["quality"] == [] and C.validate_stamp(contract) == []

    down = _from_main("system_status", {"system_status_view": S, "postgres_storage": Storage(RuntimeError("x")), "feed_watch": watch})()
    assert down["contract"]["quality"] == ["DATABASE_NOT_ANSWERING"] and down["database"]["detail"] == "RuntimeError"


def test_the_route_is_registered_as_a_get_in_the_system_lane_and_every_key_has_an_origin():
    route = C.route_lookup()[("GET", "/system/status")]
    assert [lane.value for lane in route.lanes] == ["system"] and not route.writes
    assert {k: C.origin_of(route, k) for k in ("status", "checked_utc", "database", "database.state", "feed.state", "contract")} == {
        "status": C.Origin.STATUS, "checked_utc": C.Origin.CONTEXT, "database": C.Origin.STATUS, "database.state": C.Origin.STATUS,
        "feed.state": C.Origin.STATUS, "contract": C.Origin.CONTEXT}


@pytest.mark.parametrize("word", ["broker", "mqtt", "socket", "paho"])
def test_the_module_never_claims_or_makes_a_broker_connection(word):
    source = (PROJECT_ROOT / "scripts" / "api" / "system_status.py").read_text(encoding="utf-8").lower()
    code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith(("#", '"', "*", "``")))
    # the words appear only in the explanation that the API does not contact the broker, never in an import or a call
    assert f"import {word}" not in code and f"{word}.connect" not in code and f"from {word}" not in code
