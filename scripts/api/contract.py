"""Data contract for the read-only API: where every value comes from, and what the API may never do.

Backend only and additive: no existing response body changes. It adds

* a vocabulary (``Origin``: MEASURED / DERIVED / CONTEXT / STATUS; ``Lane``: plant signals, outage
  events, security) and a registry of every route with the origin of every response field;
* response headers on every reply (``X-Data-Mode``, ``X-Control-Path``, and for registered routes
  ``X-Lane`` and ``X-Value-Origin``), so a client can show the "historical replay" banner and the
  origin without parsing the body;
* a fail-closed write guard: a POST, PUT, PATCH or DELETE to a path that is not in the registry is
  refused with 405, so a new write route cannot appear without being registered and reviewed;
* ``stamp()`` for new endpoints, a standard ``contract`` block with source, unit, run, time basis,
  quality and lineage, and ``validate_stamp()`` to check it;
* ``GET /contract/origins``, ``/contract/routes`` and ``/contract/banner``.

Install (the two lines at the end of ``scripts/api/main.py``)::

    from scripts.api.contract import install_contract
    install_contract(app)

Nothing here reads or writes plant data, and there is no path from this API to a plant.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from scripts.api import lane_keys

MODE = "HISTORICAL_REPLAY"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CONTROL_WORDS = ("command", "control", "setpoint", "set_point", "actuat", "override", "shutdown", "trip", "write_tag")


class Origin(str, Enum):
    MEASURED = "MEASURED"
    DERIVED = "DERIVED"
    CONTEXT = "CONTEXT"
    STATUS = "STATUS"


class Lane(str, Enum):
    PLANT = "plant_signals"
    OUTAGE = "outage_events"
    SECURITY = "security"
    SYSTEM = "system"


ORIGIN_RULES: Dict[Origin, dict] = {
    Origin.MEASURED: {
        "meaning": "A value read from a plant signal. Here it is replayed from historical files, never live.",
        "requires": ["source_id", "unit_id", "time_basis", "quality"],
        "never": "the output of a model",
    },
    Origin.DERIVED: {
        "meaning": "Computed by a model or rule from other values: a forecast, an estimate, a risk score, a decision.",
        "requires": ["run_id", "lineage"],
        "never": "shown as a measurement; an estimate also carries readiness (READY, NOT_READY or UNAVAILABLE)",
    },
    Origin.CONTEXT: {
        "meaning": "Descriptive information: identifiers, names, horizons, licences, scope, timestamps of records.",
        "requires": [],
        "never": "treated as a process value",
    },
    Origin.STATUS: {
        "meaning": "State of the system, of the data or of a workflow step: ok, available, quality flags, pending review.",
        "requires": [],
        "never": "treated as a process value",
    },
}

READINESS = ("READY", "NOT_READY", "UNAVAILABLE")

REPLAY_BANNER = {
    "mode": MODE,
    "text": "Historical replay. Values come from stored files, not from a live plant.",
    "live_plant_connection": False,
    "control_path": False,
    "writes_to_plant": False,
}


@dataclass(frozen=True)
class Write:
    """A record the route persists, and the model domain whose lane key (config/lane_keys.json) it is stored under."""
    table: str
    domain: str


@dataclass(frozen=True, eq=False)
class Route:
    method: str
    path: str
    module: str
    lanes: Tuple[Lane, ...]
    fields: Dict[str, Origin]
    summary: str
    writes: Tuple[Write, ...] = ()


O, L = Origin, Lane

_OUTAGE_ENVELOPE = {
    "status": O.STATUS, "origin": O.CONTEXT, "scope": O.CONTEXT, "historical_snapshot": O.STATUS, "run_id": O.CONTEXT,
    "created_utc": O.CONTEXT, "snapshot_ts": O.CONTEXT, "data_matches_expected_snapshot": O.STATUS,
    "licence": O.CONTEXT, "attribution": O.CONTEXT, "contract": O.CONTEXT,
}
_LINEAGE_ENVELOPE = {"status": O.STATUS, "contract": O.CONTEXT}

ROUTES: Tuple[Route, ...] = (
    Route("GET", "/health", "main", (L.SYSTEM,), {"status": O.STATUS, "service": O.CONTEXT}, "Service health"),
    Route("GET", "/system/status", "main", (L.SYSTEM,), {"status": O.STATUS, "checked_utc": O.CONTEXT, "database": O.STATUS, "feed": O.STATUS, "contract": O.CONTEXT},
          "Whether the database answers and whether new rows are being stored (not a test of the MQTT broker)"),
    Route("GET", "/research/session", "research_lock", (L.SYSTEM,),
          {"status": O.STATUS, "passcode_set": O.STATUS, "expires_utc": O.STATUS, "note": O.CONTEXT},
          "Whether this browser has unlocked the Research pages with the passcode"),
    Route("POST", "/research/session", "research_lock", (L.SYSTEM,),
          {"status": O.STATUS, "detail": O.STATUS, "token": O.STATUS, "expires_utc": O.STATUS, "note": O.CONTEXT},
          "Give the Research passcode; the token unlocks the data routes for 8 hours at most (kept in memory, not stored)"),
    Route("POST", "/research/session/end", "research_lock", (L.SYSTEM,), {"status": O.STATUS, "note": O.CONTEXT},
          "Lock the Research pages again for this browser"),
    Route("GET", "/models", "main", (L.SYSTEM,), {"*": O.CONTEXT}, "Descriptions of the models"),
    Route("POST", "/forecast", "main", (L.PLANT,), {"status": O.STATUS, "forecast": O.DERIVED, "contract": O.CONTEXT},
          "Forecast from supplied features (computes and returns; nothing is stored)"),
    Route("POST", "/decision", "main", (L.PLANT,),
          {"status": O.STATUS, "model_domain": O.CONTEXT, "forecast": O.DERIVED, "decision": O.DERIVED,
           "decision.decision_event_id": O.CONTEXT, "decision.anomaly_state": O.STATUS, "contract": O.CONTEXT},
          "Decision-support level for supplied features; stores a review record, never a command, under the lane key of its model domain",
          (Write("alarms_events", "600MW"),)),
    Route("GET", "/runtime/latest", "main", (L.PLANT,),
          {"status": O.STATUS, "measurement": O.MEASURED, "measurement.measurement_id": O.CONTEXT,
           "measurement.timestamp": O.CONTEXT, "measurement.source_id": O.CONTEXT, "measurement.equipment_id": O.CONTEXT,
           "measurement.parameter_id": O.CONTEXT, "measurement.quality_status": O.STATUS, "contract": O.CONTEXT},
          "Latest replayed 600 MW measurement"),
    Route("GET", "/runtime/raw", "main", (L.PLANT,),
          {"status": O.STATUS, "available": O.STATUS, "source": O.CONTEXT, "timestamp": O.CONTEXT, "step": O.CONTEXT,
           "feature_count": O.CONTEXT, "features": O.MEASURED, "contract": O.CONTEXT},
          "Latest replayed 71-field raw row"),
    Route("GET", "/runtime/series", "main", (L.PLANT,),
          {"status": O.STATUS, "tag": O.CONTEXT, "unit": O.CONTEXT, "horizons_minutes": O.CONTEXT,
           "points": O.DERIVED, "points.measurement_id": O.CONTEXT, "points.timestamp": O.CONTEXT,
           "points.measured": O.MEASURED, "points.quality_status": O.STATUS, "window": O.CONTEXT, "contract": O.CONTEXT},
          "Measured 600 MW power with the forecast made for each moment and the signed residual (newest replay only)"),
    Route("GET", "/runtime/forecast-scores", "main", (L.PLANT,),
          {"status": O.STATUS, "tag": O.CONTEXT, "unit": O.CONTEXT, "min_pairs": O.CONTEXT, "scores": O.DERIVED,
           "scores.horizon_minutes": O.CONTEXT, "scores.n_pairs": O.CONTEXT, "scores.comparison": O.DERIVED,
           "window": O.CONTEXT, "reading": O.CONTEXT, "contract": O.CONTEXT},
          "Stored forecasts and persistence scored against the power measured later, per horizon (newest replay only, descriptive)"),
    Route("GET", "/predictions/latest", "main", (L.PLANT,),
          {"status": O.STATUS, "predictions": O.DERIVED, "predictions.prediction_id": O.CONTEXT,
           "predictions.timestamp": O.CONTEXT, "predictions.source_id": O.CONTEXT, "predictions.equipment_id": O.CONTEXT,
           "predictions.model_name": O.CONTEXT, "predictions.prediction_type": O.CONTEXT,
           "predictions.prediction_horizon_minutes": O.CONTEXT, "contract": O.CONTEXT},
          "Latest stored forecast batch"),
    Route("GET", "/decision/history", "main", (L.PLANT,),
          {"status": O.STATUS, "events": O.DERIVED, "events.event_id": O.CONTEXT, "events.timestamp": O.CONTEXT,
           "events.source_id": O.CONTEXT, "events.equipment_id": O.CONTEXT, "events.event_type": O.CONTEXT,
           "events.model_domain": O.CONTEXT, "events.status": O.STATUS, "events.decision": O.DERIVED, "contract": O.CONTEXT},
          "Recent stored decision-support events, each labelled with its model domain (one query per lane key)"),
    Route("GET", "/decision/reviews", "reviews", (L.PLANT,), {"status": O.STATUS, "note": O.CONTEXT, "reviews": O.CONTEXT},
          "Operator answers to stored decision events, newest first (a review log, not plant data)"),
    Route("POST", "/decision/reviews", "reviews", (L.PLANT,),
          {"status": O.STATUS, "detail": O.STATUS, "note": O.CONTEXT, "review": O.CONTEXT},
          "A signed-in operator answers one stored decision event; stored in a local review log, never a command",
          (Write("decision_reviews (local SQLite, not PostgreSQL)", "600MW"),)),
    Route("GET", "/outage-risk/summary", "outage_risk", (L.OUTAGE,),
          {**_OUTAGE_ENVELOPE, "protocol": O.CONTEXT, "paper_reference": O.CONTEXT, "headline": O.DERIVED,
           "n_results_total": O.CONTEXT, "data": O.CONTEXT, "snapshot": O.CONTEXT, "notes": O.CONTEXT},
          "Elia forced-outage evaluation summary"),
    Route("GET", "/outage-risk/units", "outage_risk", (L.OUTAGE,),
          {**_OUTAGE_ENVELOPE, "as_of_utc": O.CONTEXT, "model": O.CONTEXT, "note": O.CONTEXT, "n_units_total": O.CONTEXT,
           "n_units_returned": O.CONTEXT, "units": O.DERIVED},
          "Per-unit Elia risk scores from the historical snapshot"),
    Route("GET", "/outage-risk/robustness", "outage_risk", (L.OUTAGE,),
          {**_OUTAGE_ENVELOPE, "protocol": O.CONTEXT, "primary_rolling_windows": O.DERIVED, "windows": O.DERIVED,
           "by_unit_type_pooled": O.DERIVED, "strict_folds": O.DERIVED, "grid_summary": O.DERIVED,
           "post_hoc_checks": O.DERIVED, "grid_cells": O.DERIVED},
          "Rolling-window, unit-type, ablation and sensitivity results for the Elia model"),
    Route("GET", "/lineage/runs", "lineage", (L.SYSTEM,),
          {**_LINEAGE_ENVELOPE, "n_runs": O.CONTEXT, "runs": O.CONTEXT}, "Catalogue of recorded runs"),
    Route("GET", "/lineage/runs/{run_id}", "lineage", (L.SYSTEM,),
          {**_LINEAGE_ENVELOPE, "run": O.CONTEXT, "claims_register_available": O.STATUS, "claims": O.CONTEXT,
           "claims_by_status": O.CONTEXT},
          "One run with the register claims that cite it"),
    Route("GET", "/lineage/claims", "lineage", (L.SYSTEM,),
          {**_LINEAGE_ENVELOPE, "n_claims": O.CONTEXT, "n_returned": O.CONTEXT, "by_status": O.CONTEXT, "claims": O.CONTEXT},
          "The claims register, read only"),
    Route("GET", "/virtual-sensors/unit2-tey", "lineage", (L.PLANT,),
          {**_LINEAGE_ENVELOPE, "readiness": O.STATUS, "estimate_available": O.STATUS, "reason": O.CONTEXT,
           "protocol": O.CONTEXT, "design": O.CONTEXT, "candidates": O.DERIVED, "baselines": O.DERIVED,
           "paper_style_comparison": O.DERIVED, "paper_style_comparison.design": O.CONTEXT,
           "paper_style_comparison.paper_reference": O.CONTEXT, "envelope": O.DERIVED, "limits": O.CONTEXT},
          "Result of the Unit 2 turbine-energy-yield estimate card; no live estimate"),
    Route("GET", "/virtual-sensors/unit1", "lineage", (L.PLANT,),
          {**_LINEAGE_ENVELOPE, "estimate_available": O.STATUS, "reason": O.CONTEXT, "scope": O.CONTEXT, "protocol": O.CONTEXT,
           "design": O.CONTEXT, "sensors": O.DERIVED, "sensors.sensor": O.CONTEXT, "sensors.title": O.CONTEXT,
           "sensors.target": O.CONTEXT, "sensors.unit": O.CONTEXT, "sensors.n_fit": O.CONTEXT, "sensors.n_calibration": O.CONTEXT,
           "sensors.n_test": O.CONTEXT, "sensors.regime_cuts": O.CONTEXT, "sensors.readiness": O.STATUS,
           "sensors.n_candidates": O.CONTEXT, "summary": O.DERIVED, "limits": O.CONTEXT},
          "Result of the Unit 1 exploratory virtual-sensor card, readiness per sensor; no live estimate"),
    Route("GET", "/contract/origins", "contract", (L.SYSTEM,),
          {"status": O.STATUS, "origins": O.CONTEXT, "lanes": O.CONTEXT, "readiness_values": O.CONTEXT},
          "Meaning of each origin and lane"),
    Route("GET", "/contract/routes", "contract", (L.SYSTEM,),
          {"status": O.STATUS, "n_routes": O.CONTEXT, "routes": O.CONTEXT, "lane_keys": O.CONTEXT, "known_gaps": O.CONTEXT},
          "Every route with the origin of each field, the lane keys, and the known gaps"),
    Route("GET", "/contract/banner", "contract", (L.SYSTEM,), {"*": O.CONTEXT}, "Replay banner text and mode"),
)


@dataclass(frozen=True)
class Gap:
    id: str
    route: str
    summary: str
    evidence: str
    decision_needed: str


def known_gaps(keys: Optional[Dict[str, lane_keys.LaneKey]] = None) -> Tuple[Gap, ...]:
    """Gaps that exist right now. LANE-01 (decisions of a model domain have no lane key of their own, so they are
    not stored) disappears when every domain in config/lane_keys.json has an equipment id."""
    keys = lane_keys.load() if keys is None else keys
    missing = [k.domain for k in keys.values() if not k.configured]
    if not missing:
        return ()
    return (Gap("LANE-01", "/decision",
                "Decisions of " + ", ".join(missing) + " are not stored: the domain has no equipment id in config/lane_keys.json.",
                "Before the lane keys, every decision was stored under the 600 MW key (source 1, equipment 3), which could put "
                "events of another lane in the plant lane. Storing them there again is refused; storing nothing is the fail-closed state.",
                "Create the equipment row for the domain and record its id in config/lane_keys.json."),)


def route_lookup() -> Dict[Tuple[str, str], Route]:
    return {(r.method, r.path): r for r in ROUTES}


def _template_regex(path: str) -> "re.Pattern[str]":
    return re.compile("^" + re.sub(r"\{[^/}]+\}", "[^/]+", re.escape(path).replace(r"\{", "{").replace(r"\}", "}")) + "$")


_PATTERNS = [(r, _template_regex(r.path)) for r in ROUTES]


def match_route(method: str, path: str) -> Optional[Route]:
    method = "GET" if method == "HEAD" else method
    for route, pattern in _PATTERNS:
        if route.method == method and pattern.match(path):
            return route
    return None


def origin_of(route: Route, field: str) -> Optional[Origin]:
    """Origin of a (dotted) response field: the longest registered prefix, else the route's '*'."""
    parts = field.split(".")
    for n in range(len(parts), 0, -1):
        hit = route.fields.get(".".join(parts[:n]))
        if hit is not None:
            return hit
    return route.fields.get("*")


def lane_violations(routes: Iterable[Route] = ROUTES, keys: Optional[Dict[str, lane_keys.LaneKey]] = None) -> List[Tuple[str, str]]:
    """(route path, reason) for each record a route stores that cannot be filed under the right lane key: a model
    domain with no entry in config/lane_keys.json, a domain whose lane the route does not serve, or a domain that
    has no equipment id yet. The config itself forbids two domains sharing a source."""
    keys = lane_keys.load() if keys is None else keys
    found = []
    for route in routes:
        for write in route.writes:
            key = keys.get(write.domain)
            if key is None:
                found.append((route.path, f"unknown model domain {write.domain}"))
            elif Lane(key.lane) not in route.lanes:
                found.append((route.path, f"{write.domain} belongs to the {key.lane} lane, which the route does not serve"))
            elif not key.configured:
                found.append((route.path, f"{write.domain} has no equipment_id in config/lane_keys.json"))
    return found


# --------------------------------------------------------------------------
# stamp for new endpoints
# --------------------------------------------------------------------------

def validate_stamp(stamp: dict) -> List[str]:
    """Problems with a ``contract`` block; empty when it satisfies the rules of its origin."""
    problems: List[str] = []
    try:
        origin = Origin(stamp.get("value_origin"))
    except ValueError:
        return [f"unknown value_origin {stamp.get('value_origin')!r}"]
    try:
        Lane(stamp.get("lane"))
    except ValueError:
        problems.append(f"unknown lane {stamp.get('lane')!r}")
    if stamp.get("mode") != MODE:
        problems.append(f"mode must be {MODE}")
    if stamp.get("control_path") is not False:
        problems.append("control_path must be false")
    if origin is Origin.MEASURED:
        for key in ("source_id", "unit_id", "time_basis"):
            if not stamp.get(key):
                problems.append(f"MEASURED needs {key}")
        if "quality" not in stamp:
            problems.append("MEASURED needs quality")
    if origin is Origin.DERIVED:
        if not stamp.get("run_id"):
            problems.append("DERIVED needs run_id")
        if not stamp.get("lineage"):
            problems.append("DERIVED needs lineage")
        if stamp.get("readiness") is not None and stamp["readiness"] not in READINESS:
            problems.append(f"readiness must be one of {READINESS}")
    return problems


def stamp(origin: Origin, lane: Lane, *, time_basis: Optional[str] = None, run_id: Optional[str] = None,
          source_id: Optional[str] = None, unit_id: Optional[str] = None, quality: Optional[Iterable[str]] = None,
          lineage: Optional[dict] = None, readiness: Optional[str] = None) -> dict:
    """Standard ``contract`` block. Raises ValueError when the origin's rules are not met."""
    block = {"mode": MODE, "value_origin": Origin(origin).value, "lane": Lane(lane).value, "source_id": source_id,
             "unit_id": unit_id, "run_id": run_id, "time_basis": time_basis, "quality": list(quality or []),
             "lineage": lineage or {}, "control_path": False}
    if readiness is not None:
        block["readiness"] = readiness
    problems = validate_stamp(block)
    if problems:
        raise ValueError("; ".join(problems))
    return block


# --------------------------------------------------------------------------
# headers and write guard
# --------------------------------------------------------------------------

def contract_headers(route: Optional[Route]) -> Dict[str, str]:
    headers = {"X-Data-Mode": MODE, "X-Control-Path": "none"}
    if route is not None:
        headers["X-Lane"] = ",".join(sorted({lane.value for lane in route.lanes}))
        headers["X-Value-Origin"] = ",".join(sorted({o.value for o in route.fields.values()}))
    return headers


class ContractMiddleware(BaseHTTPMiddleware):
    """Adds the contract headers to every reply and refuses an unregistered write route."""

    async def dispatch(self, request: Request, call_next):
        route = match_route(request.method, request.url.path)
        if request.method not in SAFE_METHODS and route is None:
            return JSONResponse(
                status_code=405, headers=contract_headers(None),
                content={"detail": "This API has no write or command path. A route that changes anything must be "
                                   "registered in scripts/api/contract.py and reviewed first."})
        response = await call_next(request)
        for key, value in contract_headers(route).items():
            response.headers[key] = value
        return response


# --------------------------------------------------------------------------
# endpoints
# --------------------------------------------------------------------------

router = APIRouter(prefix="/contract", tags=["contract (read-only)"])


def _describe(route: Route) -> dict:
    return {"method": route.method, "path": route.path, "module": route.module,
            "lanes": [lane.value for lane in route.lanes], "summary": route.summary,
            "fields": {name: origin.value for name, origin in route.fields.items()},
            "writes": [{"table": w.table, "model_domain": w.domain} for w in route.writes]}


@router.get("/origins")
def contract_origins() -> dict:
    """What MEASURED, DERIVED, CONTEXT and STATUS mean here, and the lanes."""
    return {"status": "success",
            "origins": {o.value: rule for o, rule in ORIGIN_RULES.items()},
            "lanes": {Lane.PLANT.value: "600 MW and gas-turbine plant signals and what is derived from them",
                      Lane.OUTAGE.value: "fleet forced-outage events and risk models (Elia, CEA, Elexon)",
                      Lane.SECURITY.value: "reserved for security data and anomaly or attack models; no route uses it now",
                      Lane.SYSTEM.value: "catalogues and health, no process data"},
            "readiness_values": list(READINESS)}


@router.get("/routes")
def contract_routes() -> dict:
    """Every route with the origin of each response field, what it stores, the lane keys, and the known gaps."""
    keys = lane_keys.load()
    return {"status": "success", "n_routes": len(ROUTES), "routes": [_describe(r) for r in ROUTES],
            "lane_keys": [{"model_domain": k.domain, "lane": k.lane, "source_id": k.source_id,
                           "equipment_id": k.equipment_id, "configured": k.configured} for k in keys.values()],
            "known_gaps": [g.__dict__ for g in known_gaps(keys)]}


@router.get("/banner")
def contract_banner() -> dict:
    return dict(REPLAY_BANNER)


def install_contract(app: FastAPI) -> None:
    """Add the headers and write guard, and mount the contract, lineage and sensor routes."""
    from scripts.api.lineage import router as lineage_router, sensor_router

    app.add_middleware(ContractMiddleware)
    for r in (router, lineage_router, sensor_router):
        app.include_router(r)
