"""Tests for ``GET /runtime/series`` (``scripts/api/series.py``, the two storage reads and the route in ``main.py``).

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

No database, model or server is used: the storage object is a fake that follows the real queries (newest rows first,
then oldest first), the route is cut out of ``main.py`` and run against it, and the evaluation report behind the
contract block is a hand-built TEST FIXTURE (``world``), not a real result.
"""

from __future__ import annotations

import ast
import inspect
import json
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import lane_keys, series  # noqa: E402
from scripts.api import plant_contract as P  # noqa: E402
from scripts.api.test_plant_contract import RUN, _from_main, _write, world  # noqa: E402,F401
from scripts.database.postgres_storage import PostgreSQLStorage  # noqa: E402

T0 = datetime(2026, 11, 24, 9, 0, 0, 123456)
HORIZONS = series.HORIZONS_MINUTES


def run_rows(start, n, first_mid, first_pid, value=lambda i: 400.0 + i):
    """What one replay stores: per step a measurement, and three forecasts of the value ``h/2`` steps ahead (plus h/100)."""
    measurements, predictions = [], []
    mid, pid = first_mid, first_pid
    for i in range(n):
        ts = start + timedelta(minutes=2 * i)
        measurements.append({"measurement_id": mid, "timestamp": ts, "value": value(i), "quality_status": "GOOD"})
        mid += 1
        for h in HORIZONS:
            predictions.append({"prediction_id": pid, "timestamp": ts, "prediction_horizon_minutes": h,
                                "predicted_value": value(i + h // 2) + h / 100})
            pid += 1
    return measurements, predictions


class FakeStorage:
    """The two read methods of PostgreSQLStorage, with the same ordering and limits."""

    def __init__(self, measurements=(), predictions=()):
        self.measurements, self.predictions, self.calls = list(measurements), list(predictions), []

    def get_measurement_series(self, source_id, equipment_id, parameter_id, limit):
        self.calls.append(("measurements", {"source_id": source_id, "equipment_id": equipment_id,
                                            "parameter_id": parameter_id, "limit": limit}))
        return [dict(r) for r in sorted(self.measurements, key=lambda r: r["measurement_id"])[-limit:]]

    def get_prediction_series(self, source_id, equipment_id, prediction_type, since, until, limit):
        self.calls.append(("predictions", {"source_id": source_id, "equipment_id": equipment_id,
                                           "prediction_type": prediction_type, "since": since, "until": until, "limit": limit}))
        inside = [r for r in self.predictions if since <= r["timestamp"] <= until]
        return [dict(r) for r in sorted(inside, key=lambda r: r["prediction_id"])[-limit:]]


def forecasts(point):
    return [point[series.column("forecast", h)] for h in HORIZONS]


# --------------------------------------------------------------------------
# pairing
# --------------------------------------------------------------------------

def test_each_point_holds_the_forecast_issued_one_horizon_earlier_and_the_signed_residual():
    storage = FakeStorage(*run_rows(T0, 40, 100, 1000))
    result = series.read(storage, "power", 20)
    assert [p["measurement_id"] for p in result.points] == list(range(120, 140))
    for p in result.points:
        step = p["measurement_id"] - 100
        assert p["measured"] == 400.0 + step and p["quality_status"] == "GOOD"
        assert p["timestamp"] == T0 + timedelta(minutes=2 * step)
        for h in HORIZONS:
            # issued h/2 steps earlier for this very step: its value plus h/100
            assert p[f"forecast_{h}min"] == 400.0 + step + h / 100
            assert p[f"residual_{h}min"] == pytest.approx(-h / 100)  # measured minus forecast
    assert result.has_forecasts and result.flags == [] and result.unit == "MW" and result.tag == "power"


def test_forecasts_issued_before_the_window_are_found_and_the_start_of_the_replay_has_none():
    storage = FakeStorage(*run_rows(T0, 40, 100, 1000))
    inside = series.read(storage, "power", 20)
    assert all(None not in forecasts(p) for p in inside.points)
    assert "FORECAST_UNPAIRED_FOR_SOME_POINTS" not in inside.flags

    whole = series.read(storage, "power", 40)
    assert forecasts(whole.points[0]) == [None] * 3 and whole.points[0]["residual_2min"] is None
    # a forecast for step j was issued at step j - h/2, which exists from j = 1, 5 and 15
    assert [p["forecast_2min"] is None for p in whole.points[:3]] == [True, False, False]
    assert [p["forecast_10min"] is None for p in whole.points[4:6]] == [True, False]
    assert [p["forecast_30min"] is None for p in whole.points[14:16]] == [True, False]
    assert "FORECAST_UNPAIRED_FOR_SOME_POINTS" in whole.flags and whole.has_forecasts


def test_a_later_stored_forecast_wins_for_the_same_time_and_horizon():
    ms, ps = run_rows(T0, 10, 1, 1)
    target = next(p for p in ps if p["timestamp"] == T0 + timedelta(minutes=8) and p["prediction_horizon_minutes"] == 2)
    ps.append({**target, "prediction_id": 5000, "predicted_value": 999.0})  # stored again, e.g. after a retry
    result = series.read(FakeStorage(ms, ps), "power", 10)
    assert result.points[5]["forecast_2min"] == 999.0 and result.points[4]["forecast_2min"] == 400.0 + 4 + 0.02


def test_each_table_is_read_once_under_the_lane_key_and_the_forecast_window_reaches_one_horizon_back():
    storage = FakeStorage(*run_rows(T0, 40, 100, 1000))
    result = series.read(storage, "power", 20)
    assert [name for name, _ in storage.calls] == ["measurements", "predictions"]
    measurement_call, prediction_call = (kwargs for _, kwargs in storage.calls)
    assert measurement_call == {"source_id": 1, "equipment_id": 3, "parameter_id": 1, "limit": 20}
    first, last = result.points[0]["timestamp"], result.points[-1]["timestamp"]
    assert prediction_call == {"source_id": 1, "equipment_id": 3, "prediction_type": "power_forecast",
                               "since": first - timedelta(minutes=30), "until": last, "limit": 3 * (20 + 15)}
    assert result.window == {"requested_last": 20, "n_points": 20, "first_timestamp": first, "last_timestamp": last,
                             "earlier_rows_left_out": 0}


def test_the_number_of_queries_does_not_grow_with_the_window():
    storage = FakeStorage(*run_rows(T0, 800, 1, 1))
    assert len(series.read(storage, "power", series.MAX_LAST).points) == series.MAX_LAST
    assert len(storage.calls) == 2


# --------------------------------------------------------------------------
# replays: only the newest one
# --------------------------------------------------------------------------

def _two_replays(second_start, second_n=10):
    first_ms, first_ps = run_rows(T0, 30, 1, 1)
    second_ms, second_ps = run_rows(second_start, second_n, 31, 91, value=lambda i: 700.0 + i)
    return FakeStorage(first_ms + second_ms, first_ps + second_ps)


@pytest.mark.parametrize("second_start, case", [
    (T0 + timedelta(minutes=10, microseconds=7), "starts inside the first replay's span on the clock: a step back"),
    (T0 + timedelta(minutes=58), "starts at the first replay's last time: a repeat"),
    (T0 + timedelta(days=10), "starts days later: a jump"),
])
def test_the_series_stops_at_the_last_replay_restart(second_start, case):
    storage = _two_replays(second_start)
    result = series.read(storage, "power", 100)
    assert [p["measurement_id"] for p in result.points] == list(range(31, 41)), case
    assert all(p["measured"] >= 700.0 for p in result.points)
    assert result.window["earlier_rows_left_out"] == 30 and result.window["n_points"] == 10
    assert "WINDOW_CUT_AT_REPLAY_RESTART" in result.flags


def test_forecasts_of_the_older_replay_on_an_overlapping_clock_are_never_paired():
    storage = _two_replays(T0 + timedelta(minutes=10, microseconds=7))
    result = series.read(storage, "power", 100)
    assert forecasts(result.points[0]) == [None] * 3
    # the second replay's own forecast pairs; the first replay's (value 400+) never appears
    assert result.points[1]["forecast_2min"] == 700.0 + 1 + 0.02
    assert all(v is None or v >= 700.0 for p in result.points for v in forecasts(p))


def test_a_gap_inside_one_replay_is_not_a_restart_and_its_forecast_stays_empty():
    ms, ps = run_rows(T0, 30, 1, 1)
    gone = T0 + timedelta(minutes=20)  # step 10: one message lost, a four-minute step in the series
    ms = [r for r in ms if r["timestamp"] != gone]
    ps = [r for r in ps if r["timestamp"] != gone]
    result = series.read(FakeStorage(ms, ps), "power", 100)
    assert len(result.points) == 29 and "WINDOW_CUT_AT_REPLAY_RESTART" not in result.flags
    after = next(p for p in result.points if p["timestamp"] == T0 + timedelta(minutes=22))
    assert after["forecast_2min"] is None and after["forecast_10min"] is not None  # the 2-minute one was issued at the lost step


def test_latest_run_on_the_edge_cases():
    def rows(*minutes):
        return [{"timestamp": T0 + timedelta(minutes=m)} for m in minutes]
    assert series.latest_run([]) == ([], 0)
    assert series.latest_run(rows(0)) == (rows(0), 0)
    assert series.latest_run(rows(0, 2, 4)) == (rows(0, 2, 4), 0)
    assert series.latest_run(rows(0, 2, 62)) == (rows(0, 2, 62), 0)  # exactly an hour is still one run
    assert series.latest_run(rows(0, 2, 63))[1] == 2
    assert series.latest_run(rows(0, 2, 1, 3))[1] == 2
    assert series.latest_run(rows(0, 2, 2, 4))[1] == 2
    assert series.latest_run(rows(0, 2, 1, 3, 0, 2))[1] == 4  # the newest restart wins


# --------------------------------------------------------------------------
# inputs, empty data, quality, lane key
# --------------------------------------------------------------------------

@pytest.mark.parametrize("tag, last", [("nope", 10), (None, 10), (5, 10), ("", 10), ("power", 0), ("power", -1),
                                       ("power", series.MAX_LAST + 1), ("power", True), ("power", "5"), ("power", None),
                                       ("power", 1.5)])
def test_bad_inputs_are_refused_before_any_query(tag, last):
    storage = FakeStorage(*run_rows(T0, 5, 1, 1))
    with pytest.raises(ValueError):
        series.read(storage, tag, last)
    assert storage.calls == []


def test_the_limits_themselves_are_accepted_and_the_unknown_tag_message_lists_the_known_ones():
    assert series.read(FakeStorage(), "power", 1).points == []
    assert series.read(FakeStorage(), "power", series.MAX_LAST).points == []
    with pytest.raises(ValueError, match="Available: power"):
        series.read(FakeStorage(), "o2_a", 10)


def test_no_stored_rows_gives_an_empty_series_and_no_forecast_query():
    storage = FakeStorage()
    result = series.read(storage, "power", 10)
    assert result.points == [] and not result.has_forecasts and result.source_quality is None
    assert result.window["first_timestamp"] is None and result.window["last_timestamp"] is None
    assert [name for name, _ in storage.calls] == ["measurements"]


def test_a_stored_quality_flag_other_than_good_is_reported_once():
    ms, ps = run_rows(T0, 6, 1, 1)
    ms[2]["quality_status"], ms[4]["quality_status"] = "BAD", "STALE"
    assert series.read(FakeStorage(ms, ps), "power", 10).source_quality == "BAD"
    ms[2]["quality_status"], ms[4]["quality_status"] = "good", "GOOD"
    assert series.read(FakeStorage(ms, ps), "power", 10).source_quality == "GOOD"


def _lane_config(tmp_path, monkeypatch, doc):
    path = tmp_path / "lane_keys.json"
    _write(path, json.dumps(doc).encode())
    monkeypatch.setenv(lane_keys.CONFIG_ENV, str(path))


def test_the_series_is_read_under_whatever_key_the_600mw_domain_has(tmp_path, monkeypatch):
    _lane_config(tmp_path, monkeypatch, {"version": 1, "model_domains": {"600MW": {"lane": "plant_signals", "source_id": 7, "equipment_id": 9}}})
    storage = FakeStorage(*run_rows(T0, 5, 1, 1))
    series.read(storage, "power", 5)
    assert all(kwargs["source_id"] == 7 and kwargs["equipment_id"] == 9 for _, kwargs in storage.calls)


def test_a_domain_in_another_lane_or_without_an_equipment_id_is_never_read(tmp_path, monkeypatch):
    storage = FakeStorage(*run_rows(T0, 5, 1, 1))
    _lane_config(tmp_path, monkeypatch, {"version": 1, "model_domains": {"600MW": {"lane": "security", "source_id": 7, "equipment_id": 9}}})
    with pytest.raises(RuntimeError, match="not plant_signals"):
        series.read(storage, "power", 5)
    _lane_config(tmp_path, monkeypatch, {"version": 1, "model_domains": {"600MW": {"lane": "plant_signals", "source_id": 7, "equipment_id": None}}})
    with pytest.raises(lane_keys.LaneKeyNotConfigured):
        series.read(storage, "power", 5)
    assert storage.calls == []


# --------------------------------------------------------------------------
# agreement with what the replay writes
# --------------------------------------------------------------------------

def _constants(path: Path) -> dict:
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return found


def test_the_series_reads_what_the_replay_subscribers_write():
    key = lane_keys.key_for(series.DOMAIN)
    for name in ("scada_ai_subscriber.py", "scada_postgres_subscriber.py"):
        written = _constants(PROJECT_ROOT / "scripts" / "mqtt" / name)
        assert (written["SOURCE_ID"], written["EQUIPMENT_ID"]) == (key.source_id, key.equipment_id), name
        assert written["POWER_PARAMETER_ID"] == series.TAGS["power"].parameter_id, name
    written = _constants(PROJECT_ROOT / "scripts" / "mqtt" / "scada_ai_subscriber.py")
    assert written["PREDICTION_TYPE"] == series.PREDICTION_TYPE
    assert tuple(sorted(written["FORECAST_HORIZONS"].values())) == HORIZONS
    assert tuple(f"{h}min" for h in HORIZONS) == P.HORIZONS
    assert set(written["FORECAST_HORIZONS"]) == {f"power_{h}min" for h in HORIZONS}


# --------------------------------------------------------------------------
# the two storage reads, against a fake connection
# --------------------------------------------------------------------------

class FakeCursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        if self.connection.fail:
            raise RuntimeError("database down")
        self.connection.executed.append((sql, params))

    def fetchall(self):
        return self.connection.rows


class FakeConnection:
    def __init__(self, rows=(), fail=False):
        self.rows, self.fail, self.executed, self.closed = list(rows), fail, [], False

    def cursor(self):
        return FakeCursor(self)

    def close(self):
        self.closed = True


def _storage(connection):
    storage = PostgreSQLStorage(db_config={})
    storage._connect = lambda: connection
    return storage


def test_measurement_series_asks_for_the_newest_rows_of_one_key_and_returns_them_oldest_first():
    connection = FakeConnection([(9, T0 + timedelta(minutes=4), Decimal("501.5"), "GOOD"), (8, T0, Decimal("500"), "GOOD")])
    rows = _storage(connection).get_measurement_series(source_id=1, equipment_id=3, parameter_id=1, limit=20)
    assert rows == [{"measurement_id": 8, "timestamp": T0, "value": 500.0, "quality_status": "GOOD"},
                    {"measurement_id": 9, "timestamp": T0 + timedelta(minutes=4), "value": 501.5, "quality_status": "GOOD"}]
    assert all(type(r["value"]) is float for r in rows) and connection.closed
    (sql, params), = connection.executed
    flat = " ".join(sql.lower().split())
    assert "from measurements" in flat and "order by measurement_id desc limit %s" in flat
    assert "join" not in flat and "union" not in flat and "ai_predictions" not in flat and "alarms_events" not in flat
    assert params == (1, 3, 1, 20)


def test_prediction_series_asks_for_one_key_one_type_and_a_time_window_and_returns_oldest_first():
    since, until = T0, T0 + timedelta(hours=1)
    connection = FakeConnection([(12, T0 + timedelta(minutes=2), 10, Decimal("1.25")), (11, T0, 2, Decimal("2"))])
    rows = _storage(connection).get_prediction_series(source_id=1, equipment_id=3, prediction_type="power_forecast",
                                                      since=since, until=until, limit=105)
    assert [r["prediction_id"] for r in rows] == [11, 12] and rows[1]["predicted_value"] == 1.25
    assert set(rows[0]) == {"prediction_id", "timestamp", "prediction_horizon_minutes", "predicted_value"} and connection.closed
    (sql, params), = connection.executed
    flat = " ".join(sql.lower().split())
    assert "from ai_predictions" in flat and "order by prediction_id desc limit %s" in flat
    assert "join" not in flat and "union" not in flat and "from measurements" not in flat
    assert params == ("power_forecast", 1, 3, since, until, 105)


@pytest.mark.parametrize("call", [
    lambda s: s.get_measurement_series(source_id=1, equipment_id=3, parameter_id=1, limit=5),
    lambda s: s.get_prediction_series(source_id=1, equipment_id=3, prediction_type="p", since=T0, until=T0, limit=5),
])
def test_the_connection_is_closed_when_the_query_fails(call):
    connection = FakeConnection(fail=True)
    with pytest.raises(RuntimeError, match="database down"):
        call(_storage(connection))
    assert connection.closed


# --------------------------------------------------------------------------
# the route of main.py, cut out and run against the fake
# --------------------------------------------------------------------------

def _route(storage):
    return _from_main("runtime_series", {"series_view": series, "postgres_storage": storage, "plant_contract": P,
                                         "HTTPException": HTTPException})


def test_the_route_has_the_documented_parameters_and_keys_and_a_derived_block_with_a_measured_block_inside(world):
    fn = _route(FakeStorage(*run_rows(T0, 40, 100, 1000)))
    params = inspect.signature(fn).parameters
    assert params["tag"].default == "power" and params["last"].default == series.DEFAULT_LAST
    body = fn(tag="power", last=20)
    assert set(body) == {"status", "tag", "unit", "horizons_minutes", "points", "window", "contract"}
    assert body["horizons_minutes"] == [2, 10, 30] and len(body["points"]) == 20 and body["unit"] == "MW"
    json.dumps(jsonable_encoder(body), allow_nan=False)  # serialises with no NaN and no stray types

    block = body["contract"]
    assert C.validate_stamp(block) == [] and block["value_origin"] == "DERIVED" and block["run_id"] == RUN
    measured = block["lineage"]["measured_values"]
    assert C.validate_stamp(measured) == [] and measured["value_origin"] == "MEASURED"
    assert "REPLAY_CLOCK_NOT_PLANT_CLOCK" in measured["quality"] and "NO_DATA" not in measured["quality"]
    assert "residual is measured minus forecast" in block["lineage"]["pairing"]
    assert "SKILL_VS_PERSISTENCE_NOT_POSITIVE_30MIN" in block["quality"]  # the skill flags of the forecasts come along
    assert not {"NO_DATA", "NO_STORED_PREDICTIONS", "WINDOW_CUT_AT_REPLAY_RESTART"} & set(block["quality"])


def test_the_default_window_is_used_when_last_is_left_out(world):
    body = _route(FakeStorage(*run_rows(T0, 200, 1, 1)))()
    assert len(body["points"]) == series.DEFAULT_LAST == body["window"]["requested_last"]


def test_the_block_carries_the_flags_of_the_series(world):
    restart = _route(_two_replays(T0 + timedelta(minutes=10, microseconds=7)))(last=100)["contract"]["quality"]
    assert "WINDOW_CUT_AT_REPLAY_RESTART" in restart and "FORECAST_UNPAIRED_FOR_SOME_POINTS" in restart
    ms, ps = run_rows(T0, 6, 1, 1)
    ms[1]["quality_status"] = "BAD"
    bad = _route(FakeStorage(ms, ps))(last=6)["contract"]["lineage"]["measured_values"]["quality"]
    assert "SOURCE_QUALITY_BAD" in bad


def test_an_empty_database_gives_an_empty_series_that_says_so(world):
    body = _route(FakeStorage())(last=10)
    assert body["points"] == [] and body["window"]["n_points"] == 0
    quality = body["contract"]["quality"]
    assert "NO_DATA" in quality and "NO_STORED_PREDICTIONS" in quality
    assert "NO_DATA" in body["contract"]["lineage"]["measured_values"]["quality"]


def test_series_without_forecasts_is_flagged(world):
    ms, _ = run_rows(T0, 6, 1, 1)
    quality = _route(FakeStorage(ms, []))(last=6)["contract"]["quality"]
    assert "NO_STORED_PREDICTIONS" in quality and "NO_DATA" not in quality


def test_bad_inputs_are_422_and_nothing_is_read(world):
    storage = FakeStorage(*run_rows(T0, 5, 1, 1))
    for kwargs in ({"tag": "o2_a"}, {"last": 0}, {"last": series.MAX_LAST + 1}):
        with pytest.raises(HTTPException) as error:
            _route(storage)(**kwargs)
        assert error.value.status_code == 422 and error.value.detail
    assert storage.calls == []


def test_no_series_goes_out_when_the_run_behind_the_forecasts_cannot_be_found(world):
    world.report_path.unlink()
    with pytest.raises(HTTPException) as error:
        _route(FakeStorage(*run_rows(T0, 5, 1, 1)))(last=5)
    assert error.value.status_code == 500 and "run id" in error.value.detail


# --------------------------------------------------------------------------
# the registry
# --------------------------------------------------------------------------

def test_the_route_is_registered_in_the_plant_lane_with_an_origin_for_every_field(world):
    route = C.route_lookup()[("GET", "/runtime/series")]
    assert route.lanes == (C.Lane.PLANT,) and route.writes == () and route.module == "main"
    body = _route(FakeStorage(*run_rows(T0, 40, 100, 1000)))(last=20)
    for key in body:
        assert C.origin_of(route, key) is not None, key
    for key in body["points"][0]:
        assert C.origin_of(route, f"points.{key}") is not None, key
    assert C.origin_of(route, "points.measured") is C.Origin.MEASURED
    for h in HORIZONS:
        assert C.origin_of(route, f"points.forecast_{h}min") is C.Origin.DERIVED
        assert C.origin_of(route, f"points.residual_{h}min") is C.Origin.DERIVED
    assert C.origin_of(route, "points.timestamp") is C.Origin.CONTEXT and C.origin_of(route, "window.n_points") is C.Origin.CONTEXT
    assert C.origin_of(route, "points.a_field_added_later") is C.Origin.DERIVED  # unlisted fields default to the stricter label
