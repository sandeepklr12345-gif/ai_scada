"""Tests for the API data contract, the lineage endpoints and the TEY card endpoint.

Run from the repository root:
    python -X utf8 -m pytest scripts/api -q

``scripts.api.main`` needs the GPU libraries and cannot be imported on every machine, so the routes in it are
checked from its source (ast) and the routers are mounted on a small test app. The reports below are hand-built
TEST FIXTURES, not real results.
"""

from __future__ import annotations

import ast
import csv
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.api import contract as C  # noqa: E402
from scripts.api import lane_keys  # noqa: E402
from scripts.api import lineage  # noqa: E402
from scripts.api.outage_risk import ENV_VAR as OUTAGE_ENV, router as outage_router  # noqa: E402
from scripts.api.reviews import router as reviews_router  # noqa: E402
from scripts.api.research_lock import router as research_router  # noqa: E402
from scripts.api.test_unit1_card_route import add_unit1_card  # noqa: E402
from scripts.outage_risk.test_outage_risk_api import _robustness_fixture  # noqa: E402

MAIN = PROJECT_ROOT / "scripts" / "api" / "main.py"
RUN_TEY = "20261119T123123Z-69e924b3"
RUN_ELIA = "20261119T100525Z-79156adb"
RUN_ROBUST = "20261119T120944Z-45d51270"
SHA = "c2677b64ebf057974e1b1fdda359d18ff4f4eac89dfe3cc7d96b933513cf4040"


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------

def _series(passes: bool, s2: bool, ratio: float = 0.8) -> dict:
    return {
        "metrics": {"2014-15": {"n": 100, "rmse": 1.8, "mae": 1.4, "bias": 1.0, "r2": 0.985}},
        "ratio_vs_B1": {"2014": {"point": ratio, "ci95": [ratio - 0.1, ratio + 0.1]},
                        "2015": {"point": ratio, "ci95": [ratio - 0.1, ratio + 0.1]}},
        "rmse_inside_envelope": {"n": 70, "rmse": 1.7}, "rmse_outside_envelope": {"n": 30, "rmse": 2.1},
        "interval": {"half_width_mwh": 1.5, "nominal": 0.9, "coverage": {"2014-15": {"point": 0.6, "ci95": [0.5, 0.7]}}},
        "drift": {"periods": {"calibration_2013": {"n": 10, "mean_residual": -0.4, "ci95": [-0.5, -0.3]},
                              "2014_rows_from_359": {"n": 10, "mean_residual": 1.1, "ci95": [0.8, 1.4]}}},
        "criteria": {"S1_accuracy": True, "S2_interval": s2, "passes": passes},
    }


def _tey_report(passes: bool = False) -> dict:
    tiers = {}
    for name, inputs in (("A0", ["AT", "AP"]), ("A1", ["AT", "AP", "TIT"]), ("A2", ["AT", "AP", "TIT", "CDP"])):
        base = {"metrics": {"2014-15": {"n": 100, "rmse": 14.9, "mae": 11.7, "bias": -0.7, "r2": -0.002}}}
        tiers[name] = {
            "inputs": inputs, "b1": {"input": inputs[-1], "slope": 1.0, "intercept": 0.0},
            "envelope": {"not_ready_share": {"2014-15": 0.26, "2014": 0.26, "2015": 0.25}, "mahalanobis_limit": 86.0,
                         "share_flagged_by_range": 0.04, "share_flagged_by_joint_distance_only": 0.22},
            "series": {"B0": base, "B1": {"metrics": {"2014-15": {"n": 100, "rmse": 2.3, "mae": 1.9, "bias": -0.1, "r2": 0.976}}},
                       "ridge": _series(False, False, 1.4),
                       "hgb": _series(passes and name == "A2", passes and name == "A2")}}
    years = {"fit": [2011, 2012], "calibration": [2013], "test": [2014, 2015]}
    design = {"years": years, "n_fit": 10, "n_calibration": 5, "n_test": 20, "test_label": "2014-15", "tiers": tiers}
    return {
        "run_id": RUN_TEY, "created_utc": "2026-11-19T12:31:23+00:00", "origin": "DERIVED", "scope": "test fixture",
        "protocol": {"file": "tey_protocol.json", "sha256": SHA, "declared_utc": "2026-11-19T12:19:31Z", "content": {}},
        "code": {"git_head": "775bbba", "git_branch": "test", "module_sha256": "69e924b3" + "0" * 56},
        "data": {"sha256": {"gt_2011.csv": "aa"}, "licence": "CC BY 4.0", "doi": "10.24432/C5WC95"},
        "paper_reference": {"U2-01": {"rmse_mwh": 1.744, "r2": 0.9864}},
        "results": {"primary": design, "paper_style": {**design, "years": {"fit": [2011, 2012, 2013], "calibration": [], "test": [2014, 2015]}}},
    }


def _elia_report() -> dict:
    row = {"mode": "strict", "fold": "f", "horizon_days": 30, "subset": "all", "status": "ok", "n_test": 10,
           "n_test_positive": 2, "n_test_units": 3, "n_test_units_with_positive": 1,
           "models": {n: {"auc": 0.6, "brier": 0.1, "brier_skill_vs_B1": 0.0} for n in ("B0", "B1", "B2", "M1", "M2")},
           "calibration_M1": {"slope": 1.0, "ece": 0.1}, "bootstrap": {"ci95": {}}}
    return {"run_id": RUN_ELIA, "created_utc": "2026-11-19T10:05:25+00:00", "origin": "DERIVED", "scope": "test",
            "code": {"git_head": "775bbba", "module_sha256": "79156adb" + "0" * 56},
            "data": {"ods202": {"sha256": "aa", "expected_sha256": "aa"}, "licence": "l", "attribution": "a"},
            "snapshot": {"snapshot_ts": "2026-10-06T14:43:16+00:00"},
            "protocol": {"primary": {"mode": "strict", "subset": "all", "horizon_days": 30}},
            "paper_reference": {"M1_auc": 0.821}, "modes": {"strict": {"results": [row]}}, "notes": ["n"],
            "latest_scores": {"as_of_utc": "2026-10-07T00:00:00+00:00", "model": "M1", "note": "n",
                              "units": [{"unit_id": "U1", "fuel": "NG", "p_30d": 0.3}]}}


REGISTER_COLUMNS = ["claim_id", "claim", "source_in_paper", "repo", "commit", "script", "data", "run_id", "status", "evidence", "next_action"]


def _write_register(path: Path, rows: List[Dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REGISTER_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({c: row.get(c, "") for c in REGISTER_COLUMNS})


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """Reports, register and outage reports in a temp tree, with the environment pointing at them."""
    reports = tmp_path / "reports"
    for folder, name, report in (("virtual_sensors", "unit2_tey_card.json", _tey_report()),
                                 ("outage_risk", "elia_risk_evaluation.json", _elia_report()),
                                 ("outage_risk", "elia_robustness.json", {**_robustness_fixture(), "run_id": RUN_ROBUST})):
        (reports / folder).mkdir(parents=True, exist_ok=True)
        (reports / folder / name).write_text(json.dumps(report), encoding="utf-8")
    (reports / "notes").mkdir()
    (reports / "notes" / "not_a_report.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    (reports / "notes" / "broken.json").write_text("{ nope", encoding="utf-8")
    (reports / "notes" / "no_run_id.json").write_text(json.dumps({"created_utc": "x"}), encoding="utf-8")
    register = tmp_path / "claims.csv"
    _write_register(register, [
        {"claim_id": "X1", "claim": "c1", "repo": "public", "run_id": RUN_TEY, "status": "reproduced"},
        {"claim_id": "X2", "claim": "c2", "repo": "public", "run_id": f"{RUN_TEY}; {RUN_ELIA}", "status": "reproduced_partly"},
        {"claim_id": "X3", "claim": "c3", "repo": "none", "run_id": "", "status": "unchecked"},
    ])
    monkeypatch.setenv(lineage.REPORTS_ENV, str(reports))
    monkeypatch.setenv(lineage.REGISTER_ENV, str(register))
    monkeypatch.setenv(OUTAGE_ENV, str(reports / "outage_risk"))
    return tmp_path


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(outage_router)
    app.include_router(reviews_router)
    app.include_router(research_router)  # its lock middleware is tested in test_research_lock.py
    C.install_contract(app)
    return app


@pytest.fixture()
def client(world):
    return TestClient(_app())


# --------------------------------------------------------------------------
# registry vs the code
# --------------------------------------------------------------------------

def _main_tree() -> ast.Module:
    return ast.parse(MAIN.read_text(encoding="utf-8"))


def _main_routes() -> Dict[tuple, ast.FunctionDef]:
    found = {}
    for node in ast.walk(_main_tree()):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and isinstance(dec.func.value, ast.Name)
                        and dec.func.value.id == "app" and dec.args and isinstance(dec.args[0], ast.Constant)):
                    found[(dec.func.attr.upper(), dec.args[0].value)] = node
    return found


def _router_routes(app: FastAPI) -> set:
    return {(m, r.path) for r in app.routes if hasattr(r, "methods") and r.path not in {"/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
            for m in r.methods if m != "HEAD"}


def test_registry_has_no_duplicates():
    keys = [(r.method, r.path) for r in C.ROUTES]
    assert len(keys) == len(set(keys))


def test_every_route_is_registered_and_every_registered_route_exists():
    actual = set(_main_routes()) | _router_routes(_app())
    assert actual == {(r.method, r.path) for r in C.ROUTES}


def test_main_adds_routes_only_through_get_and_post_decorators():
    used = {n.attr for n in ast.walk(_main_tree())
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "app"}
    assert used <= {"get", "post", "include_router", "add_middleware"}
    assert {path for method, path in _main_routes() if method == "POST"} == {"/forecast", "/decision"}


def test_returned_top_level_keys_of_main_routes_each_have_an_origin():
    for (method, path), fn in _main_routes().items():
        route = C.route_lookup()[(method, path)]
        keys = {k.value for node in ast.walk(fn) if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict)
                for k in node.value.keys if isinstance(k, ast.Constant)}
        assert keys, path
        missing = {k for k in keys if C.origin_of(route, k) is None}
        assert not missing, f"{path}: no origin for {sorted(missing)}"


def test_registered_fields_are_all_valid_origins_and_never_control_words():
    words = {"command", "commands", "control", "setpoint", "setpoints", "actuate", "actuator", "override", "shutdown", "trip"}
    for route in C.ROUTES:
        assert route.fields, route.path
        for name, origin in route.fields.items():
            assert isinstance(origin, C.Origin)
            assert not words & set(re.split(r"[^a-z0-9]+", name.lower())), name
        assert not words & set(re.split(r"[^a-z0-9]+", route.path.lower())), route.path


def test_origin_of_uses_the_longest_registered_prefix():
    decision = C.route_lookup()[("POST", "/decision")]
    assert C.origin_of(decision, "decision") is C.Origin.DERIVED
    assert C.origin_of(decision, "decision.level") is C.Origin.DERIVED
    assert C.origin_of(decision, "decision.decision_event_id") is C.Origin.CONTEXT
    assert C.origin_of(decision, "forecast.p_1h") is C.Origin.DERIVED
    assert C.origin_of(decision, "something_new") is None
    assert C.origin_of(C.route_lookup()[("GET", "/models")], "anything") is C.Origin.CONTEXT


def test_measured_values_are_never_marked_as_derived_and_estimates_never_as_measured():
    tey = C.route_lookup()[("GET", "/virtual-sensors/unit2-tey")]
    assert C.Origin.MEASURED not in set(tey.fields.values())
    measured = {r.path for r in C.ROUTES if C.Origin.MEASURED in r.fields.values()}
    assert measured == {"/runtime/latest", "/runtime/raw", "/runtime/series"}
    for path in ("/forecast", "/predictions/latest", "/decision/history"):
        assert C.Origin.MEASURED not in {o for r in C.ROUTES if r.path == path for o in r.fields.values()}


def test_match_route_handles_templates_and_head():
    assert C.match_route("GET", "/lineage/runs/abc").path == "/lineage/runs/{run_id}"
    assert C.match_route("GET", "/lineage/runs").path == "/lineage/runs"
    assert C.match_route("HEAD", "/health").path == "/health"
    assert C.match_route("GET", "/lineage/runs/a/b") is None
    assert C.match_route("POST", "/health") is None
    assert C.match_route("GET", "/forecast") is None


# --------------------------------------------------------------------------
# lanes
# --------------------------------------------------------------------------

def test_every_lane_violation_is_a_current_known_gap_and_every_gap_is_still_a_violation():
    violations = {path for path, _ in C.lane_violations()}
    assert violations == {g.route for g in C.known_gaps()}
    assert bool(violations) == any(not k.configured for k in lane_keys.load().values())
    assert {g.id for g in C.known_gaps()} <= {"LANE-01"}


def test_lane_check_flags_unknown_domain_wrong_lane_and_unconfigured_domain():
    keys = {"A": lane_keys.LaneKey("A", "plant_signals", 1, 3), "B": lane_keys.LaneKey("B", "security", 2, None)}

    def route(lanes, domain):
        return C.Route("POST", "/x", "t", lanes, {"status": C.Origin.STATUS}, "t", (C.Write("alarms_events", domain),))

    assert C.lane_violations([route((C.Lane.PLANT,), "A")], keys) == []
    assert C.lane_violations([route((C.Lane.PLANT, C.Lane.SECURITY), "A")], keys) == []
    assert C.lane_violations([route((C.Lane.PLANT,), "Z")], keys)
    assert C.lane_violations([route((C.Lane.OUTAGE,), "A")], keys)
    assert C.lane_violations([route((C.Lane.SECURITY,), "A")], keys)
    assert C.lane_violations([route((C.Lane.SECURITY,), "B")], keys)
    assert [g.id for g in C.known_gaps(keys)] == ["LANE-01"] and C.known_gaps(keys)[0].summary.startswith("Decisions of B ")
    done = {"A": keys["A"], "B": lane_keys.LaneKey("B", "security", 2, 11)}
    assert C.known_gaps(done) == () and C.lane_violations([route((C.Lane.SECURITY,), "B")], done) == []


def test_main_never_hard_codes_a_key_for_a_write_and_uses_every_configured_domain():
    tree = _main_tree()
    keys = lane_keys.load()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith(("persist_", "insert_", "save_")):
            assert not {"source_id", "equipment_id"} & {a.arg for a in node.args.args}, node.name
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name.startswith(("persist_", "insert_", "save_")):
                literal_keys = {k.arg for k in node.keywords if isinstance(k.value, ast.Constant)}
                assert not {"source_id", "equipment_id"} & literal_keys, name
    persist = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "persist_dss_decision_event")
    assert "model_domain" in {a.arg for a in persist.args.args}
    assert "write_key" in {n.func.id for n in ast.walk(persist) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    # literal keys that remain are reads of the plant lane, and they equal the configured 600 MW key
    literal = {(kw["source_id"], kw["equipment_id"]) for n in ast.walk(tree) if isinstance(n, ast.Call)
               for kw in [{k.arg: k.value.value for k in n.keywords if isinstance(k.value, ast.Constant)}]
               if {"source_id", "equipment_id"} <= kw.keys()}
    assert literal == {(keys["600MW"].source_id, keys["600MW"].equipment_id)}
    # every model domain the route can produce has a lane key, and every lane key is a domain the route produces
    domains = {n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
               and any(isinstance(t, ast.Name) and t.id == "model_domain" for t in n.targets)}
    assert domains == set(keys)


def test_decision_history_reads_only_through_the_lane_key_helper():
    fn = _main_routes()[("GET", "/decision/history")]
    called = {getattr(n.func, "id", getattr(n.func, "attr", "")) for n in ast.walk(fn) if isinstance(n, ast.Call)}
    assert "recent_decision_events" in called and "get_recent_alarms" not in called


def test_no_sql_statement_touches_two_lane_keyed_tables_or_joins_tracks():
    """A statement that reads or writes more than one of measurements, ai_predictions and alarms_events could mix
    Track A rows with Track B rows; reference tables (parameters, equipment, plants) may be joined."""
    lane_tables = ("measurements", "ai_predictions", "alarms_events")
    files = [PROJECT_ROOT / "scripts" / "database" / "postgres_storage.py",
             PROJECT_ROOT / "scripts" / "integration" / "postgres_scada_reader.py"]
    seen = 0
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", node.value):
                sql = node.value.lower()
                seen += 1
                assert not re.search(r"\bunion\b", sql), path.name
                touched = {t for t in lane_tables if re.search(rf"\b{t}\b", sql)}
                assert len(touched) <= 1, f"{path.name}: {sorted(touched)}"
    assert seen >= 5


def test_sql_scan_would_catch_a_cross_table_statement():
    sql = "select * from measurements m join ai_predictions p on p.timestamp = m.timestamp".lower()
    assert len({t for t in ("measurements", "ai_predictions", "alarms_events") if re.search(rf"\b{t}\b", sql)}) == 2


def test_api_modules_contain_no_write_or_network_path():
    banned_imports = {"psycopg2", "psycopg", "sqlalchemy", "paho", "socket", "subprocess", "requests", "httpx", "urllib", "ftplib", "smtplib"}
    banned_calls = {"write_text", "write_bytes", "unlink", "rename", "mkdir", "touch", "rmtree"}
    banned_os = {"remove", "replace", "rename", "system", "unlink", "makedirs", "mkdir", "popen", "startfile", "move", "copy", "copyfile"}
    for name in ("contract.py", "lineage.py", "outage_risk.py", "lane_keys.py", "decision_events.py", "series.py",
                 "plant_contract.py", "system_status.py"):
        tree = ast.parse((PROJECT_ROOT / "scripts" / "api" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not {a.name.split(".")[0] for a in node.names} & banned_imports, name
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] not in banned_imports, name
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute):
                    assert func.attr not in banned_calls, f"{name}: {func.attr}"
                    if isinstance(func.value, ast.Name) and func.value.id in {"os", "shutil"}:
                        assert func.attr not in banned_os, f"{name}: {func.value.id}.{func.attr}"
                if isinstance(func, ast.Name) and func.id == "open":
                    mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "r"
                    assert not set(str(mode)) & set("wax+"), f"{name}: open mode {mode}"


# --------------------------------------------------------------------------
# stamp
# --------------------------------------------------------------------------

def test_stamp_enforces_the_rules_of_each_origin():
    assert C.validate_stamp(C.stamp(C.Origin.CONTEXT, C.Lane.SYSTEM)) == []
    with pytest.raises(ValueError, match="run_id"):
        C.stamp(C.Origin.DERIVED, C.Lane.PLANT, lineage={"a": 1})
    with pytest.raises(ValueError, match="lineage"):
        C.stamp(C.Origin.DERIVED, C.Lane.PLANT, run_id="r")
    with pytest.raises(ValueError, match="readiness"):
        C.stamp(C.Origin.DERIVED, C.Lane.PLANT, run_id="r", lineage={"a": 1}, readiness="MAYBE")
    with pytest.raises(ValueError, match="source_id"):
        C.stamp(C.Origin.MEASURED, C.Lane.PLANT, unit_id="u1", time_basis="replay", quality=[])
    ok = C.stamp(C.Origin.MEASURED, C.Lane.PLANT, source_id="s", unit_id="u1", time_basis="replay", quality=["GOOD"])
    assert ok["mode"] == "HISTORICAL_REPLAY" and ok["control_path"] is False and ok["quality"] == ["GOOD"]
    assert any("control_path" in p for p in C.validate_stamp({**ok, "control_path": True}))
    assert any("mode" in p for p in C.validate_stamp({**ok, "mode": "LIVE"}))
    assert C.validate_stamp({"value_origin": "GUESS"})


# --------------------------------------------------------------------------
# headers and the write guard
# --------------------------------------------------------------------------

def test_every_get_route_sets_the_contract_headers(client, world):
    add_unit1_card(world)  # not in the shared fixture: it would change the run catalogue the lineage tests count
    for route in C.ROUTES:
        if route.method != "GET" or route.module == "main":
            continue
        url = route.path.replace("{run_id}", RUN_TEY)
        response = client.get(url)
        assert response.status_code == 200, url
        assert response.headers["x-data-mode"] == "HISTORICAL_REPLAY" and response.headers["x-control-path"] == "none", url
        assert response.headers["x-lane"] == ",".join(sorted(l.value for l in route.lanes)), url
        assert set(response.headers["x-value-origin"].split(",")) == {o.value for o in route.fields.values()}, url


def test_unknown_get_is_404_and_still_marked_as_replay(client):
    response = client.get("/not-a-route")
    assert response.status_code == 404 and response.headers["x-data-mode"] == "HISTORICAL_REPLAY"
    assert "x-lane" not in response.headers


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/command", "/control/setpoint", "/lineage/runs", "/virtual-sensors/unit2-tey", "/virtual-sensors/unit1", "/outage-risk/summary", "//forecast", "/forecast/"])
def test_write_methods_to_unregistered_paths_are_refused(client, method, path):
    response = getattr(client, method)(path)
    assert response.status_code == 405
    assert response.headers["x-control-path"] == "none"
    assert "no write or command path" in response.text


def test_a_registered_post_route_passes_the_guard_and_a_new_one_does_not():
    app = FastAPI()

    @app.post("/forecast")
    def forecast():
        return {"status": "success", "forecast": {}}

    @app.post("/brand-new-write")
    def brand_new():
        return {"status": "success"}

    C.install_contract(app)
    local = TestClient(app)
    ok = local.post("/forecast")
    assert ok.status_code == 200 and ok.headers["x-lane"] == "plant_signals" and ok.headers["x-value-origin"] == "CONTEXT,DERIVED,STATUS"
    assert local.post("/brand-new-write").status_code == 405


def test_app_exposes_only_get_and_head_apart_from_the_registered_posts(client):
    writes = {(m, r.path) for r in client.app.routes if hasattr(r, "methods") for m in r.methods if m not in ("GET", "HEAD")}
    # the operator review log and the Research passcode; /forecast and /decision live in main.py
    assert writes == {("POST", "/decision/reviews"), ("POST", "/research/session"), ("POST", "/research/session/end")}


def test_contract_endpoints(client):
    origins = client.get("/contract/origins").json()
    assert set(origins["origins"]) == {"MEASURED", "DERIVED", "CONTEXT", "STATUS"}
    assert origins["readiness_values"] == ["READY", "NOT_READY", "UNAVAILABLE"]
    routes = client.get("/contract/routes").json()
    assert routes["n_routes"] == len(C.ROUTES) == len(routes["routes"])
    assert [g["id"] for g in routes["known_gaps"]] == [g.id for g in C.known_gaps()]
    assert {k["model_domain"]: (k["lane"], k["source_id"], k["equipment_id"]) for k in routes["lane_keys"]} == {
        k.domain: (k.lane, k.source_id, k.equipment_id) for k in lane_keys.load().values()}
    decision = next(r for r in routes["routes"] if r["path"] == "/decision")
    assert decision["writes"] == [{"table": "alarms_events", "model_domain": "600MW"}]
    banner = client.get("/contract/banner").json()
    assert banner["mode"] == "HISTORICAL_REPLAY" and banner["live_plant_connection"] is False and banner["control_path"] is False


# --------------------------------------------------------------------------
# every response: origin on every field, valid contract block
# --------------------------------------------------------------------------

def test_every_field_of_every_testable_route_has_an_origin_and_a_valid_contract_block(client, world):
    add_unit1_card(world)
    params = {"/outage-risk/robustness": {"include_grid": "true"}}
    for route in C.ROUTES:
        if route.method != "GET" or route.module == "main" or "*" in route.fields:
            continue
        url = route.path.replace("{run_id}", RUN_TEY)
        body = client.get(url, params=params.get(route.path, {})).json()
        assert set(body) == {name.split(".")[0] for name in route.fields}, url
        assert all(C.origin_of(route, key) is not None for key in body), url
        if "contract" in body:
            assert C.validate_stamp(body["contract"]) == [], url


def test_outage_envelope_gains_a_contract_block_without_changing_existing_fields(client):
    body = client.get("/outage-risk/summary").json()
    assert body["origin"] == "DERIVED" and body["historical_snapshot"] is True and body["run_id"] == RUN_ELIA
    block = body["contract"]
    assert block["value_origin"] == "DERIVED" and block["lane"] == "outage_events" and block["run_id"] == RUN_ELIA
    assert block["quality"] == [] and block["lineage"]["data_sha256"] == "aa"
    assert block["time_basis"].startswith("historical snapshot 2026-10-06")


def test_outage_contract_flags_a_snapshot_mismatch_and_refuses_a_report_without_a_run_id(client, world):
    path = world / "reports" / "outage_risk" / "elia_risk_evaluation.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["data"]["ods202"]["sha256"] = "bb"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert client.get("/outage-risk/summary").json()["contract"]["quality"] == ["DATA_DOES_NOT_MATCH_EXPECTED_SNAPSHOT"]
    del report["run_id"]
    path.write_text(json.dumps(report), encoding="utf-8")
    response = client.get("/outage-risk/summary")
    assert response.status_code == 500 and "run id" in response.text and str(world) not in response.text


# --------------------------------------------------------------------------
# lineage
# --------------------------------------------------------------------------

def test_run_catalogue_lists_valid_reports_newest_first_without_local_paths(client, world):
    body = client.get("/lineage/runs").json()
    assert body["status"] == "success" and body["contract"]["value_origin"] == "CONTEXT"
    ids = [r["run_id"] for r in body["runs"]]
    assert ids == [RUN_TEY, RUN_ELIA, RUN_ROBUST]
    created = [r["created_utc"] for r in body["runs"]]
    assert created == sorted(created, reverse=True)
    assert body["n_runs"] == 3
    tey = next(r for r in body["runs"] if r["run_id"] == RUN_TEY)
    assert tey["report_file"] == "virtual_sensors/unit2_tey_card.json" and tey["area"] == "virtual_sensors"
    assert tey["protocol_sha256"] == SHA and tey["code_git_head"] == "775bbba" and tey["data_sha256"] == {"gt_2011.csv": "aa"}
    assert tey["n_claims"] == 2
    assert next(r for r in body["runs"] if r["run_id"] == RUN_ELIA)["data_sha256"] == "aa"
    assert str(world) not in json.dumps(body)


def test_run_catalogue_filters_by_area_and_validates_limit(client):
    assert [r["area"] for r in client.get("/lineage/runs", params={"area": "outage_risk"}).json()["runs"]] == ["outage_risk"] * 2
    assert client.get("/lineage/runs", params={"limit": 1}).json()["runs"].__len__() == 1
    assert client.get("/lineage/runs", params={"limit": 0}).status_code == 422
    assert client.get("/lineage/runs", params={"limit": 501}).status_code == 422


def test_run_detail_joins_the_claims_that_cite_it(client):
    body = client.get(f"/lineage/runs/{RUN_TEY}").json()
    assert body["run"]["run_id"] == RUN_TEY and body["claims_register_available"] is True
    assert [c["claim_id"] for c in body["claims"]] == ["X1", "X2"]
    assert body["claims_by_status"] == {"reproduced": 1, "reproduced_partly": 1}
    assert [c["claim_id"] for c in client.get(f"/lineage/runs/{RUN_ELIA}").json()["claims"]] == ["X2"]
    assert client.get(f"/lineage/runs/{RUN_ROBUST}").json()["claims"] == []


@pytest.mark.parametrize("run_id", ["bad", "20261119T123123Z-XYZ", "20261119T123123Z-69E924B3", "..%2F..%2Fetc%2Fpasswd", "%2e%2e%2f%2e%2e%2freports", "20261119T123123Z-69e924b3%00"])
def test_run_detail_rejects_malformed_ids_without_touching_the_filesystem(client, world, run_id):
    response = client.get(f"/lineage/runs/{run_id}")
    assert response.status_code in (404, 422)
    assert str(world) not in response.text


def test_unknown_run_is_404(client):
    response = client.get("/lineage/runs/20261119T000000Z-00000000")
    assert response.status_code == 404 and "No report records" in response.text


def test_claims_endpoint_filters_and_counts(client):
    body = client.get("/lineage/claims").json()
    assert body["n_claims"] == 3 and body["by_status"] == {"reproduced": 1, "reproduced_partly": 1, "unchecked": 1}
    assert [c["claim_id"] for c in client.get("/lineage/claims", params={"status": "unchecked"}).json()["claims"]] == ["X3"]
    limited = client.get("/lineage/claims", params={"limit": 1}).json()
    assert limited["n_returned"] == 1 and len(limited["claims"]) == 1
    assert client.get("/lineage/claims", params={"limit": 0}).status_code == 422
    assert client.get("/lineage/claims", params={"status": "x" * 33}).status_code == 422


def test_missing_register_and_missing_reports_are_handled_without_leaking_paths(client, world, monkeypatch):
    monkeypatch.setenv(lineage.REGISTER_ENV, str(world / "nowhere.csv"))
    response = client.get("/lineage/claims")
    assert response.status_code == 404 and str(world) not in response.text
    run = client.get(f"/lineage/runs/{RUN_TEY}").json()
    assert run["claims_register_available"] is False and run["claims"] == []
    monkeypatch.setenv(lineage.REPORTS_ENV, str(world / "no_reports"))
    assert client.get("/lineage/runs").json()["n_runs"] == 0


def test_catalogue_and_register_follow_edits_to_the_files(client, world):
    assert client.get("/lineage/claims").json()["n_claims"] == 3
    _write_register(world / "claims.csv", [{"claim_id": "Y1", "status": "reproduced", "run_id": RUN_TEY},
                                           {"claim_id": "Y2", "status": "reproduced", "run_id": RUN_TEY},
                                           {"claim_id": "Y3", "status": "reproduced", "run_id": RUN_TEY},
                                           {"claim_id": "Y4", "status": "unchecked"}])
    assert client.get("/lineage/claims").json()["n_claims"] == 4
    assert len(client.get(f"/lineage/runs/{RUN_TEY}").json()["claims"]) == 3
    extra = {**_elia_report(), "run_id": "20261120T000000Z-aaaaaaaa", "created_utc": "2026-11-20T00:00:00+00:00"}
    (world / "reports" / "outage_risk" / "later.json").write_text(json.dumps(extra), encoding="utf-8")
    assert client.get("/lineage/runs").json()["runs"][0]["run_id"] == "20261120T000000Z-aaaaaaaa"


def test_real_register_run_ids_all_resolve_when_reports_are_present():
    """Against the repository's own files (skipped on a machine that has none)."""
    register = PROJECT_ROOT / "docs" / "claims_register.csv"
    reports = PROJECT_ROOT / "reports"
    if not register.is_file() or not reports.is_dir():
        pytest.skip("no register or reports in this checkout")
    known = {r["run_id"] for r in lineage._build_catalogue(tuple((str(p), m, s) for p, m, s in lineage._report_files(reports)), str(reports))}
    with open(register, encoding="utf-8", newline="") as handle:
        cited = {t for row in csv.DictReader(handle) for t in lineage._run_tokens(row["run_id"])}
    assert cited and cited <= known, sorted(cited - known)


# --------------------------------------------------------------------------
# TEY card endpoint
# --------------------------------------------------------------------------

def test_tey_endpoint_reports_not_ready_and_offers_no_estimate(client):
    body = client.get("/virtual-sensors/unit2-tey").json()
    assert body["readiness"] == "NOT_READY" and body["estimate_available"] is False
    block = body["contract"]
    assert block["value_origin"] == "DERIVED" and block["lane"] == "plant_signals" and block["run_id"] == RUN_TEY
    assert block["readiness"] == "NOT_READY" and block["unit_id"] == "Unit 2 gas turbine"
    assert set(block["quality"]) == {"NO_CLOCK_IN_SOURCE_FILES", "INTERVAL_NOT_CALIBRATED", "NO_CANDIDATE_PASSES"}
    assert block["lineage"]["protocol_sha256"] == SHA and block["lineage"]["data_doi"] == "10.24432/C5WC95"
    assert len(body["candidates"]) == 6 and not any(c["passes"] for c in body["candidates"])
    assert {(c["tier"], c["model"]) for c in body["candidates"]} == {(t, m) for t in ("A0", "A1", "A2") for m in ("ridge", "hgb")}
    assert len(body["baselines"]) == 6 and {b["baseline"] for b in body["baselines"]} == {"B0", "B1"}
    first = body["candidates"][0]
    assert first["interval_coverage"]["point"] == 0.6 and first["not_ready_share"] == 0.26
    assert first["mean_residual_by_period_mwh"] == {"calibration_2013": -0.4, "2014_rows_from_359": 1.1}
    assert body["paper_style_comparison"]["paper_reference"]["U2-01"]["rmse_mwh"] == 1.744
    assert "pre-registration" in body["protocol"]["note"] and len(body["limits"]) == 4


def test_tey_endpoint_is_ready_only_when_a_candidate_passes_both_criteria(client, world):
    path = world / "reports" / "virtual_sensors" / "unit2_tey_card.json"
    path.write_text(json.dumps(_tey_report(passes=True)), encoding="utf-8")
    body = client.get("/virtual-sensors/unit2-tey").json()
    assert body["readiness"] == "READY" and body["contract"]["readiness"] == "READY"
    assert "NO_CANDIDATE_PASSES" not in body["contract"]["quality"] and "INTERVAL_NOT_CALIBRATED" not in body["contract"]["quality"]
    assert body["estimate_available"] is False


def test_tey_endpoint_missing_or_malformed_report(client, world):
    path = world / "reports" / "virtual_sensors" / "unit2_tey_card.json"
    report = _tey_report()
    del report["results"]["primary"]["tiers"]["A2"]["series"]["hgb"]["criteria"]
    path.write_text(json.dumps(report), encoding="utf-8")
    response = client.get("/virtual-sensors/unit2-tey")
    assert response.status_code == 500 and str(world) not in response.text and "could not be read" in response.text
    path.unlink()
    response = client.get("/virtual-sensors/unit2-tey")
    assert response.status_code == 404 and str(world) not in response.text and "tey_eval" in response.text
