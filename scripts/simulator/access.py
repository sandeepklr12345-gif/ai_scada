"""Who may command the simulated plant: named operator accounts, signed in with an ID and a password.

Built after the usual control-room practice (IEC 62443-3-3 SR 1.1 and SR 2.1; NERC CIP-007 R5):

* every person has an own account; there is no shared or default account and none is created by this code;
* a role says which commands the account may send: OPERATOR runs the unit, INSTRUCTOR also drives the training
  scenario (faults, speed, wear, pause);
* passwords are kept only as salted PBKDF2-SHA256 hashes; a wrong ID and a wrong password get the same answer;
* five wrong passwords in a row lock the account for 15 minutes;
* a sign-in lasts one shift (8 hours) at most and ends at sign-out. Sessions are kept in the same file as sha256 hashes
  of their tokens, so the simulator and the replay API (which records answers to stored decisions) accept the same
  sign-in, and a stolen copy of the file holds no usable token.

Accounts are kept in their own SQLite file, outside the repository, and are managed from a terminal on this computer:

    python -X utf8 -m scripts.simulator.access add OP-1042 "A. Kumar" operator
    python -X utf8 -m scripts.simulator.access list
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

ROLES: Dict[str, frozenset] = {
    "OPERATOR": frozenset({"setpoint", "follow", "mode", "output", "start", "stop", "emergency_stop", "reset_trip", "acknowledge",
                           "maintenance", "advice", "cooling_advice"}),
}
ROLES["INSTRUCTOR"] = ROLES["OPERATOR"] | {"fault", "speed", "wear_factor", "pause"}
REVIEWERS = frozenset(ROLES)  # every role may answer a stored replay decision
ID_RULE = re.compile(r"^[A-Z0-9][A-Z0-9-]{2,19}$")
NAME_RULE = re.compile(r"^[\w .'-]{1,40}$")
MIN_PASSWORD, MAX_PASSWORD = 8, 128
ITERATIONS = 600_000
MAX_FAILURES, LOCK_S, SHIFT_S = 5, 15 * 60, 8 * 3600
WRONG = "The operator ID or password is wrong."

SCHEMA = """
CREATE TABLE IF NOT EXISTS operators (id TEXT PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, salt BLOB NOT NULL, hash BLOB NOT NULL,
    iterations INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1, failures INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0,
    created_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (digest TEXT PRIMARY KEY, operator_id TEXT NOT NULL, expires REAL NOT NULL);
"""


def default_path() -> Path:
    return Path(os.environ.get("AI_SCADA_SIM_OPERATORS") or Path.home() / ".ai_scada_simulator" / "operators.sqlite")


class Denied(Exception):
    """A sign-in or command that is not allowed; the message can be shown as it is."""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _hash(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


class Roster:
    """The accounts and the signed-in sessions. ``clock`` is replaceable for tests."""

    def __init__(self, path: Any, iterations: int = ITERATIONS, clock=time.time) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.iterations, self.clock = iterations, clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._dummy = _hash("not a password", b"0" * 16, iterations)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- accounts (terminal only)

    def add(self, operator_id: str, name: str, role: str, password: str) -> None:
        operator_id, role, name = operator_id.strip().upper(), role.strip().upper(), name.strip()
        if not ID_RULE.match(operator_id):
            raise ValueError("an ID has 3 to 20 capital letters, digits and dashes, for example OP-1042")
        if not NAME_RULE.match(name):
            raise ValueError("a name has at most 40 letters, digits, spaces and . ' -")
        if role not in ROLES:
            raise ValueError(f"the role is one of {', '.join(ROLES)}")
        self._check_password(password, operator_id)
        salt = secrets.token_bytes(16)
        with self._lock:
            try:
                self._db.execute("INSERT INTO operators (id, name, role, salt, hash, iterations, created_utc) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (operator_id, name, role, salt, _hash(password, salt, self.iterations), self.iterations,
                                  datetime.now(timezone.utc).isoformat(timespec="seconds")))
                self._db.commit()
            except sqlite3.IntegrityError:
                raise ValueError(f"{operator_id} exists already") from None

    def set_password(self, operator_id: str, password: str) -> None:
        self._check_password(password, operator_id)
        salt = secrets.token_bytes(16)
        self._update(operator_id, "salt = ?, hash = ?, iterations = ?, failures = 0, locked_until = 0",
                     (salt, _hash(password, salt, self.iterations), self.iterations))

    def set_role(self, operator_id: str, role: str) -> None:
        """A new role applies at the account's next request: the role is read fresh, so no sign-in is ended."""
        role = role.strip().upper()
        if role not in ROLES:
            raise ValueError(f"the role is one of {', '.join(ROLES)}")
        self._update(operator_id, "role = ?", (role,))

    def set_active(self, operator_id: str, active: bool) -> None:
        self._update(operator_id, "active = ?, failures = 0, locked_until = 0", (int(active),))
        if not active:
            self._end_sessions_of(operator_id)

    def remove(self, operator_id: str) -> None:
        self._update(operator_id, None, ())
        self._end_sessions_of(operator_id)

    def accounts(self) -> list:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT id, name, role, active, failures, locked_until, created_utc FROM operators ORDER BY id")]

    @staticmethod
    def _check_password(password: str, operator_id: str) -> None:
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise ValueError(f"a password has {MIN_PASSWORD} to {MAX_PASSWORD} characters")
        if operator_id.strip().upper() in password.upper():
            raise ValueError("the password must not contain the ID")

    def _update(self, operator_id: str, assignments: Optional[str], args: tuple) -> None:
        key = operator_id.strip().upper()
        with self._lock:
            sql = f"UPDATE operators SET {assignments} WHERE id = ?" if assignments else "DELETE FROM operators WHERE id = ?"
            if self._db.execute(sql, (*args, key)).rowcount == 0:
                raise ValueError(f"there is no {key}")
            self._db.commit()

    # ---- sessions

    def sign_in(self, operator_id: str, password: str) -> Dict[str, Any]:
        """A new session, or Denied. The same work is done for an unknown ID, so the answer time does not tell."""
        key, now = operator_id.strip().upper(), self.clock()
        with self._lock:
            row = self._db.execute("SELECT * FROM operators WHERE id = ?", (key,)).fetchone()
            if row is None:
                hmac.compare_digest(self._dummy, _hash(password, b"1" * 16, self.iterations))
                raise Denied(WRONG)
            if row["locked_until"] > now:
                raise Denied(f"Locked after {MAX_FAILURES} wrong passwords. Try again in {int((row['locked_until'] - now) // 60) + 1} min.")
            good = hmac.compare_digest(row["hash"], _hash(password, row["salt"], row["iterations"]))
            if not good:
                failures = row["failures"] + 1
                locked = now + LOCK_S if failures >= MAX_FAILURES else 0
                self._db.execute("UPDATE operators SET failures = ?, locked_until = ? WHERE id = ?", (0 if locked else failures, locked, key))
                self._db.commit()
                raise Denied(f"Locked after {MAX_FAILURES} wrong passwords. Try again in {LOCK_S // 60} min." if locked else WRONG)
            if not row["active"]:
                raise Denied("This account is disabled.")
            self._db.execute("UPDATE operators SET failures = 0, locked_until = 0 WHERE id = ?", (key,))
            self._db.commit()
            token = secrets.token_urlsafe(32)
            self._db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            self._db.execute("INSERT INTO sessions (digest, operator_id, expires) VALUES (?, ?, ?)", (_digest(token), key, now + SHIFT_S))
            self._db.commit()
        return {"token": token, "expires_in_s": SHIFT_S, **self._who(row)}

    def who(self, token: Optional[str]) -> Dict[str, Any]:
        """The signed-in operator behind a token, read fresh from the roster, or Denied."""
        if not token:
            raise Denied("Sign in first.")
        digest, now = _digest(token), self.clock()
        with self._lock:
            found = self._db.execute("SELECT operator_id, expires FROM sessions WHERE digest = ?", (digest,)).fetchone()
            if found is None or found["expires"] <= now:
                self._end(digest)
                raise Denied("Your sign-in has ended. Sign in again.")
            row = self._db.execute("SELECT * FROM operators WHERE id = ?", (found["operator_id"],)).fetchone()
            if row is None or not row["active"]:
                self._end(digest)
                raise Denied("This account is no longer active.")
        return {**self._who(row), "expires_in_s": int(found["expires"] - now)}

    def sign_out(self, token: Optional[str]) -> None:
        if token:
            with self._lock:
                self._end(_digest(token))

    def _end(self, digest: str) -> None:
        self._db.execute("DELETE FROM sessions WHERE digest = ?", (digest,))
        self._db.commit()

    def _end_sessions_of(self, operator_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM sessions WHERE operator_id = ?", (operator_id.strip().upper(),))
            self._db.commit()

    @staticmethod
    def _who(row: sqlite3.Row) -> Dict[str, Any]:
        return {"id": row["id"], "name": row["name"], "role": row["role"], "actions": sorted(ROLES[row["role"]])}


def _ask_password() -> str:
    first = getpass.getpass("Password (not shown): ")
    if getpass.getpass("Same password again: ") != first:
        raise ValueError("the two passwords differ")
    return first


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -X utf8 -m scripts.simulator.access", description="Operator accounts of the simulated plant.")
    sub = parser.add_subparsers(dest="verb", required=True)
    add = sub.add_parser("add", help="add an account; asks for the password")
    add.add_argument("id"), add.add_argument("name"), add.add_argument("role", type=str.upper, choices=sorted(ROLES))
    for verb, text in (("password", "set a new password; also unlocks"), ("disable", "stop the account and end its sign-ins"),
                       ("enable", "allow the account again"), ("remove", "delete the account")):
        sub.add_parser(verb, help=text).add_argument("id")
    role = sub.add_parser("role", help="change the account's role; it applies at once")
    role.add_argument("id"), role.add_argument("role", type=str.upper, choices=sorted(ROLES))
    sub.add_parser("list", help="show the accounts")
    args = parser.parse_args(argv)
    roster = Roster(default_path())
    try:
        if args.verb == "add":
            roster.add(args.id, args.name, args.role, _ask_password())
        elif args.verb == "password":
            roster.set_password(args.id, _ask_password())
        elif args.verb == "role":
            roster.set_role(args.id, args.role)
        elif args.verb in ("disable", "enable"):
            roster.set_active(args.id, args.verb == "enable")
        elif args.verb == "remove":
            roster.remove(args.id)
        else:
            for a in roster.accounts():
                state = "active" if a["active"] else "disabled"
                if a["locked_until"] > time.time():
                    state += ", locked"
                print(f"{a['id']:<20} {a['role']:<10} {state:<16} {a['name']}")
            return 0
    except ValueError as error:
        print(f"Not done: {error}.", file=sys.stderr)
        return 1
    finally:
        roster.close()
    print(f"Done: {args.verb} {args.id.upper()}. Accounts are in {default_path()}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
