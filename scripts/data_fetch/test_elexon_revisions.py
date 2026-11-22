"""Tests for the Elexon revision fetch (synthetic TEST FIXTURES, no network, not Elexon data).

    python -m pytest scripts/data_fetch/test_elexon_revisions.py -q
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_fetch import elexon_revisions as er  # noqa: E402

PROTOCOL = er.load_protocol()
BASE = PROTOCOL["source"]["base_path"]


def rec(i, mrid, revision, fuel="Fossil Gas"):
    return {"id": i, "mrid": mrid, "revisionNumber": revision, "fuelType": fuel, "publishTime": f"2025-01-{revision:02d}T00:00:00Z"}


def body(rows):
    return json.dumps({"metadata": {"datasets": ["REMIT"]}, "data": rows}).encode()


class Resp:
    def __init__(self, status, payload):
        self.status, self._payload = status, payload

    def read(self):
        return self._payload


class World:
    """A tiny fake Elexon: two held messages worth following, an earlier window of 2 chunks, histories and details."""

    def __init__(self):
        self.details = {r["id"]: r for r in [rec(20, "M-D", 2), rec(21, "M-E", 1), rec(8, "M-B", 2), rec(5, "M-B", 1), rec(4, "M-D", 1)]}
        self.lists = {"2024-11-11": [{"id": 20, "mrid": "M-D", "revisionNumber": 2}, {"id": 10, "mrid": "M-A", "revisionNumber": 1}],
                      "2024-11-18": [{"id": 21, "mrid": "M-E", "revisionNumber": 1}]}
        self.histories = {"M-B": [{"id": 11, "revisionNumber": 3}, {"id": 8, "revisionNumber": 2}, {"id": 5, "revisionNumber": 1}],
                          "M-D": [{"id": 20, "revisionNumber": 2}, {"id": 4, "revisionNumber": 1}]}
        self.urls, self.script = [], []

    def handle(self, url):
        self.urls.append(url)
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            if step != 200:
                return Resp(step, b"")
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        if parsed.path.endswith("/remit/list/by-event"):
            return Resp(200, body(self.lists[query["from"][0][:10]]))
        if parsed.path.endswith("/remit/revisions"):
            return Resp(200, body(self.histories[query["mrid"][0]]))
        ids = [int(x) for x in query["messageId"]]
        return Resp(200, body([self.details[i] for i in ids if i in self.details]))

    def connect(self):
        world = self

        class Conn:
            def request(self, method, url, headers=None):
                self.url = url

            def getresponse(self):
                return world.handle(self.url)

            def close(self):
                pass

        world.connections = getattr(world, "connections", 0) + 1
        return Conn()


class Clock:
    def __init__(self):
        self.t, self.slept = 0.0, []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds


def client(world, clock=None, **kw):
    clock = clock or Clock()
    return er.Client(PROTOCOL, connect=world.connect, clock=clock.now, sleep=clock.sleep, log=lambda m: None, **kw), clock


def small_protocol():
    p = json.loads(json.dumps({k: v for k, v in PROTOCOL.items()}))
    p["windows"]["earlier"].update({"from": "2024-11-11", "to": "2024-11-20"})
    return p


def register(tmp_path):
    detail = tmp_path / "raw" / "elexon" / "detail"
    detail.mkdir(parents=True)
    (detail / "00000.json").write_text(json.dumps({"metadata": {}, "data": [rec(10, "M-A", 1), rec(11, "M-B", 3), rec(12, "M-C", 2, "Wind")]}), encoding="utf-8")
    return tmp_path


def run(tmp_path, world, **kw):
    state = er.State(register(tmp_path) if not (tmp_path / "raw").exists() else tmp_path, small_protocol())
    c, _ = client(world, **kw)
    try:
        er.run_fetch(state, c, log=lambda m: None)
    finally:
        manifest = er.write_manifest(state)
    return state, c, manifest


def test_protocol_declares_the_limits_the_owner_was_told():
    assert PROTOCOL["_sha256"] == er.sha256_file(er.PROTOCOL_PATH)
    limits = PROTOCOL["limits"]
    assert limits["max_requests_per_second"] <= 5 and set(limits["stop_at_once_on_status"]) == {403, 429}
    assert limits["detail_batch_size"] == 40 and "@" not in limits["user_agent"]
    assert PROTOCOL["source"]["host"] == "data.elexon.co.uk" and PROTOCOL["scope"]["fuelType"] == "Fossil Gas"
    assert PROTOCOL["windows"]["earlier"]["from"] == "2024-11-11" and PROTOCOL["windows"]["earlier"]["to"] == "2025-11-11"


def test_the_earlier_window_is_53_contiguous_weekly_chunks_cut_at_the_end():
    w = PROTOCOL["windows"]["earlier"]
    chunks = er.week_chunks(date.fromisoformat(w["from"]), date.fromisoformat(w["to"]), w["chunk_days"])
    assert len(chunks) == 53 and chunks[0] == (date(2024, 11, 11), date(2024, 11, 18)) and chunks[-1] == (date(2025, 11, 10), date(2025, 11, 11))
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:]))


def test_batches_are_sorted_unique_and_at_most_the_batch_size():
    batches = er.chunk_ids([5, 3, 3, 9, 1, 7, 2], 3)
    assert batches == [[1, 2, 3], [5, 7, 9]] and er.chunk_ids([], 40) == []
    path = er.detail_path([1, 2], PROTOCOL["calls"]["detail"])
    assert path == "/remit?messageId=1&messageId=2&format=json"


def test_universe_is_gas_with_a_highest_revision_above_one():
    latest = [("A", 1, "Fossil Gas"), ("B", 3, "Fossil Gas"), ("C", 2, "Wind"), ("D", 1, "Fossil Gas"), ("D", 2, "Fossil Gas"),
              (None, 5, "Fossil Gas"), ("E", None, "Fossil Gas")]
    assert er.revision_universe(latest, "Fossil Gas") == ["B", "D"]


def test_requests_are_paced_to_the_declared_rate():
    world = World()
    c, clock = client(world)
    for _ in range(6):
        c.get_json("/remit/revisions?mrid=M-B")
    assert clock.t >= 5 * (1 / 5) - 1e-9 and c.requests == 6 and c.retries == 0


@pytest.mark.parametrize("status", [403, 429])
def test_403_and_429_stop_at_once_and_nothing_is_retried(status):
    world = World()
    world.script = [status]
    c, clock = client(world)
    with pytest.raises(er.Blocked) as caught:
        c.get_json("/remit/revisions?mrid=M-B")
    assert caught.value.status == status and len(world.urls) == 1 and c.retries == 0 and clock.slept == []


def test_a_500_is_retried_with_the_declared_backoff_then_succeeds():
    world = World()
    world.script = [500, 502, 200]
    c, clock = client(world)
    _, obj = c.get_json("/remit/revisions?mrid=M-B")
    assert len(obj["data"]) == 3 and c.retries == 2 and [s for s in clock.slept if s in (2.0, 4.0, 8.0)] == [2.0, 4.0]


def test_a_dropped_connection_reconnects_and_the_run_fails_after_three_retries():
    world = World()
    world.script = [OSError("reset")] * 4
    c, _ = client(world)
    with pytest.raises(er.FetchFailed):
        c.get_json("/remit/revisions?mrid=M-B")
    assert len(world.urls) == 4 and c.requests == 4 and world.connections == 4 and c.retries == 3


def test_invalid_json_in_a_200_is_retried():
    world = World()
    handle = world.handle
    calls = []

    def bad_then_good(url):
        calls.append(url)
        return Resp(200, b"{not json") if len(calls) == 1 else handle(url)

    world.handle = bad_then_good
    c, _ = client(world)
    _, obj = c.get_json("/remit/revisions?mrid=M-D")
    assert len(obj["data"]) == 2 and c.retries == 1


def test_the_request_budget_stops_cleanly():
    world = World()
    c, _ = client(world, max_requests=2)
    c.get_json("/remit/revisions?mrid=M-B")
    c.get_json("/remit/revisions?mrid=M-B")
    with pytest.raises(er.BudgetReached):
        c.get_json("/remit/revisions?mrid=M-B")
    assert len(world.urls) == 2


def test_a_line_cut_short_is_dropped_and_the_file_is_trimmed(tmp_path):
    store = er.Jsonl(tmp_path / "x.jsonl")
    store.append({"a": 1})
    store.append({"a": 2})
    with open(store.path, "ab") as handle:
        handle.write(b'{"a": 3, "cut')
    assert store.load() == [{"a": 1}, {"a": 2}]
    assert store.path.read_bytes().endswith(b"\n") and er.Jsonl(store.path).load() == [{"a": 1}, {"a": 2}]


def test_a_full_run_makes_the_expected_requests_and_a_second_run_makes_none(tmp_path):
    world = World()
    state, c, manifest = run(tmp_path, world)
    # 2 lists, 1 detail batch (ids 20 and 21; 10 is held), 2 histories (M-B rev 3, M-D rev 2), 1 batch (ids 8, 5, 4)
    assert c.requests == 6 and manifest["status"] == "complete" and manifest["pending"] == {k: 0 for k in manifest["pending"]}
    assert manifest["counts"]["histories"] == 2 and manifest["counts"]["earlier_records"] == 2 and manifest["counts"]["revision_records"] == 3
    assert manifest["protocol"]["sha256"] == PROTOCOL["_sha256"] and set(manifest["files"]) >= {"revisions.jsonl", "list_earlier/2024-11-11.json"}
    summary = er.verify(er.State(tmp_path, small_protocol()))
    assert summary["problems"] == [] and summary["histories"] == 2 and summary["histories_with_every_revision_1_to_n"] == 2
    again, c2, manifest2 = run(tmp_path, World())
    assert c2.requests == 0 and manifest2["status"] == "complete"


def test_a_run_stopped_part_way_resumes_without_repeating_a_request(tmp_path):
    world = World()
    with pytest.raises(er.BudgetReached):
        state = er.State(register(tmp_path), small_protocol())
        c, _ = client(world, max_requests=4)
        try:
            er.run_fetch(state, c, log=lambda m: None)
        finally:
            partial = er.write_manifest(state)
    assert partial["status"] == "partial" and c.requests == 4
    first_urls = list(world.urls)
    state2, c2, manifest = run(tmp_path, world)
    assert manifest["status"] == "complete" and c2.requests == 2 and not set(first_urls) & set(world.urls[len(first_urls):])


def test_a_403_part_way_leaves_the_files_so_far_and_a_run_record(tmp_path):
    world = World()
    world.script = [200, 200, 200, 403]
    state = er.State(register(tmp_path), small_protocol())
    c, _ = client(world)
    with pytest.raises(er.Blocked):
        er.run_fetch(state, c, log=lambda m: None)
    assert len(list((tmp_path / "raw" / "elexon_revisions" / "list_earlier").glob("*.json"))) == 2
    assert er.Jsonl(tmp_path / "raw" / "elexon_revisions" / "detail_earlier.jsonl").load()[0]["ids"] == [20, 21]


def test_verify_reports_a_changed_file_and_a_missing_history(tmp_path):
    run(tmp_path, World())
    out = tmp_path / "raw" / "elexon_revisions"
    lines = (out / "revisions.jsonl").read_bytes().splitlines(keepends=True)
    (out / "revisions.jsonl").write_bytes(lines[0])
    problems = er.verify(er.State(tmp_path, small_protocol()))["problems"]
    assert any("revisions.jsonl differs from the manifest" in p for p in problems) and any("have no history" in p for p in problems)


def test_a_history_with_a_gap_is_counted_not_hidden(tmp_path):
    world = World()
    world.histories["M-B"] = [{"id": 11, "revisionNumber": 3}, {"id": 5, "revisionNumber": 1}]
    run(tmp_path, world)
    summary = er.verify(er.State(tmp_path, small_protocol()))
    assert summary["histories_with_gaps"] == 1 and summary["histories_with_every_revision_1_to_n"] == 1


def test_the_held_extract_is_only_read(tmp_path):
    register(tmp_path)
    held = tmp_path / "raw" / "elexon" / "detail" / "00000.json"
    before = (held.read_bytes(), held.stat().st_mtime_ns)
    run(tmp_path, World())
    assert (held.read_bytes(), held.stat().st_mtime_ns) == before
    assert sorted(p.name for p in (tmp_path / "raw").iterdir()) == ["elexon", "elexon_revisions"]
