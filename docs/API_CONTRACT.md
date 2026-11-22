# API data contract (read-only), 2026-11-19

Backend only. Nothing under `frontend/` changed, and no existing response body lost or changed a field. The contract is in `scripts/api/contract.py`; lineage and the sensor card are in `scripts/api/lineage.py`; both are installed by two lines at the end of `scripts/api/main.py`. Committed on branch `backend/elia-outage-risk` on 2026-11-22; not pushed.

## What it guarantees

1. **Every value has an origin.** Each response field of each route is registered as one of four origins (`GET /contract/origins`):

   | Origin | Meaning | Never |
   |---|---|---|
   | `MEASURED` | A value read from a plant signal. Here it is replayed from stored files, never live | the output of a model |
   | `DERIVED` | Computed by a model or rule: forecast, estimate, risk score, decision. Carries a `run_id` and lineage; an estimate also carries `readiness` (`READY`, `NOT_READY`, `UNAVAILABLE`) | shown as a measurement |
   | `CONTEXT` | Descriptive: identifiers, names, horizons, licences, scope | treated as a process value |
   | `STATUS` | State of the system, the data or a workflow step | treated as a process value |

   `GET /contract/routes` returns every route with the origin of each field. A test fails if a route in the code is not in the registry, if the registry names a route that does not exist, or if a route returns a top-level key with no origin.

2. **Three lanes stay apart.** Each route belongs to one or more of `plant_signals`, `outage_events`, `security` (plus `system` for catalogues). Rows are keyed by `(source_id, equipment_id)`; `config/lane_keys.json` says which key belongs to which model domain and lane, and the registry says which routes store which domain. A test fails if a route stores a domain whose lane it does not serve, or a domain with no lane key, unless the case is the current known gap (below). Another test fails if any SQL statement in the storage and reader modules touches more than one of `measurements`, `ai_predictions` and `alarms_events`, or uses `UNION` (reference tables such as `parameters` may be joined). So no query can join plant rows to outage or security rows.

3. **No command path.** Every reply carries `X-Data-Mode: HISTORICAL_REPLAY` and `X-Control-Path: none`, and registered routes carry `X-Lane` and `X-Value-Origin`. A POST, PUT, PATCH or DELETE to any path that is not in the registry is refused with 405 before it reaches a handler, so a new write route cannot appear without being registered. The only registered POST routes are `/forecast` and `/decision` (they compute from supplied features; `/decision` stores a review record in `alarms_events`, under its model domain's lane key, never a command). Tests also fail if `main.py` uses any route decorator other than `get` or `post`, if a field or path contains a control word (command, setpoint, override, shutdown, trip and similar), or if the API modules import a database, network or subprocess library, call a file-writing function, or open a file in a write mode. `GET /contract/banner` returns the "Historical replay" text and `live_plant_connection: false`.

## The `contract` block

New endpoints and the outage-risk endpoints return a standard block (`scripts.api.contract.stamp`, checked by `validate_stamp`):

```
mode HISTORICAL_REPLAY · value_origin · lane · source_id · unit_id · run_id
time_basis · quality [flags] · lineage {code commit, module hash, settings hash, data hashes, licence} · control_path false
readiness (estimates only)
```

`MEASURED` needs `source_id`, `unit_id`, `time_basis` and `quality`; `DERIVED` needs `run_id` and `lineage`. `stamp()` raises if the rules are not met, so an endpoint cannot return a derived value without the run behind it. The outage endpoints now answer 500 for a report that carries no run id, instead of serving it unlabelled.

## Endpoints added

| Route | Lane | Returns |
|---|---|---|
| `GET /contract/origins`, `/contract/routes`, `/contract/banner` | system | The vocabulary, the route registry with per-field origins and the known gaps, the replay banner |
| `GET /lineage/runs` (`limit`, `area`) | system | Every recorded run, newest first: report file (relative), code commit, module hash, settings hash, data hash, number of register claims citing it |
| `GET /lineage/runs/{run_id}` | system | One run and the register rows that cite it. The id must match `YYYYMMDDTHHMMSSZ-xxxxxxxx`; it is only looked up in the catalogue and never used as a path |
| `GET /lineage/claims` (`status`, `limit`) | system | The claims register, read only |
| `GET /virtual-sensors/unit2-tey` | plant_signals | The Unit 2 TEY card: six candidates with accuracy, interval coverage, `NOT_READY` share and mean residual by period; baselines; the paper-style comparison; envelope; limits. `readiness` is `READY` only if a candidate passed both declared criteria, otherwise `NOT_READY` (today: `NOT_READY`, no candidate passes). `estimate_available` is always `false`: the endpoint reports the card and computes no estimate |
| `/outage-risk/*` (existing) | outage_events | Unchanged fields, plus `contract` with the run, snapshot time, code and data hashes and a quality flag if the data hash does not match the expected snapshot |

Reports are read from `reports/` and the register from `docs/claims_register.csv` (override with `AI_SCADA_REPORTS_DIR` and `AI_SCADA_CLAIMS_REGISTER`). Parsed files are cached by path, size and modification time, so an edited file is re-read.

## Lane keys and LANE-01

`/decision` serves one model domain, the 600 MW plant (`600MW`). Until 2026-11-19 it stored every non-normal decision under the 600 MW key `(source 1, equipment 3)`, which let events of a second lane sit in the plant lane and mix in `/decision/history`. The fix is in place and closed. It was built for two domains, the plant and HAI security; the HAI domain, its equipment row and its routes were removed on 2026-11-22 (the `security` lane stays in the registry, reserved, and no route uses it). The per-key mechanism stays so a second domain can be added without that mistake.

**How it works now.** `config/lane_keys.json` says which `(source_id, equipment_id)` each model domain is stored under and which lane it belongs to; `scripts/api/lane_keys.py` reads and validates it (one source per lane, no two domains share a source). `persist_dss_decision_event` takes the model domain and files the event under that domain's key, and `/decision/history` queries each key separately and labels every event with its `model_domain` (optional `?model_domain=` filter; an unknown value is 422). A domain with no equipment id yet **stores nothing** and logs a warning; there is no fallback to another lane's key. The existing front-end fields are unchanged; `model_domain` is one added field on each event.

| Domain | Lane | Source | Equipment |
|---|---|---|---|
| `600MW` | plant_signals | 1 (`600MW`) | 3 (Generator, plant 1) |

**State: LANE-01 is closed.** `/contract/routes` shows no known gaps and the one lane key configured. A domain whose `equipment_id` is null would store nothing and reopen the gap, so there is never a fallback to another lane's key. The `equipment` row that was created for HAI on 2026-11-19 (id 11) is still in the owner's database; no code refers to it now.

**Events stored before the change.** When the relabel script was run (dry run and `--apply`, 2026-11-19) the plant key held 2 decision events, both with the 600 MW reason text, so nothing was moved: the old bug had not yet put any second-lane decision into the table. The script and the equipment-insert script were archived with the HAI work on 2026-11-22.

What the tests cover: the config rules; `persist` and `decision_history` are cut out of `main.py` and run against fakes (right key per domain, nothing stored when unconfigured, no fallback, unknown domain refused); `main.py` may not hard-code a key in any write and every model domain it can produce must have a lane key; the history route may not query the table directly. The two database scripts were tested against a fake cursor and run once against the owner's database on 2026-11-19 (the insert created equipment 11; the relabel found nothing to move). The test file keeps a second domain, `SECOND`, as a fixture for the one-source-per-lane and no-fallback rules; it is not a configured domain.

## What this does not do

- `scripts.api.main` used to need the GPU libraries, because the HAI engines imported cuML. Since the HAI removal it imports on the machine used here. On 2026-11-22 it was imported and called with a test client: `/health`, `/models`, `/contract/routes` and `/contract/banner` answered 200 with the contract headers, `/contract/routes` showed no known gaps and one configured lane key, `POST /anomaly` answered 405 (no such route), and `POST /decision` with a non-600 MW feature set answered 422. `POST /forecast`, `POST /decision` with a full 600 MW row and the database routes were **not** called in that check; the API tests cover them against fakes.
- The existing 600 MW routes keep their bodies unchanged. They get the origin of each field from the registry and the headers, but not the full `contract` block in the body, because that would add a key to what the dashboard receives. `/runtime/latest` already carries `source_id` and `quality_status`; neither it nor `/runtime/raw` carries a `unit_id` or a replay time basis in the body. Adding the block is one change per route; do it when the front end is ready for it.
- Nested fields of the two POST replies are mapped by prefix (`decision.decision_event_id` is `CONTEXT`, the rest of `decision` is `DERIVED`) and checked only at the top level.
- It is a contract for the API, not a security control. The guard is a middleware in the same process; a firewall or a read-only database role is still the real barrier.

## Adding or changing a route

Add it to `ROUTES` in `scripts/api/contract.py` with its lanes, the origin of each field and any `Write` it makes, then run the tests. They name what is missing.

```
python -X utf8 -m pytest scripts/api -q
```
