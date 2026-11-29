"""Read-only system status for the header of the dashboard: does the database answer, and are new rows arriving.

``GET /system/status`` (see ``docs/API_CONTRACT.md``). Two facts, each from something this API can see by itself:

* ``database``: one read of the newest 600 MW power measurement through the storage object, the same read
  ``/runtime/latest`` makes. ``ONLINE`` when the read returns (even with no row), ``NOT_ANSWERING`` when it raises.
  Only the exception's class name is returned, never its message: a driver message can carry the host and user name.
* ``feed``: whether the newest stored measurement id changed while this API process was watching. ``UPDATING`` when a new
  row appeared within the last ``FEED_WINDOW_SECONDS``, ``IDLE`` when the API has watched at least that long and saw
  none, ``WATCHING`` before that, ``UNKNOWN`` when the database does not answer. The API looks only when the route is
  called, so ``seconds_since_new_row`` counts from the look that noticed the row. A row first seen after a gap of more
  than ``LOOK_GAP_SECONDS`` between looks is not called recent: the watch starts again.

This is **not a test of the MQTT broker**. The API never contacts the broker (the API modules have no network path, see
``test_api_contract.py``), so it cannot say whether the broker is up, only whether rows are being stored. The row ids come
from whatever stores them: the MQTT subscribers, a replay script, or a person with a database client. Nothing is written,
and the only memory is in this process: after a restart the feed starts again at ``WATCHING``.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from scripts.api import lane_keys
from scripts.api.contract import Lane, Origin, stamp

DOMAIN = "600MW"
POWER_PARAMETER_ID = 1
FEED_WINDOW_SECONDS = 180
LOOK_GAP_SECONDS = 60  # looks further apart than this do not count as watching: nobody knows when a row came in between

FEED_NOTE = ("Whether a new row was stored while this API watched. It is not a test of the MQTT broker, "
             "which this API never contacts.")
TIME_BASIS = "wall clock of the machine running the API, at the moment of the request"


class FeedWatch:
    """Remembers, in memory only, when the newest stored measurement id last changed while this process was watching."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, window_seconds: int = FEED_WINDOW_SECONDS) -> None:
        self._clock = clock
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._began: Optional[float] = None
        self._looked: Optional[float] = None
        self._last_id: Optional[int] = None
        self._changed_at: Optional[float] = None

    def observe(self, newest_id: Optional[int]) -> Dict[str, Any]:
        """Record what the database showed just now and return the feed block. A first look is never a change."""
        now = self._clock()
        with self._lock:
            if self._began is None:
                self._began = now
            if newest_id is not None:
                if self._last_id is not None and newest_id != self._last_id:
                    if self._looked is not None and now - self._looked > LOOK_GAP_SECONDS:
                        self._began, self._changed_at = now, None
                    else:
                        self._changed_at = now
                self._last_id = newest_id
            self._looked = now
            watched = now - self._began
            since = None if self._changed_at is None else now - self._changed_at
        if since is not None and since <= self.window_seconds:
            state = "UPDATING"
        elif watched >= self.window_seconds:
            state = "IDLE"
        else:
            state = "WATCHING"
        return {"state": state, "watched_seconds": int(watched), "seconds_since_new_row": None if since is None else int(since),
                "window_seconds": self.window_seconds}


@dataclass(frozen=True)
class SystemStatus:
    checked_utc: str
    database: Dict[str, Any]
    feed: Dict[str, Any]


def read(storage: Any, watch: FeedWatch) -> SystemStatus:
    """Ask the storage object for the newest power measurement and report what that shows. Never raises for a database fault."""
    checked = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    key = lane_keys.key_for(DOMAIN)
    try:
        row = storage.get_latest_measurement(source_id=key.source_id, equipment_id=key.equipment_id, parameter_id=POWER_PARAMETER_ID)
    except Exception as error:  # a driver can raise many classes; the caller only needs to know the database did not answer
        database = {"state": "NOT_ANSWERING", "detail": type(error).__name__, "newest_measurement_id": None}
        feed = {"state": "UNKNOWN", "watched_seconds": None, "seconds_since_new_row": None, "window_seconds": watch.window_seconds}
    else:
        newest = None if row is None else row.get("measurement_id")
        database = {"state": "ONLINE", "detail": None, "newest_measurement_id": newest}
        feed = watch.observe(newest)
    feed["what_this_is"] = FEED_NOTE
    return SystemStatus(checked_utc=checked, database=database, feed=feed)


def status_stamp(database_state: str) -> Dict[str, Any]:
    """Contract block: STATUS in the system lane, never a process value."""
    return stamp(Origin.STATUS, Lane.SYSTEM, source_id="this API process and its PostgreSQL connection", time_basis=TIME_BASIS,
                 quality=[] if database_state == "ONLINE" else ["DATABASE_NOT_ANSWERING"])
