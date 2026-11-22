"""Fetch Elexon REMIT revision histories and an earlier 12-month window.

    python -X utf8 -m scripts.data_fetch.elexon_revisions fetch  --register-dir DIR [--max-requests N]
    python -X utf8 -m scripts.data_fetch.elexon_revisions verify --register-dir DIR

Every setting comes from ``config/elexon_revisions_protocol.json``, written before the fetch, and its SHA-256
goes into the manifest. Files are written to ``DIR/raw/elexon_revisions`` (outside every repository);
``DIR/raw/elexon`` is only read. A run can be stopped and restarted: each stage skips what is already on disk.
A 403 or 429 stops the run at once; nothing is retried or tried around. This is the only module in the
repository that talks to the network, and it talks to the one host named in the protocol.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import ssl
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import quote

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = PROJECT_ROOT / "config" / "elexon_revisions_protocol.json"
OUT_NAME = Path("raw") / "elexon_revisions"
HELD_DETAIL = Path("raw") / "elexon" / "detail"
PROGRESS_EVERY = 250


class Blocked(RuntimeError):
    """HTTP 403 or 429: stop at once, do not retry."""

    def __init__(self, status: int, path: str):
        super().__init__(f"HTTP {status} for {path}")
        self.status = status


class FetchFailed(RuntimeError):
    """A request failed after every retry."""


class BudgetReached(RuntimeError):
    """The --max-requests budget is used up (a clean stop for a trial run)."""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    path = Path(path)
    protocol = json.loads(path.read_text(encoding="utf-8"))
    for key in ("declared_utc", "source", "windows", "scope", "calls", "limits", "outputs"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    protocol["_sha256"] = sha256_file(path)
    return protocol


# ---------------------------------------------------------------------------------------------- requests


class Client:
    """One persistent HTTPS connection, paced, with the retry and stop rules of the protocol."""

    def __init__(self, protocol: dict, *, connect: Optional[Callable] = None, clock=time.monotonic, sleep=time.sleep,
                 max_requests: Optional[int] = None, log: Callable[[str], None] = print):
        limits = protocol["limits"]
        self.host = protocol["source"]["host"]
        self.base = protocol["source"]["base_path"]
        self.interval = 1.0 / float(limits["max_requests_per_second"])
        self.retries_allowed = int(limits["retries_for_network_errors_and_5xx"])
        self.backoff = [float(x) for x in limits["backoff_seconds"]]
        self.stop_statuses = set(limits["stop_at_once_on_status"])
        self.user_agent = limits["user_agent"]
        self._connect = connect or (lambda: http.client.HTTPSConnection(self.host, timeout=40, context=ssl.create_default_context()))
        self._clock, self._sleep, self._log = clock, sleep, log
        self.max_requests, self.requests, self.retries = max_requests, 0, 0
        self._conn = None
        self._last = float("-inf")
        self._started = clock()

    def _pace(self) -> None:
        wait = self._last + self.interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last = self._clock()

    def _drop(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        self._conn = None

    def get_json(self, path: str) -> Tuple[bytes, dict]:
        """GET base+path; returns the body and its parsed JSON. Raises Blocked, FetchFailed or BudgetReached."""
        attempt = 0
        while True:
            if self.max_requests is not None and self.requests >= self.max_requests:
                raise BudgetReached(f"{self.requests} requests used")
            self._pace()
            self.requests += 1
            if self.requests % PROGRESS_EVERY == 0:
                self._log(f"  {self.requests} requests, {self.retries} retries, {self._clock() - self._started:.0f} s")
            status, body, error = None, b"", None
            try:
                if self._conn is None:
                    self._conn = self._connect()
                self._conn.request("GET", self.base + path, headers={"User-Agent": self.user_agent, "Accept": "application/json"})
                response = self._conn.getresponse()
                status, body = response.status, response.read()
            except (OSError, http.client.HTTPException) as exc:
                self._drop()
                error = repr(exc)
            if status == 200:
                try:
                    return body, json.loads(body)
                except ValueError:
                    error = "invalid JSON in a 200 response"
            elif status in self.stop_statuses:
                raise Blocked(status, path)
            elif error is None:
                error = f"HTTP {status}"
            attempt += 1
            if attempt > self.retries_allowed:
                raise FetchFailed(f"{error} for {path} after {self.retries_allowed} retries")
            self.retries += 1
            self._sleep(self.backoff[min(attempt, len(self.backoff)) - 1])


# ---------------------------------------------------------------------------------------------- files


class Jsonl:
    """Append-only JSON lines. A trailing line without its newline (a write cut short) is dropped on load."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> List[dict]:
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        end = data.rfind(b"\n") + 1
        if end != len(data):
            with open(self.path, "r+b") as handle:
                handle.truncate(end)
        return [json.loads(line) for line in data[:end].splitlines() if line.strip()]

    def append(self, obj: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "ab") as handle:
            handle.write(json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\n")
            handle.flush()
            os.fsync(handle.fileno())


def write_atomic(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(body)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------------------------- planning


def week_chunks(start: date, end: date, days: int = 7) -> List[Tuple[date, date]]:
    """Chunks [start, start+days) ... with the last one cut at ``end`` (exclusive)."""
    chunks, day = [], start
    while day < end:
        stop = min(day + timedelta(days=days), end)
        chunks.append((day, stop))
        day = stop
    return chunks


def chunk_ids(ids: Iterable[int], size: int) -> List[List[int]]:
    ordered = sorted(set(ids))
    return [ordered[i:i + size] for i in range(0, len(ordered), size)]


def revision_universe(latest: Iterable[Tuple[Optional[str], Optional[int], Optional[str]]], fuel: str) -> List[str]:
    """Sorted mrids of messages of this fuel whose highest known revision number is above 1."""
    best: Dict[str, Tuple[int, Optional[str]]] = {}
    for mrid, revision, fuel_type in latest:
        if mrid is None or revision is None:
            continue
        if mrid not in best or revision > best[mrid][0]:
            best[mrid] = (revision, fuel_type)
    return sorted(m for m, (revision, fuel_type) in best.items() if fuel_type == fuel and revision > 1)


def _stamp(day: date) -> str:
    return f"{day:%Y-%m-%d}T00:00:00Z"


class State:
    """What is on disk: the held extract, the earlier-window lists and details, the histories."""

    def __init__(self, register_dir: Path, protocol: dict):
        self.register_dir = Path(register_dir)
        self.protocol = protocol
        self.out = self.register_dir / OUT_NAME
        self.fuel = protocol["scope"]["fuelType"]
        window = protocol["windows"]["earlier"]
        self.chunks = week_chunks(date.fromisoformat(window["from"]), date.fromisoformat(window["to"]), int(window["chunk_days"]))
        self.details = Jsonl(self.out / "detail_earlier.jsonl")
        self.histories = Jsonl(self.out / "revisions.jsonl")
        self.rev_details = Jsonl(self.out / "detail_revisions.jsonl")
        self.runs = Jsonl(self.out / "runs.jsonl")
        self.held: Dict[int, tuple] = {}
        for path in sorted((self.register_dir / HELD_DETAIL).glob("*.json")):
            for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
                self.held[r["id"]] = (r.get("mrid"), r.get("revisionNumber"), r.get("fuelType"))
        self.earlier: Dict[int, tuple] = {}
        self.earlier_missing: Set[int] = set()
        self.revd: Dict[int, tuple] = {}
        self.revd_missing: Set[int] = set()
        self.rev_done: Set[str] = set()
        self.rev_ids: Set[int] = set()
        for line in self.details.load():
            self._take(line, self.earlier, self.earlier_missing)
        for line in self.rev_details.load():
            self._take(line, self.revd, self.revd_missing)
        for line in self.histories.load():
            self.rev_done.add(line["mrid"])
            self.rev_ids.update(r["id"] for r in line["response"].get("data", []))

    @staticmethod
    def _take(line: dict, records: Dict[int, tuple], missing: Set[int]) -> None:
        for r in line["response"].get("data", []):
            records[r["id"]] = (r.get("mrid"), r.get("revisionNumber"), r.get("fuelType"))
        missing.update(line.get("missing", []))

    def list_path(self, start: date) -> Path:
        return self.out / "list_earlier" / f"{start:%Y-%m-%d}.json"

    def list_ids(self) -> Set[int]:
        ids: Set[int] = set()
        for start, _ in self.chunks:
            path = self.list_path(start)
            if path.exists():
                ids.update(r["id"] for r in json.loads(path.read_text(encoding="utf-8"))["data"])
        return ids

    def have_detail(self) -> Set[int]:
        return set(self.held) | set(self.earlier) | self.earlier_missing | set(self.revd) | self.revd_missing

    def universe(self) -> List[str]:
        return revision_universe(list(self.held.values()) + list(self.earlier.values()), self.fuel)

    def pending(self) -> dict:
        have = self.have_detail()
        batch = int(self.protocol["limits"]["detail_batch_size"])
        lists = [c for c in self.chunks if not self.list_path(c[0]).exists()]
        detail_ids = self.list_ids() - have
        revisions = [m for m in self.universe() if m not in self.rev_done]
        revd_ids = self.rev_ids - have
        return {"lists": len(lists), "detail_ids": len(detail_ids), "detail_batches": len(chunk_ids(detail_ids, batch)),
                "revisions": len(revisions), "revision_detail_ids": len(revd_ids),
                "revision_detail_batches": len(chunk_ids(revd_ids, batch))}


# ---------------------------------------------------------------------------------------------- stages


def detail_path(ids: List[int], template: str) -> str:
    return template.split("?")[0] + "?" + "&".join(f"messageId={i}" for i in ids) + "&format=json"


def fetch_batches(client: Client, store: Jsonl, ids: Iterable[int], template: str, size: int, on_line: Callable[[dict], None]) -> int:
    """One request per batch of ``size`` ids; a line per batch records the ids the response did not return."""
    done = 0
    for batch in chunk_ids(ids, size):
        _, obj = client.get_json(detail_path(batch, template))
        got = {r["id"] for r in obj.get("data", [])}
        line = {"ids": batch, "fetched_utc": utcnow(), "response": obj, "missing": sorted(set(batch) - got)}
        store.append(line)
        on_line(line)
        done += 1
    return done


def run_fetch(state: State, client: Client, log: Callable[[str], None] = print) -> None:
    protocol, calls = state.protocol, state.protocol["calls"]
    size = int(protocol["limits"]["detail_batch_size"])
    log(f"pending at start: {state.pending()}")
    # 1 lists
    for start, end in state.chunks:
        path = state.list_path(start)
        if not path.exists():
            body, _ = client.get_json(calls["list"].format(**{"from": _stamp(start), "to": _stamp(end)}))
            write_atomic(path, body)
    log(f"stage 1 done: {len(state.chunks)} lists")
    # 2 details of new ids
    fetch_batches(client, state.details, state.list_ids() - state.have_detail(), calls["detail"], size,
                  lambda line: State._take(line, state.earlier, state.earlier_missing))
    log(f"stage 2 done: {len(state.earlier)} new records, {len(state.earlier_missing)} missing")
    # 3 histories
    todo = [m for m in state.universe() if m not in state.rev_done]
    log(f"stage 3: {len(todo)} histories to fetch of {len(state.universe())}")
    for mrid in todo:
        _, obj = client.get_json(calls["revisions"].format(mrid=quote(mrid, safe="")))
        state.histories.append({"mrid": mrid, "fetched_utc": utcnow(), "response": obj})
        state.rev_done.add(mrid)
        state.rev_ids.update(r["id"] for r in obj.get("data", []))
    log(f"stage 3 done: {len(state.rev_done)} histories")
    # 4 details of the revisions
    fetch_batches(client, state.rev_details, state.rev_ids - state.have_detail(), calls["detail"], size,
                  lambda line: State._take(line, state.revd, state.revd_missing))
    log(f"stage 4 done: {len(state.revd)} revision records, {len(state.revd_missing)} missing")


# ---------------------------------------------------------------------------------------------- manifest and checks


def _files(out: Path) -> List[Path]:
    files = sorted((out / "list_earlier").glob("*.json"))
    files += [out / n for n in ("detail_earlier.jsonl", "revisions.jsonl", "detail_revisions.jsonl", "runs.jsonl") if (out / n).exists()]
    return files


def write_manifest(state: State) -> dict:
    out = state.out
    pending = state.pending()
    manifest = {
        "protocol": {"file": "config/elexon_revisions_protocol.json", "sha256": state.protocol["_sha256"]},
        "source": f"https://{state.protocol['source']['host']}{state.protocol['source']['base_path']}",
        "generated_utc": utcnow(),
        "status": "complete" if not any(pending.values()) else "partial",
        "pending": pending,
        "counts": {"list_files": len(list((out / "list_earlier").glob("*.json"))), "list_ids": len(state.list_ids()),
                   "held_ids": len(state.held), "earlier_records": len(state.earlier), "earlier_missing": len(state.earlier_missing),
                   "histories": len(state.rev_done), "revision_records": len(state.revd), "revision_missing": len(state.revd_missing)},
        "files": {str(p.relative_to(out)).replace("\\", "/"): {"size_bytes": p.stat().st_size, "sha256": sha256_file(p)} for p in _files(out)},
    }
    write_atomic(out / "manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
    return manifest


def verify(state: State) -> dict:
    """Checks that do not need the analysis: hashes, every id accounted for, every history present and shaped."""
    problems: List[str] = []
    manifest_path = state.out / "manifest.json"
    if manifest_path.exists():
        for name, spec in json.loads(manifest_path.read_text(encoding="utf-8"))["files"].items():
            path = state.out / name
            if not path.exists() or path.stat().st_size != spec["size_bytes"] or sha256_file(path) != spec["sha256"]:
                problems.append(f"{name} differs from the manifest")
    else:
        problems.append("no manifest.json")
    have = state.have_detail()
    no_detail = state.list_ids() - have
    if no_detail:
        problems.append(f"{len(no_detail)} list ids have no detail record")
    histories = {line["mrid"]: line["response"].get("data", []) for line in state.histories.load()}
    absent = [m for m in state.universe() if m not in histories]
    if absent:
        problems.append(f"{len(absent)} messages have no history")
    no_rev_detail = state.rev_ids - have
    if no_rev_detail:
        problems.append(f"{len(no_rev_detail)} revision ids have no detail record")
    latest = {}
    for mrid, revision, _ in list(state.held.values()) + list(state.earlier.values()):
        latest[mrid] = max(revision or 0, latest.get(mrid, 0))
    complete = gaps = short = 0
    for mrid, rows in histories.items():
        numbers = sorted(r["revisionNumber"] for r in rows)
        top = max(numbers) if numbers else 0
        if numbers == list(range(1, top + 1)):
            complete += 1
        else:
            gaps += 1
        if top < latest.get(mrid, 0):
            short += 1
    summary = {"problems": problems, "histories": len(histories), "histories_with_every_revision_1_to_n": complete,
               "histories_with_gaps": gaps, "histories_below_the_held_latest_revision": short,
               "missing_detail_ids": len(state.earlier_missing) + len(state.revd_missing)}
    write_atomic(state.out / "fetch_summary.json", json.dumps(summary, indent=2).encode("utf-8"))
    return summary


# ---------------------------------------------------------------------------------------------- command line


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("fetch", "verify"))
    parser.add_argument("--register-dir", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--max-requests", type=int, default=None, help="stop cleanly after this many requests (trial run)")
    args = parser.parse_args(argv)
    protocol = load_protocol(args.protocol)
    state = State(args.register_dir, protocol)
    if args.command == "verify":
        summary = verify(state)
        print(json.dumps(summary, indent=2))
        return 1 if summary["problems"] else 0
    client = Client(protocol, max_requests=args.max_requests, log=lambda m: print(m, flush=True))
    started, reason, code = utcnow(), None, 0
    try:
        run_fetch(state, client, log=lambda m: print(m, flush=True))
    except BudgetReached as exc:
        reason, code = f"budget: {exc}", 2
    except Blocked as exc:
        reason, code = f"blocked: {exc}", 3
    except FetchFailed as exc:
        reason, code = f"failed: {exc}", 4
    except KeyboardInterrupt:
        reason, code = "interrupted", 5
    finally:
        state.runs.append({"started_utc": started, "ended_utc": utcnow(), "requests": client.requests, "retries": client.retries,
                           "stopped": reason, "protocol_sha256": protocol["_sha256"]})
        manifest = write_manifest(state)
    print(f"run over: {reason or 'complete'}; {client.requests} requests, {client.retries} retries; manifest status {manifest['status']}, "
          f"pending {manifest['pending']}", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
