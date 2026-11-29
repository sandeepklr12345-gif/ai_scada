"""Operator answers to stored decision events: the only write route of the replay API that a person uses.

An answer records what a signed-in operator said about one stored decision. It is a review record in the operator log
and nothing else: it reaches no plant, no controller and no model, and it changes no stored decision.

* Who: the operator accounts and sign-in of ``scripts/simulator/access.py`` (one sign-in serves both services).
* What, by level of the stored decision (the decision engine's rules, see frontend/src/views/levels.ts):
  LEVEL_2 (approval required) is answered with APPROVE or REJECT; LEVEL_3 (human only, the system informs) with
  ACKNOWLEDGE. OVERRIDE (the operator decided otherwise) is open at both levels and needs a note saying what was done.
* Each decision is answered once. The log is append-only; there is no edit or delete route.
* Where: a local SQLite file outside the repository (``AI_SCADA_REVIEWS_DB``), never PostgreSQL, so the stored replay
  data stays exactly as recorded.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from scripts.simulator.access import REVIEWERS, Denied, Roster, default_path as roster_path

ANSWERS: Dict[str, frozenset] = {"LEVEL_2": frozenset({"APPROVE", "REJECT", "OVERRIDE"}), "LEVEL_3": frozenset({"ACKNOWLEDGE", "OVERRIDE"})}
NEEDS_NOTE = frozenset({"OVERRIDE"})
NOTE = "An answer is a record in the operator log. It reaches no plant, controller or model and changes no stored decision."
SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE, event_timestamp TEXT NOT NULL,
    level TEXT NOT NULL, decision_action TEXT, answer TEXT NOT NULL, note TEXT NOT NULL, operator_id TEXT NOT NULL,
    operator_name TEXT NOT NULL, role TEXT NOT NULL, utc TEXT NOT NULL);
"""


def default_path() -> Path:
    return Path(os.environ.get("AI_SCADA_REVIEWS_DB") or Path.home() / ".ai_scada_simulator" / "replay_reviews.sqlite")


class ReviewLog:
    def __init__(self, path: Any) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)

    def add(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The stored row, or None when the decision was answered already."""
        row = {**row, "utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with self._lock:
            try:
                cur = self._db.execute(f"INSERT INTO reviews ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
                self._db.commit()
            except sqlite3.IntegrityError:
                return None
        return {"id": cur.lastrowid, **row}

    def recent(self, limit: int) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM reviews ORDER BY id DESC LIMIT ?", (limit,))]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_id: int = Field(ge=1)
    answer: Literal["ACKNOWLEDGE", "APPROVE", "REJECT", "OVERRIDE"]
    note: str = Field(default="", max_length=300)


class _Wiring:
    """Set once by main.py (``configure``) and by the tests."""
    find_event: Callable[[int], Optional[Dict[str, Any]]] = staticmethod(lambda _id: None)
    roster: Optional[Roster] = None
    log: Optional[ReviewLog] = None


def configure(find_event: Callable[[int], Optional[Dict[str, Any]]], roster: Optional[Roster] = None, log: Optional[ReviewLog] = None) -> None:
    _Wiring.find_event = staticmethod(find_event)
    _Wiring.roster = roster or Roster(roster_path())
    _Wiring.log = log or ReviewLog(default_path())


def _refuse(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"status": "refused", "detail": detail, "note": NOTE}, status)


router = APIRouter(prefix="/decision/reviews", tags=["operator answers to stored decisions (review log only)"])


@router.get("")
def list_reviews(limit: int = Query(50, ge=1, le=500)) -> Dict[str, Any]:
    """Newest first."""
    return {"status": "success", "note": NOTE, "reviews": _Wiring.log.recent(limit) if _Wiring.log else []}


@router.post("")
def add_review(request: Request, body: Answer) -> JSONResponse:
    if _Wiring.roster is None or _Wiring.log is None:
        return _refuse(503, "The review log is not set up.")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    try:
        who = _Wiring.roster.who(token.strip() if scheme.lower() == "bearer" else None)
    except Denied as denied:
        return _refuse(401, str(denied))
    if who["role"] not in REVIEWERS:
        return _refuse(403, f"The {who['role']} role cannot answer stored decisions.")
    event = _Wiring.find_event(body.event_id)
    if event is None:
        return _refuse(404, "No stored decision event with this id among the recent ones.")
    level = (event.get("decision") or {}).get("level")
    allowed = ANSWERS.get(level or "")
    if not allowed:
        return _refuse(409, "This stored decision has no readable level, so it cannot be answered.")
    if body.answer not in allowed:
        return _refuse(409, f"A {level} decision is answered with {' or '.join(sorted(allowed))}.")
    if body.answer in NEEDS_NOTE and not body.note:
        return _refuse(422, "An override needs a note saying what was done instead.")
    stored = _Wiring.log.add({"event_id": body.event_id, "event_timestamp": str(event.get("timestamp")), "level": level,
                              "decision_action": (event.get("decision") or {}).get("action"), "answer": body.answer,
                              "note": body.note, "operator_id": who["id"], "operator_name": who["name"], "role": who["role"]})
    if stored is None:
        return _refuse(409, "This decision has been answered already. The log keeps the first answer.")
    return JSONResponse({"status": "success", "note": NOTE, "review": stored})
