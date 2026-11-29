"""The Research passcode: the replay API answers its data routes only to a browser that has given the passcode.

The research results (stored replay, forecasts, decisions, sensor cards, outage risk, lineage) are confidential, so the
lock sits on the API itself, not only on the page: a request without a valid unlock gets 401 and no data.

* One passcode for the Research pages, set from a terminal on this computer (it is asked for and never shown):

      python -X utf8 -m scripts.api.research_lock set
      python -X utf8 -m scripts.api.research_lock status
      python -X utf8 -m scripts.api.research_lock clear

* It is kept only as a salted PBKDF2-SHA256 hash, in a file outside the repository (``AI_SCADA_RESEARCH_PASSCODE``,
  default ``~/.ai_scada_simulator/research_passcode.json``). With no passcode set, everything stays locked.
* Giving it (POST /research/session) returns a token the page sends as the ``X-Research-Token`` header. An unlock lasts
  8 hours at most and ends with Lock (POST /research/session/end), an API restart, or a new passcode.
* Five wrong passcodes in a row close the lock for 15 minutes.
* Open without the passcode: ``/health``, ``/system/status`` (no research data) and the session routes themselves.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

HEADER = "x-research-token"
OPEN_PATHS = frozenset({"/health", "/system/status", "/research/session", "/research/session/end"})
MIN_PASSCODE, MAX_PASSCODE = 4, 128
ITERATIONS = 600_000
MAX_FAILURES, LOCK_S, SESSION_S = 5, 15 * 60, 8 * 3600
NOTE = "The Research pages show confidential results. They open with the Research passcode and lock again after 8 hours."
SET_IT = "No Research passcode is set on this computer. Set one in a terminal: python -X utf8 -m scripts.api.research_lock set"


def default_path() -> Path:
    return Path(os.environ.get("AI_SCADA_RESEARCH_PASSCODE") or Path.home() / ".ai_scada_simulator" / "research_passcode.json")


def _utc(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Refused(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


class Lock:
    """The passcode file and the open unlocks. Unlocks live in memory only, so an API restart locks every browser."""

    def __init__(self, path: Any, iterations: int = ITERATIONS, clock=time.time) -> None:
        self.path, self.iterations, self.clock = Path(path), iterations, clock
        self._guard = threading.Lock()
        self._sessions: Dict[str, tuple] = {}  # sha256 of the token -> (expires, hash of the passcode it was opened with)
        self._failures, self._closed_until = 0, 0.0
        self._cache: tuple = (None, None)  # (mtime_ns, record)

    def _record(self) -> Optional[Dict[str, Any]]:
        try:
            mtime = self.path.stat().st_mtime_ns
        except OSError:
            return None
        if self._cache[0] != mtime:
            try:
                record = json.loads(self.path.read_text(encoding="utf-8"))
                record = {"salt": bytes.fromhex(record["salt"]), "hash": bytes.fromhex(record["hash"]), "iterations": int(record["iterations"])}
            except (OSError, ValueError, KeyError, TypeError):
                record = None  # an unreadable file locks everything rather than opening anything
            self._cache = (mtime, record)
        return self._cache[1]

    def is_set(self) -> bool:
        return self._record() is not None

    def set_passcode(self, passcode: str) -> None:
        if not MIN_PASSCODE <= len(passcode) <= MAX_PASSCODE:
            raise ValueError(f"the passcode must have {MIN_PASSCODE} to {MAX_PASSCODE} characters")
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), salt, self.iterations)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps({"salt": salt.hex(), "hash": digest.hex(), "iterations": self.iterations,
                                    "set_utc": _utc(self.clock())}), encoding="utf-8")
        os.replace(temp, self.path)

    def clear(self) -> bool:
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False

    def unlock(self, passcode: str) -> Dict[str, str]:
        now = self.clock()
        with self._guard:
            if now < self._closed_until:
                raise Refused(429, f"Too many wrong passcodes. Try again after {_utc(self._closed_until)}.")
        record = self._record()
        if record is None:
            raise Refused(503, SET_IT)
        good = hmac.compare_digest(record["hash"], hashlib.pbkdf2_hmac("sha256", passcode.encode("utf-8"), record["salt"], record["iterations"]))
        with self._guard:
            if not good:
                self._failures += 1
                if self._failures >= MAX_FAILURES:
                    self._failures, self._closed_until = 0, now + LOCK_S
                raise Refused(401, "The passcode is wrong.")
            self._failures = 0
            self._sessions = {d: s for d, s in self._sessions.items() if s[0] > now}
            token, expires = secrets.token_urlsafe(32), now + SESSION_S
            self._sessions[_digest(token)] = (expires, record["hash"])
        return {"token": token, "expires_utc": _utc(expires)}

    def expires(self, token: Optional[str]) -> Optional[float]:
        """When this unlock ends, or None when it is not (or no longer) valid."""
        if not token:
            return None
        record = self._record()
        with self._guard:
            session = self._sessions.get(_digest(token))
            if session is None:
                return None
            if session[0] <= self.clock() or record is None or not hmac.compare_digest(session[1], record["hash"]):
                del self._sessions[_digest(token)]
                return None
            return session[0]

    def end(self, token: Optional[str]) -> None:
        if token:
            with self._guard:
                self._sessions.pop(_digest(token), None)


class _Wiring:
    """Set by ``install`` and by the tests; created on first use otherwise."""
    lock: Optional[Lock] = None


def configure(lock: Optional[Lock] = None) -> Lock:
    _Wiring.lock = lock or Lock(default_path())
    return _Wiring.lock


def _lock() -> Lock:
    return _Wiring.lock or configure()


class ResearchLockMiddleware:
    """Refuses every request without a valid unlock, except OPTIONS (CORS preflight) and the open paths."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or scope["path"] in OPEN_PATHS:
            return await self.app(scope, receive, send)
        token = next((v.decode("latin-1") for k, v in scope["headers"] if k == HEADER.encode()), None)
        if _lock().expires(token) is not None:
            return await self.app(scope, receive, send)
        detail = "The Research pages are locked. Give the Research passcode." if _lock().is_set() else SET_IT
        await JSONResponse({"status": "locked", "detail": detail, "note": NOTE}, 401)(scope, receive, send)


class Passcode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passcode: str = Field(min_length=1, max_length=MAX_PASSCODE)


router = APIRouter(prefix="/research/session", tags=["research passcode"])


@router.get("")
def research_session(request: Request) -> dict:
    """Whether this browser has unlocked the Research pages, and whether a passcode is set at all."""
    lock = _lock()
    expires = lock.expires(request.headers.get(HEADER))
    return {"status": "unlocked" if expires else "locked", "passcode_set": lock.is_set(),
            "expires_utc": _utc(expires) if expires else None, "note": NOTE}


@router.post("")
def research_unlock(body: Passcode):
    """Give the passcode; the reply's token unlocks the Research routes for 8 hours at most."""
    try:
        opened = _lock().unlock(body.passcode)
    except Refused as refused:
        return JSONResponse({"status": "refused", "detail": refused.detail, "token": None, "expires_utc": None, "note": NOTE}, refused.status)
    return {"status": "unlocked", "detail": "The Research pages are open.", **opened, "note": NOTE}


@router.post("/end")
def research_lock_again(request: Request) -> dict:
    """Lock the Research pages again for this browser."""
    _lock().end(request.headers.get(HEADER))
    return {"status": "locked", "note": NOTE}


def install(app: FastAPI) -> None:
    """Mount the session routes and the lock. Call it before CORS is added, so a refusal still carries the CORS headers."""
    configure()
    app.include_router(router)
    app.add_middleware(ResearchLockMiddleware)


def _ask_passcode() -> str:
    first = getpass.getpass("New Research passcode (not shown): ")
    if getpass.getpass("Same passcode again: ") != first:
        raise ValueError("the two passcodes differ")
    return first


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -X utf8 -m scripts.api.research_lock", description="The Research passcode of the replay API.")
    sub = parser.add_subparsers(dest="verb", required=True)
    sub.add_parser("set", help="set or change the passcode; asks for it twice and ends every open unlock")
    sub.add_parser("status", help="say whether a passcode is set")
    sub.add_parser("clear", help="remove the passcode; the Research pages then stay locked for everyone")
    args = parser.parse_args(argv)
    lock = Lock(default_path())
    try:
        if args.verb == "set":
            lock.set_passcode(_ask_passcode())
            print(f"Done: the Research passcode is set ({lock.path}). Open unlocks have ended.")
        elif args.verb == "clear":
            print("Done: the passcode is removed; Research stays locked." if lock.clear() else "No passcode was set.")
        else:
            print(f"A Research passcode is set ({lock.path})." if lock.is_set() else SET_IT)
    except ValueError as error:
        print(f"Not done: {error}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
