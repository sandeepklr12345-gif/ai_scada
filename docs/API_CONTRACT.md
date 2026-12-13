# API data contract (read-only), 2026-11-19

Backend only. Nothing under `frontend/` changed, and no existing response body lost or changed a field. Since 2026-11-24 the six 600 MW routes also carry the `contract` block (section "The 600 MW routes" below). The contract is in `scripts/api/contract.py`; lineage and the sensor card are in `scripts/api/lineage.py`; both are installed by two lines at the end of `scripts/api/main.py`. Committed on branch `backend/elia-outage-risk` on 2026-11-22; not pushed.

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

3. **No command path.** Every reply carries `X-Data-Mode: HISTORICAL_REPLAY` and `X-Control-Path: none`, and registered routes carry `X-Lane` and `X-Value-Origin`. A POST, PUT, PATCH or DELETE to any path that is not in the registry is refused with 405 before it reaches a handler, so a new write route cannot appear without being registered. The registered POST routes are `/forecast` and `/decision` (they compute from supplied features; `/decision` stores a review record in `alarms_events`, under its model domain's lane key, never a command) and, since 2026-11-27, `/decision/reviews`: a signed-in operator's answer to one stored decision event (Acknowledge for LEVEL_3; Approve or Reject for LEVEL_2; Override with a note at either level), kept once per event in a local SQLite review log outside the repository, never in PostgreSQL. It uses the operator accounts of `scripts/simulator/access.py`, reaches no plant, controller or model, and changes no stored decision (`scripts/api/reviews.py`, tests in `test_reviews.py`). Tests also fail if `main.py` uses any route decorator other than `get` or `post`, if a field or path contains a control word (command, setpoint, override, shutdown, trip and similar), or if the API modules import a database, network or subprocess library, call a file-writing function, or open a file in a write mode. `GET /contract/banner` returns the "Historical replay" text and `live_plant_connection: false`.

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
| `GET /system/status` | system | Built 2026-11-25 (`scripts/api/system_status.py`). `database.state`: `ONLINE` when one read of the newest 600 MW power row returns, `NOT_ANSWERING` when it raises (the error's class name only, never its message). `feed.state`: `UPDATING` when a new row was noticed in the last 180 s, `IDLE` after 180 s without one, `WATCHING` before that, `UNKNOWN` without the database. It is **not a test of the MQTT broker**, which the API never contacts. Each call is one database read. The watch is in memory, starts again on a restart, and starts again when a row is first seen after more than 60 s without a call |
| `GET /lineage/runs` (`limit`, `area`) | system | Every recorded run, newest first: report file (relative), code commit, module hash, settings hash, data hash, number of register claims citing it |
| `GET /lineage/runs/{run_id}` | system | One run and the register rows that cite it. The id must match `YYYYMMDDTHHMMSSZ-xxxxxxxx`; it is only looked up in the catalogue and never used as a path |
| `GET /lineage/claims` (`status`, `limit`) | system | The claims register, read only |
| `GET /virtual-sensors/unit2-tey` | plant_signals | The Unit 2 TEY card: six candidates with accuracy, interval coverage, `NOT_READY` share and mean residual by period; baselines; the paper-style comparison; envelope; limits. `readiness` is `READY` only if a candidate passed both declared criteria, otherwise `NOT_READY` (today: `NOT_READY`, no candidate passes). `estimate_available` is always `false`: the endpoint reports the card and computes no estimate |
| `GET /virtual-sensors/unit1` | plant_signals | The Unit 1 (600 MW) sensor card, built 2026-11-24 as B3: three exploratory sensors, each with its own `readiness`, six candidates (accuracy against the best single-tag line with a 95% interval in each half of the test block, interval coverage, `NOT_READY` share, error inside and outside the input envelope, the two declared criteria), baselines and envelope; the run's summary; six limits. See "The Unit 1 sensor card" below. `estimate_available` is always `false` |
| `/outage-risk/*` (existing) | outage_events | Unchanged fields, plus `contract` with the run, snapshot time, code and data hashes and a quality flag if the data hash does not match the expected snapshot |

Reports are read from `reports/` and the register from `docs/claims_register.csv` (override with `AI_SCADA_REPORTS_DIR` and `AI_SCADA_CLAIMS_REGISTER`). Parsed files are cached by path, size and modification time, so an edited file is re-read.

## The 600 MW routes

Built 2026-11-24 in `scripts/api/plant_contract.py`; each of `GET /runtime/latest`, `GET /runtime/raw`, `GET /predictions/latest`, `GET /decision/history`, `POST /forecast` and `POST /decision` returns its old body plus `contract`. No existing key changes, so the current dashboard keeps working (it reads only the keys it knew). `contract` is registered as `CONTEXT` for each route, so `X-Value-Origin` now lists `CONTEXT` for `/forecast` and `/decision` too.

| Routes | `value_origin` | What the block says |
|---|---|---|
| `/runtime/latest`, `/runtime/raw` | `MEASURED` | `source_id` (the one-week 600 MW file, historical replay), `unit_id` (Unit 1, 600 MW coal-fired), `time_basis` (the replay clock: the time the replay was started plus the stored week's offsets, not a plant clock; the source file's own label has no year or time zone), `quality`: `REPLAYED_NOT_LIVE`, `REPLAY_CLOCK_NOT_PLANT_CLOCK`, plus `NO_DATA` when nothing is stored or the snapshot is unavailable, and `SOURCE_QUALITY_<flag>` when a stored value's own quality is not `GOOD` |
| `/predictions/latest`, `POST /forecast` | `DERIVED` | `run_id` of the evaluation of the frozen forecast models (`reports/forecasting/unit1_forecast_eval.json`) and a `lineage` block: the evaluation's date and data hash, the model card, the SHA-256 of the three `_final.joblib` files, the feature manifest and the model metadata, and the mean skill over the evaluation folds against holding the last value, per horizon. `quality`: `TRAINED_AND_EVALUATED_ON_ONE_WEEK`, and `SKILL_VS_PERSISTENCE_NOT_POSITIVE_<horizon>` for each horizon where that skill is zero or below (today all three: -1.2%, -7.3%, -23.6%), `SKILL_VS_PERSISTENCE_UNKNOWN_<horizon>` if the report lacks it, `NO_STORED_PREDICTIONS` when the list is empty |
| `/decision/history`, `POST /decision` | `DERIVED` | The same run and lineage (it is the evaluation of the forecasts that feed the rules), plus `rule_engine_file`, `rule_engine_sha256` and `rules_evaluation_run: null` (the rules themselves have no recorded evaluation run), and `inputs` (forecasts and the bundled power residual check). `quality` adds `ANOMALY_STATE_UNAVAILABLE` or `ANOMALY_STATE_INSUFFICIENT_HISTORY` when the reply's state says no detector signal exists, `DECISION_EVENT_NOT_STORED` if a review event could not be saved, and `NO_STORED_EVENTS` for an empty history |

**The run is the evaluation, not the producer.** A forecast is computed by the frozen models when asked; the recorded run behind it is the evaluation that measured how good those models are, and `lineage.run_role` says so. The decision rules have no run of their own.

**Fail closed.** A DERIVED reply needs that report. If it is missing, unreadable or has no run id, the route answers 500 with a message that names no path, the same rule as the outage routes. `POST /decision` builds its block *before* it stores anything, so a refused decision leaves no record. The dashboard would show an API error rather than an unlabelled forecast.

**Hashes** are of the bytes on disk, cached by file identity (path, modified time, size), so an edited file is re-hashed. `rule_engine_sha256` covers a text file: with `core.autocrlf=true` on Windows it differs from the same file checked out with LF line endings. The model files are binary and do not.

**Cost.** About 7 microseconds per measured reply and 0.7 to 1.2 ms per derived reply on this machine (file stats; the dashboard polls about six routes a second), and 0.5 to 2 KB of JSON each.

What the tests cover (`scripts/api/test_plant_contract.py`): the three stamp functions, the flags, the 500 on a missing, malformed or run-less report with no path in the message, that edits to the report and model files are followed, and the six real route functions of `main.py`, cut out and run against fakes, each returning exactly its old keys plus `contract`; and that a refused `POST /decision` stores nothing. The whole app was also run once with a fake storage object and the real frozen models: all six routes answered 200 with valid blocks, the skill figures matched the model card, a removed route (`POST /anomaly`) answered 405. The database itself was not used.

## The series route (B2)

`GET /runtime/series?tag=power&last=120`, built 2026-11-24 (`scripts/api/series.py`, two read methods on `PostgreSQLStorage`, the route in `main.py`). It feeds the trend view of the plan: the measured value, the forecast that was made for that moment, and the signed residual. Plant-signals lane, GET only, no new write path. The route is registered, so it appears in `/contract/routes` (the 19th route; B3 made it 20) and the guard refuses any write to it with 405.

**Parameters.** `tag` is `power` only: the replay stores one measured tag (parameter 1, the generator power output in MW); the other 71 raw tags exist only in the latest snapshot (`/runtime/raw`), so they have no history to serve. An unknown tag is 422 and the message lists the known ones. `last` is a whole number from 1 to 720 (default 120, four hours at two-minute steps); anything else is 422.

**Reply.** Keys `status`, `tag`, `unit`, `horizons_minutes` (`[2, 10, 30]`), `points`, `window` and `contract`. A point, oldest first:

| Field | Origin | Meaning |
|---|---|---|
| `measurement_id`, `timestamp` | `CONTEXT` | Row id and replay-clock time of the stored measurement |
| `measured` | `MEASURED` | The stored value (MW) at that time |
| `quality_status` | `STATUS` | The stored value's own flag |
| `forecast_2min`, `forecast_10min`, `forecast_30min` | `DERIVED` | The forecast that was **issued that many minutes earlier** in the same replay, so it is the forecast *for* this time; `null` when none is stored (the first steps of a replay, or a lost message) |
| `residual_2min`, `residual_10min`, `residual_30min` | `DERIVED` | `measured` minus the forecast above (signed); `null` when the forecast is |

`window` (`CONTEXT`) holds `requested_last`, `n_points`, `first_timestamp`, `last_timestamp` and `earlier_rows_left_out`. Fields not listed in the registry default to `DERIVED`, the stricter label.

**One block for a mixed reply.** `contract` is the `DERIVED` block of the forecasts (so the run, lineage and skill flags are as for `/predictions/latest`, and the same fail-closed 500 applies when the evaluation report cannot be found). The measured column is described by a full `MEASURED` block under `contract.lineage.measured_values` (source, unit, replay time basis, quality), and `contract.lineage.pairing` states the pairing rule in words. Series flags in `quality`: `WINDOW_CUT_AT_REPLAY_RESTART` and `FORECAST_UNPAIRED_FOR_SOME_POINTS`, plus `NO_DATA` and `NO_STORED_PREDICTIONS` for an empty or forecast-free reply. The hold-last-value baseline is the measured value one horizon earlier, i.e. the `measured` column shifted, so it is not sent again; the flags `SKILL_VS_PERSISTENCE_NOT_POSITIVE_<H>` say why it matters.

**Only the newest replay.** Replay timestamps are the time the replay was started plus the stored week's offsets, so two replays started within eight days overlap on the clock and cannot be ordered by timestamp. Rows are therefore taken by insertion order (`measurement_id`), and the series stops at the last restart: a step back in time, a repeat, or a jump of more than an hour. Older rows are counted in `earlier_rows_left_out` and flagged. Forecasts are matched by exact timestamp and horizon, so a forecast of an older replay can never be paired with a measurement of the newer one. A lost message (a four-minute step) is not a restart: the point stays and its short-horizon forecast is `null`.

**Reads.** Two statements, one table each, never joined: the newest `last` rows of `measurements` under the 600 MW lane key (`config/lane_keys.json`, read through `lane_keys.key_for`, so the route reads whatever key the domain has and refuses a domain that is not in the plant lane or has no equipment id), then the newest `3 * (rows + 15)` rows of `ai_predictions` issued from 30 minutes before the first point to the last. The SQL-scan test still passes (no statement touches two lane tables or uses UNION).

**Cost.** On this machine, building the reply from an in-memory fake (no database): about 2.6 ms and 37 KB of JSON for the default 120 points, about 10 ms and 221 KB for 720 (0.3 KB a point). The database time is not included.

**Known limits.**
- A replay restarted so that its first timestamp lands within an hour after the previous replay's last timestamp looks like one more step and is not cut. The subscriber records no run id that would settle it.
- The time axis is the replay clock, not a plant clock (the block says so).
- The two SQL statements were tested against a fake connection (parameters, ordering, single table, connection closed on error). **None was run against PostgreSQL**, because that needs the owner's database password, which this work does not use.
- Only power has a history. Other cards of the screen stay empty until the replay subscriber stores more tags.

What the tests cover (`scripts/api/test_series.py`, 40 tests): the pairing and the residual sign, forecasts issued before the window, the start of a replay, a repeated forecast (the later one wins), the three kinds of restart and the lost message, forecasts of an older overlapping replay never paired, the inputs, an empty database, the lane key (other key, other lane, no equipment id), that the series reads what the two subscribers write (parsed from their source), the two storage methods against a fake connection, the route function of `main.py` cut out and run against the fake (keys, defaults, 422, 500, JSON without NaN), and the registry entry with an origin for every field. Six deliberate bugs put into the module (residual sign flipped, the horizon shift dropped, the restart cut removed, the jump rule dropped, the forecast window no longer reaching back one horizon, the later-forecast rule reversed) were each caught by the suite before the module was put back. The real app was also run with a test client and a fake storage: headers `x-lane: plant_signals` and `x-value-origin: CONTEXT,DERIVED,MEASURED,STATUS`, 422 for bad inputs, 405 for POST, PUT, PATCH and DELETE.

## The forecast scores route

`GET /runtime/forecast-scores?last=720`, built 2026-11-30 (`scripts/api/forecast_scores.py`, the route in `main.py`). It checks the stored forecasts against the power measured later. It reads the same window as the series route and adds no query of its own: the same two reads, newest replay only, plant-signals lane, GET only, no write path. The route is registered, so it appears in `/contract/routes`.

**Parameter.** `last` is a whole number from 1 to 720, with a default of 720 (one day at two-minute steps). Anything else gives 422.

**What is scored.** For each horizon `h` of 2, 10 and 30 minutes, a moment `t` of the window counts only when two values are both stored:

- the forecast for `t`, which was issued at `t - h`;
- the power measured at `t - h`, which is the persistence value.

So the forecast and persistence are always scored on the same moments, against the power measured at `t`. Because the window stops at the last replay restart, persistence never reaches into an older replay.

**Reply.** The keys are `status`, `tag`, `unit`, `min_pairs` (30), `scores`, `window`, `reading` and `contract`. There is one score per horizon:

| Field | Origin | Meaning |
|---|---|---|
| `horizon_minutes`, `n_pairs` | `CONTEXT` | The horizon and the number of moments scored |
| `forecast`, `persistence` | `DERIVED` | `mae`, `rmse` and `bias` in MW; `bias` is the mean of measured minus predicted. `null` below `min_pairs` |
| `rmse_skill` | `DERIVED` | `1 - RMSE_forecast / RMSE_persistence`, where above 0 means the forecast is closer. `null` below `min_pairs` or when persistence is exact |
| `comparison` | `DERIVED` | `LOWER_RMSE_THAN_PERSISTENCE`, `NOT_LOWER_RMSE_THAN_PERSISTENCE` or `TOO_FEW_PAIRS` |

**Contract block.** `contract` is the series block, so the run, lineage and measured block are the same as for `/runtime/series`. Its `quality` adds one flag for each horizon that falls short:

- `STORED_FORECASTS_NOT_BETTER_THAN_PERSISTENCE_<H>MIN` when the forecast did not beat persistence;
- `TOO_FEW_SCORED_PAIRS_<H>MIN` when there were too few moments to compare.

**What it is not.** It is a descriptive check over one window of replayed history. It is not a declared test with a pass mark, and `reading` says so in the reply:

- the replay is the stored week of the real unit, so it is not new data the models have never seen;
- consecutive moments overlap, so they are not independent;
- a window holds at most 720 moments.

The offline result in the model card still stands: on the temporal-robustness folds the frozen models did not beat persistence.

## The Unit 1 sensor card (B3)

`GET /virtual-sensors/unit1`, built 2026-11-24 in `scripts/api/lineage.py` beside the Unit 2 route. It reports the declared test of three exploratory virtual sensors on the 600 MW unit (run `20261123T202000Z-82eae56d`, claims U1-02 to U1-04). It reads `reports/virtual_sensors/unit1_sensor_card.json`, computes nothing, writes nothing, and serves **no live estimate** (`estimate_available` is always `false`).

**Reply.** `status`, `contract`, `estimate_available`, `reason`, `scope`, `protocol` (file, SHA-256, declared time, and the note that this is a declared protocol, not a registered pre-registration), `design` (rows, the index ranges of the fit, calibration and test blocks and the two test halves, and the two-hour gap), `sensors`, `summary` (the report's own lists: candidates, passes, accuracy only, interval only, neither) and `limits`. Each entry of `sensors`: `sensor`, `title`, `target`, `unit`, block sizes, `regime_cuts`, `readiness`, `n_candidates`, `passing` (for example `["H2/ridge"]`), `candidates`, `baselines` and `envelope` per tier. A candidate holds its tier, model and inputs, `rmse`, `mae`, `r2` and `bias` on the test block (in the target's unit), `ratio_vs_b1` and `interval_coverage` for the test block and each half (point and 95% interval), the share of test rows outside the input envelope (`not_ready_share`), the error inside and outside it, and the two criteria `S1_accuracy` and `S2_interval` and `passes`.

**Readiness is per sensor, not one value for the card.** A sensor is `READY` only if one of its candidates passed both declared criteria (accuracy: upper 95% bound of the error ratio to the best single-tag line below 1 in both halves; interval: coverage of the 90% interval in 85 to 95%), the same rule as the Unit 2 route; otherwise `NOT_READY`. Today: power `NOT_READY` (0 of 6), oxygen `NOT_READY` (0 of 6), air preheater `READY` (1 of 6: tier H2, ridge). Because the three sensors differ, the `contract` block carries no `readiness` key. The `READY` of the air preheater is the declared rule applied as written; it is not a recommendation: eighteen candidates were tried with no correction for multiplicity, the pass uses other tags of the same preheater, one week is all there is, and 18% of the test rows lie outside the input envelope and would get no estimate. The block says so in `quality` (`ONE_WEEK_OF_DATA`, `EXPLORATORY_NO_MULTIPLICITY_CORRECTION`, `NO_YEAR_OR_TIME_ZONE_IN_SOURCE`, `SOME_TEST_ROWS_OUTSIDE_INPUT_ENVELOPE`, and `PASS_IS_A_CONSISTENCY_CHECK_NOT_INDEPENDENT_EVIDENCE` when something passes, `NO_CANDIDATE_PASSES` when nothing does) and in `limits`.

**Contract.** `DERIVED`, plant lane, run id from the report, `lineage` with the report file, protocol file and SHA-256, code commit and module hash, workbook file and SHA-256, and `register_claims` (`U1-02`, `U1-03`, `U1-04`: the claims the card and its limits rest on; `/lineage/runs/{run_id}` cites only U1-02 and U1-04, because U1-03 was found after the run and has no run id). Fields: `sensors` and `summary` `DERIVED`, `sensors.readiness` and `estimate_available` `STATUS`, the rest `CONTEXT`; nothing is `MEASURED`.

**Units.** The report has no units. The three target units (MW, %, °C) are a small table in the route (`UNIT1_TARGET_UNITS`), and a test checks it against the tag units in `reports/data_audit/unit1_audit.json`.

**Failure.** 404 with the command that regenerates the card if the report is missing; 500, with no path in the message, if it cannot be read or lacks a field (a missing run id included). Nothing partial is returned.

**One post hoc limit is stated.** The last of the six `limits` says that in roughly the last ten hours of the week the feedwater and reheat flows stop tracking generator power (claim U1-03). It is not in the report; the register records it as found after the results were seen, with the cause unknown. It is a fixed text in the route, so it must change if the claim does.

**Cost.** About 25 KB of JSON. Through the real app with a test client: 63 ms for the first call (it parses the 121 KB report) and 17 ms for the next, which uses the parse cache.

What the tests cover (`scripts/api/test_unit1_card_route.py`, 21 tests, and the generic route tests in `test_api_contract.py`): the exact keys, headers and a valid block; readiness per sensor, including a sensor with several passing candidates; that every number is taken from the right part of a fixture whose numbers differ per candidate and per part; the quality flags and the reason with and without a pass; an edited report followed; 404, 500 for five kinds of damage and unreadable JSON; no write method; the registry; the units against the audit; and the real report. Seven deliberate bugs put into the route (readiness rule, wrong metric part, wrong envelope part, estimate flag, flag condition swapped, wrong unit, error handling removed) were each caught.

## Structured decision fields (B4)

Built 2026-11-24 in `scripts/api/decision_events.py`. Each event of `GET /decision/history` gains one key, `decision`, with `level` (`LEVEL_2` or `LEVEL_3`; `LEVEL_1` is never stored), `action` (for example `APPROVAL_REQUIRED`) and `reason`, so a screen does not have to cut them out of the stored text. Every other key of an event is unchanged, `description` included, so the current dashboard keeps working. The response gains no new top-level key.

**Where the values come from.** The stored event has no columns for them (the table is fixed and no migration was made), so they are read once, here, from what is stored: `level` from the alarm code (`DSS_LEVEL_2`), `action` and `reason` from the description. The text is read with one pattern, `DSS decision: <level>; action=<action>; reason=<reason>; anomaly_score=`; the reason ends at the first `; anomaly_score=`, as it always did on the screen (the engine's reasons never contain that), and a `;` or a line break inside the reason is kept. If the alarm code and the text name different levels the record is inconsistent and all three fields are `null` rather than a guess; a field that cannot be read is `null`, never filled in.

**Flag.** `contract.quality` gains `SOME_EVENTS_NOT_PARSED` when any listed event has a `null` field, so a hand-written or damaged event is visible to the screen instead of showing blank.

**New events no longer store the removed models' fields.** `persist_dss_decision_event` used to write `...; anomaly_score=...; predicted_attack_mechanism=...; classifier_score=...`. The last two come from the attack classifier that was removed with HAI; for a 600 MW decision they were always `None` (from the code path: no classifier output is ever passed in; the stored rows were not looked at, because no database was used). New events end after `anomaly_score=`, so the two patterns of the unchanged screen read them exactly as before (tested). Events stored before this change keep their old text: they are read by the same pattern, and nothing was rewritten in the database. Dropping `classifier_score` goes one step beyond the spec's wording (which named only `predicted_attack_mechanism`); it is the same removed model, and nothing reads it.

**Not changed.** The `POST /decision` reply still has `predicted_attack_mechanism` and `classifier_score` (always `null`) inside `decision`: removing keys from a reply would break the additive rule of B1, and the dashboard does not read that reply. `scripts/decision_support/decision_engine.py` is untouched (its hash is in the lineage block). The MQTT decision subscriber only prints these values and stores nothing.

What the tests cover (`scripts/api/test_decision_fields.py`, 31 tests): 17 stored shapes through the reader (current, pre-change, `LEVEL_3`, a `;` and a line break in the reason, an empty reason, no usable code, an unknown code, free text, `None`, cut short, code and text disagreeing); the flag; that a new event stores nothing of the classifier even when it is set; that the screen's two patterns read a new event as they read an old one; that what the real rule engine decides (every state, with and without a persistent count) is read back from what is stored; every event keeping its old keys and text; the route with its flag and with no events; the extra flags of the contract block; and the registry. Ten deliberate bugs put into the three changed modules were each caught. The real app was run with an in-memory store: `POST /decision` stored the new text, and `GET /decision/history` returned it and an old-format event, both with `decision` filled in.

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
- The six 600 MW routes keep every existing key and gain one, `contract` (section below). `GET /runtime/series` is a seventh, new route (B2), not a change to one of them. Their field origins come from the registry and the headers as before.
- Nested fields of the two POST replies are mapped by prefix (`decision.decision_event_id` is `CONTEXT`, the rest of `decision` is `DERIVED`) and checked only at the top level.
- It is a contract for the API, not a security control. The guard is a middleware in the same process; a firewall or a read-only database role is still the real barrier.

## Adding or changing a route

Add it to `ROUTES` in `scripts/api/contract.py` with its lanes, the origin of each field and any `Write` it makes, then run the tests. They name what is missing.

```
python -X utf8 -m pytest scripts/api -q
```
