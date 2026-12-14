"""History of the simulated plant in its own SQLite file. Never PostgreSQL, never the replay's data.

The default file is outside the repository, because the repository sits in a synced folder and this file changes every
few seconds. Set ``AI_SCADA_SIM_DB`` to move it.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

MAX_SAMPLES, MAX_LOG = 50_000, 20_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS samples (id INTEGER PRIMARY KEY, run TEXT NOT NULL, clock_s REAL NOT NULL, tags TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS samples_run ON samples (run, clock_s);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, run TEXT NOT NULL, utc TEXT NOT NULL, clock_s REAL NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY, run TEXT NOT NULL, utc TEXT NOT NULL, clock_s REAL NOT NULL, operator TEXT NOT NULL,
    action TEXT NOT NULL, args TEXT NOT NULL, result TEXT NOT NULL, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS forecast_checks (id INTEGER PRIMARY KEY, run TEXT NOT NULL, issued_s REAL NOT NULL, tag TEXT NOT NULL, minutes INTEGER NOT NULL,
    ai REAL NOT NULL, ai_low REAL NOT NULL, ai_high REAL NOT NULL, persistence REAL NOT NULL, truth REAL NOT NULL);
CREATE INDEX IF NOT EXISTS forecast_checks_run ON forecast_checks (run);
CREATE TABLE IF NOT EXISTS machine_estimates (id INTEGER PRIMARY KEY, run TEXT NOT NULL, machine TEXT NOT NULL, life INTEGER NOT NULL, clock_s REAL NOT NULL,
    hours REAL NOT NULL, basis TEXT NOT NULL, ai_low REAL, ai_mid REAL, ai_high REAL, ai_c168 REAL, ai_c720 REAL,
    hours_low REAL, hours_mid REAL, hours_high REAL, hours_c168 REAL, hours_c720 REAL);
CREATE INDEX IF NOT EXISTS machine_estimates_run ON machine_estimates (run);
CREATE TABLE IF NOT EXISTS machine_lives (id INTEGER PRIMARY KEY, run TEXT NOT NULL, machine TEXT NOT NULL, life INTEGER NOT NULL, clock_s REAL NOT NULL,
    end_hours REAL NOT NULL, how TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS advice_checks (id INTEGER PRIMARY KEY, run TEXT NOT NULL, advice_id INTEGER NOT NULL, machine TEXT NOT NULL, life INTEGER NOT NULL,
    clock_s REAL NOT NULL, hours REAL NOT NULL, level TEXT NOT NULL, basis TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS warning_checks (id INTEGER PRIMARY KEY, run TEXT NOT NULL, alarm TEXT NOT NULL, tag TEXT NOT NULL, minutes INTEGER NOT NULL,
    clock_s REAL NOT NULL, outcome TEXT NOT NULL, settled_s REAL NOT NULL);
CREATE TABLE IF NOT EXISTS alarm_crossings (id INTEGER PRIMARY KEY, run TEXT NOT NULL, alarm TEXT NOT NULL, tag TEXT NOT NULL, clock_s REAL NOT NULL, warned INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cooling_faults (id INTEGER PRIMARY KEY, run TEXT NOT NULL, fault TEXT NOT NULL, on_s REAL NOT NULL, off_s REAL NOT NULL,
    d0_s REAL, d0_lowered_s REAL, d1_s REAL, d2_s REAL, sensor_s REAL);
CREATE TABLE IF NOT EXISTS cooling_episodes (id INTEGER PRIMARY KEY, run TEXT NOT NULL, clock_s REAL NOT NULL, detector TEXT NOT NULL, kind TEXT NOT NULL,
    fault TEXT, delay_s REAL);
"""
CHECK_TABLES = ("forecast_checks", "machine_estimates", "machine_lives", "advice_checks", "warning_checks", "alarm_crossings",
                "cooling_faults", "cooling_episodes")
MAX_CHECKS = 50_000  # rows kept per table, all runs together


def default_path() -> Path:
    return Path(os.environ.get("AI_SCADA_SIM_DB") or Path.home() / ".ai_scada_simulator" / "history.sqlite")


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    """One connection shared under a lock. ``run`` is new for every start of the service: runs are never joined."""

    def __init__(self, path: Any) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.run = uuid.uuid4().hex[:12]
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.commit()
            self._db.close()

    # ---- writes

    def add_samples(self, rows: Sequence[Any]) -> None:
        """Rows of (clock_s, tags)."""
        with self._lock:
            self._db.executemany("INSERT INTO samples (run, clock_s, tags) VALUES (?, ?, ?)",
                                 [(self.run, c, json.dumps({k: round(v, 3) for k, v in t.items()})) for c, t in rows])
            self._db.execute("DELETE FROM samples WHERE id <= (SELECT MAX(id) FROM samples) - ?", (MAX_SAMPLES,))
            self._db.commit()

    def add_event(self, event: Mapping[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT INTO events (run, utc, clock_s, kind, text) VALUES (?, ?, ?, ?, ?)",
                             (self.run, _utc(), event["clock_s"], event["kind"], event["text"]))
            self._db.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events) - ?", (MAX_LOG,))
            self._db.commit()

    def begin_command(self, clock_s: float, operator: str, action: str, args: Mapping[str, Any]) -> int:
        """Logged before it is applied: a command that cannot be logged is not carried out."""
        with self._lock:
            row = self._db.execute("INSERT INTO commands (run, utc, clock_s, operator, action, args, result, text) VALUES (?, ?, ?, ?, ?, ?, 'RECEIVED', '')",
                                   (self.run, _utc(), clock_s, operator, action, json.dumps(dict(args))))
            self._db.commit()
            return int(row.lastrowid)

    def end_command(self, command_id: int, result: str, text: str) -> None:
        with self._lock:
            self._db.execute("UPDATE commands SET result = ?, text = ? WHERE id = ?", (result, text, command_id))
            self._db.commit()

    def add_checks(self, items: Sequence[Any]) -> None:
        """(table, row) pairs from ``validation.Tracker.drain``. The table names are this module's own."""
        by_table: Dict[str, List[Mapping[str, Any]]] = {}
        for table, row in items:
            if table not in CHECK_TABLES:
                raise ValueError(f"unknown table {table!r}")
            by_table.setdefault(table, []).append(row)
        with self._lock:
            for table, rows in by_table.items():
                cols = list(rows[0])
                self._db.executemany(f"INSERT INTO {table} (run, {', '.join(cols)}) VALUES (?{', ?' * len(cols)})",
                                     [(self.run, *(r[c] for c in cols)) for r in rows])
                self._db.execute(f"DELETE FROM {table} WHERE id <= (SELECT MAX(id) FROM {table}) - ?", (MAX_CHECKS,))
            self._db.commit()

    # ---- reads (this run only)

    def forecast_sums(self) -> List[Dict[str, Any]]:
        """Per value and horizon: count, mean absolute and squared errors and bias (measured minus forecast) of the AI and
        of persistence, and the share inside the AI's interval."""
        return self._rows(
            "SELECT tag, minutes, COUNT(*) AS n, AVG(ABS(truth - ai)) AS ai_mae, AVG((truth - ai) * (truth - ai)) AS ai_mse, AVG(truth - ai) AS ai_bias, "
            "AVG(ABS(truth - persistence)) AS p_mae, AVG((truth - persistence) * (truth - persistence)) AS p_mse, AVG(truth - persistence) AS p_bias, "
            "AVG(CASE WHEN truth BETWEEN ai_low AND ai_high THEN 1.0 ELSE 0.0 END) AS inside FROM forecast_checks WHERE run = ? GROUP BY tag, minutes",
            [self.run])

    def checks(self, table: str) -> List[Dict[str, Any]]:
        if table not in CHECK_TABLES:
            raise ValueError(f"unknown table {table!r}")
        return self._rows(f"SELECT * FROM {table} WHERE run = ? ORDER BY id", [self.run])

    def _rows(self, sql: str, args: Sequence[Any]) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    def events(self, limit: int, kind: Optional[str] = None, until_s: Optional[float] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT id, utc, clock_s, kind, text FROM events WHERE run = ?", [self.run]
        if until_s is not None:
            sql, args = sql + " AND clock_s <= ?", args + [until_s]
        if kind:
            sql, args = sql + " AND kind = ?", args + [kind]
        return self._rows(sql + " ORDER BY id DESC LIMIT ?", args + [limit])

    def commands(self, limit: int) -> List[Dict[str, Any]]:
        rows = self._rows("SELECT id, utc, clock_s, operator, action, args, result, text FROM commands WHERE run = ? ORDER BY id DESC LIMIT ?",
                          [self.run, limit])
        return [{**r, "args": json.loads(r["args"])} for r in rows]

    def series(self, tags: Sequence[str], since_s: float, points: int, until_s: Optional[float] = None) -> List[Dict[str, Any]]:
        """At most ``points`` samples, evenly thinned, newest kept. The caller has checked the tag names."""
        with self._lock:
            end = float("inf") if until_s is None else until_s
            ids = [r[0] for r in self._db.execute(
                "SELECT id FROM samples WHERE run = ? AND clock_s BETWEEN ? AND ? ORDER BY id", (self.run, since_s, end))]
            stride = max(1, -(-len(ids) // points))
            keep = ids[::-1][::stride][::-1]
            if not keep:
                return []
            rows = self._db.execute("SELECT id, clock_s, tags FROM samples WHERE run = ? AND id BETWEEN ? AND ? ORDER BY id", (self.run, keep[0], keep[-1]))
            wanted, out = set(keep), []
            for r in rows:
                if r["id"] in wanted:
                    values = json.loads(r["tags"])
                    out.append({"clock_s": r["clock_s"], **{t: values.get(t) for t in tags}})
            return out
