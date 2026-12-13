# Dashboard behavior

- **Home** opens on unit status, generator power, alarms and maintenance proposals. If machine health data is unavailable, Home flags the missing data instead of reporting that there are no proposals.
- **Controls** shows the output reading in both modes. Select **MANUAL** to reveal the output editor. Commands require a signed-in operator or instructor and affect only the simulated plant.
- **Research** shows historical replay data. Its pages load after unlock and have no plant controls.

See the [dashboard guide](../frontend/README.md) for setup and the [navigation and chart tests](../frontend/tests/dashboard.test.mjs) for automated coverage.

## Historical replay audit · 24 November 2026

The numbered sections below document the earlier replay interface and its proposed changes. File references, restrictions on writes and test coverage describe that review period. The original review used source inspection and read-only API calls with a test client. It excluded browser testing and database routes.

What was read: `frontend/src/App.tsx` (311 lines), `components/dashboard/api.ts` (235), `components/dashboard/Panels.tsx` (1,778, read in the parts named below), `api/aiScadaApi.ts` (56), `components/plant/equipment.ts`, the head of `components/plant/motion.tsx`. What was called: `/health`, `/models`, `/contract/banner`, `/contract/routes`, `/outage-risk/summary`, `/outage-risk/units`, `/outage-risk/robustness`, `/lineage/runs`, `/lineage/claims`, `/virtual-sensors/unit2-tey`. The contract itself is in `docs/API_CONTRACT.md`.

## 1. Rules the screen must keep

These come from the data contract and from the plan (table row 5: no control path, origin always visible, replay banner; section 6.6 "HMI": a 2D process page first with a trend of measured, derived and signed residual, a lineage panel on click, 3D only as an equipment locator and kept only if the pilot shows it helps, data-quality colour distinct from process-severity colour, standards cited as design references with no compliance claim).

1. **No control path.** The frontend has no POST, PUT, PATCH or DELETE today (searched `frontend/src`); it must stay that way. No button may write anything.
2. **Origin always visible.** Every number or state carries one of `MEASURED`, `DERIVED`, `CONTEXT`, `STATUS`, as text (not colour alone).
3. **Replay banner always visible.** Text from `GET /contract/banner`: "Historical replay. Values come from stored files, not from a live plant." (`live_plant_connection: false`).
4. **Lanes stay apart.** Plant values (`plant_signals`), Elia outage risk (`outage_events`) and the reserved `security` lane never share a chart, a table or a colour scale.
5. **NOT_READY is a state, not a blank.** An estimate outside its envelope or from a card with no passing candidate shows "NOT READY" and no number.

## 2. What the dashboard does today

| # | Where | What it does | Why it matters | Fix |
|---|---|---|---|---|
| F1 | `App.tsx:96`, `:166`, `:285`, `:305`; `Panels.tsx:578`, `:1273`, `:1435` | A green "LIVE / AVAILABLE" chip, "LIVE DIGITAL TWIN", "LIVE PARAMETERS", footer "LIVE VALUES APPEAR WHEN…", "AVAILABLE · LIVE", "displayed from the live API", "live forecast cards" | Every API reply carries `X-Data-Mode: HISTORICAL_REPLAY` and the banner says there is no live plant connection. The chip is hard-coded green. | C1 |
| F2 | `Panels.tsx:608-622`, `:710-716`; types in `api.ts:13-17`, `aiScadaApi.ts:19-24` | An "Attack Classifier" row reads `models.attack_classification.model` | `/models` no longer returns that key (HAI removed), so the row says "NOT REPORTED" for ever | C3 |
| F3 | `Panels.tsx:183-185`, `:235-241`, `:588-606`, `:1060-1064`, `:1241-1245` | Anomaly rows and the inspector's "AI status" reading show "UNAVAILABLE" when `anomaly_detection.supports_600mw === false` | `/models` now returns `{available: false, model: null, supports_600mw: false}`. It works, but says "unavailable" about a model that was removed, not one that is temporarily down | C3 |
| F4 | `Panels.tsx:1050-1283`, `:1335-1393` | Forecast numbers shown as bare MW values with the horizon | They are `DERIVED`, have no interval and no baseline beside them. Unit 1 forecast skill over holding the last value is not shown (claim U1-01: interval at +30 min includes zero; independent check: no variant beats persistence with an interval that excludes zero) | C6 |
| F5 | `Panels.tsx:742-786` | Decision reason is cut out of the stored text with a regular expression (`reason=…; anomaly_score=`) | The stored text still carries `anomaly_score=` and `predicted_attack_mechanism=` (`scripts/api/main.py:317-323`) from the removed models. I did not check what values a 600 MW decision puts there. Fragile if the text changes | B4 |
| F6 | `api.ts:224-226` | Polls six endpoints every second | Replay data do not change that fast; harmless but wasteful. Reads no `contract` block and ignores the `X-Data-Mode` header | C1, B1 |
| F7 | `Panels.tsx:1395-1469` | Seven chart cards read "Waiting for SCADA time series" | No route returned a time series (only the latest row), so they could never fill. B2 (built) serves one, the generator power; the replay stores no other tag, so the other cards still have nothing to draw | B2 |
| F8 | `motion.tsx:6-8` | The 3D animation uses fixed numbers (`VISUAL_ONLY_DRIVE`) | The code says they are animation multipliers, not plant readings, but nothing on screen says so | C5 |
| F9 | none | No panel for Elia outage risk, the Unit 2 sensor card, lineage runs or the claims register | The routes exist (section 3) | C7 to C9 |
| F10 | `aiScadaApi.ts` | A second API file with the old model types | Nothing imports it (only `Panels.tsx` imports `./api`); dead code | C3 |

## 3. What the backend gives the screen

| Need | Route | Origin | Notes |
|---|---|---|---|
| Replay banner | `GET /contract/banner` | CONTEXT | `mode`, `text`, `live_plant_connection`, `control_path`, `writes_to_plant` |
| Origin vocabulary and field map | `GET /contract/origins`, `/contract/routes` | CONTEXT | 20 routes, per-field origin, lane, writes |
| 600 MW latest values | `GET /runtime/latest`, `/runtime/raw` | MEASURED (replayed) | `contract` block in the body since B1 (source, unit, replay time basis, quality flags) |
| Trend: measured, forecast made for that moment, signed residual (generator power only) | `GET /runtime/series?tag=power&last=120` | MEASURED and DERIVED | Built as B2: points oldest first, newest replay only, `contract` is the DERIVED block with the measured block inside `lineage.measured_values` |
| Forecasts | `GET /predictions/latest` | DERIVED | `contract` block since B1: run id, lineage, skill against holding the last value, quality flags. Still no interval |
| Decisions | `GET /decision/history` | DERIVED | Each event has `model_domain`; `contract` block since B1; `decision: {level, action, reason}` since B4, so the screen can drop `parseDecisionDescription` (finding F5) |
| Unit 1 sensor card | `GET /virtual-sensors/unit1` | DERIVED | Built as B3. `readiness` is per sensor: power `NOT_READY`, oxygen `NOT_READY`, air preheater `READY` (1 of 18 candidates, with the caveats in `limits` and `contract.quality`); `estimate_available` is always `false` |
| Elia outage risk | `GET /outage-risk/summary`, `/units`, `/robustness` | DERIVED | Has `contract`, `run_id`, snapshot time, licence, attribution, intervals, notes |
| Unit 2 sensor card | `GET /virtual-sensors/unit2-tey` | DERIVED | `readiness` is `NOT_READY` (no candidate passes); `estimate_available` is always `false`, so there is no number to show |
| Lineage | `GET /lineage/runs`, `/lineage/runs/{run_id}`, `/lineage/claims` | CONTEXT | 16 runs, 64 claims today |

The Unit 1 sensor card has its own route since B3 (`GET /virtual-sensors/unit1`); the run is also listed under `/lineage/runs` (area `virtual_sensors`).

## 4. Backend work that comes first (backend only)

- **B1. Built 2026-11-24** (`scripts/api/plant_contract.py`, described in `docs/API_CONTRACT.md`): the `contract` block in the six 600 MW routes (`/runtime/latest`, `/runtime/raw`, `/predictions/latest`, `/decision/history`, `POST /forecast`, `POST /decision`). One added key per body; no existing key changes, so the current dashboard keeps working. Measured replies carry source, unit, the replay time basis and quality flags; derived replies carry the run id (the evaluation of the frozen forecast models), the lineage and flags, including that the models' mean skill against holding the last value is not positive at any horizon. The block holds no interval, because these models have none.
- **B2. Built 2026-11-24** (`scripts/api/series.py`, described in `docs/API_CONTRACT.md`): `GET /runtime/series?tag=power&last=120`, plant lane, GET only, registered. Each point has the measured value, the forecast issued one horizon earlier for that moment (2, 10 and 30 minutes) and the signed residual (measured minus forecast), so the plan's first view (6.6) can be drawn. Only the newest replay is returned, because replay clocks of two runs overlap; `tag` is `power` only, because the replay stores no other tag. The `contract` block is the DERIVED one with the MEASURED block inside `lineage.measured_values`. The two SQL statements were not run against PostgreSQL.
- **B3. Built 2026-11-24** (`lineage.py`, described in `docs/API_CONTRACT.md`): `GET /virtual-sensors/unit1`, plant lane, GET only, registered, like the Unit 2 route. Three sensors, each with its own `readiness` (the contract block has none, because the sensors differ), six candidates each with the two declared criteria, baselines, envelope, a summary and six limits, one of them the post hoc finding about the last ten hours of the week. No live estimate. The `READY` of the air preheater is the declared rule as written, not a recommendation (eighteen candidates tried, related tags, one week); the screen must show the limits next to it.
- **B4. Built 2026-11-24** (`scripts/api/decision_events.py`, described in `docs/API_CONTRACT.md`): each event of `/decision/history` gains `decision: {level, action, reason}`, read on the server from the stored alarm code and text (the table has no columns for them), for old and new events alike; the stored text and every other key are unchanged, so the current screen keeps working. New events no longer store `predicted_attack_mechanism` or `classifier_score` (the removed attack classifier; the second goes one step beyond this item's wording). `contract.quality` carries `SOME_EVENTS_NOT_PARSED` if an event cannot be read. Old rows were not rewritten; the `POST /decision` reply is unchanged.

## 5. Changes by screen

**C1. Banner and header.** Replace the LIVE chip, "LIVE DIGITAL TWIN", "LIVE PARAMETERS" and the footer text with the text from `/contract/banner`, fixed at the top of every view. The API chip may stay ("API: online"). The MQTT and DATABASE chips say "not exposed to the frontend" in code; show "not connected (replay)" or drop them. Accept: no string `LIVE` left in `frontend/src` except in negation ("not live").

**C2. Origin chips.** A small component `OriginChip` with the four values, text plus a distinct shape or border so it works without colour. Put it on every value in the plant overview, live parameters, inspector, forecasts, decisions and the new screens. A legend explains the four terms. Data-quality colours (quality flags, NOT READY, missing) use a different palette from process-severity colours (alarm levels), so a grey or amber badge never reads as an alarm. Accept: a reader can answer "measured or computed?" for any number on screen without leaving it.

**C3. Retire the removed models.** Delete the Attack Classifier row, the anomaly rows, the inspector's "AI status" reading, the two `anomaly_detection` and `attack_classification` types, and `aiScadaApi.ts`. Keep one honest line in AI System Status: "Anomaly detection: not offered (no 600 MW model)". Accept: no `attack_classification` or `anomaly` string left except in that line.

**C4. The 2D equipment inspector** (the first thing to build; plan 6.6). One panel per selected equipment with four blocks:

1. **Measured:** value, unit, tag name, replay time, quality status (`MEASURED`).
2. **Derived:** only what exists for that equipment. For the generator it is the three forecasts; for everything else it says "no derived value". Each derived value shows its interval or "no interval", readiness, and the run id (`DERIVED`). Nothing is invented to fill the block.
3. **Residual:** actual minus forecast at the target time, only when the API gives both values; otherwise "not available". `GET /runtime/series` gives both for the generator power (`residual_2min`, `_10min`, `_30min`, measured minus forecast).
4. **Lineage:** run id, code commit, settings and data hashes, the register claims that cite the run and their status; links to `/lineage/runs/{run_id}`.

**C5. 3D as a locator.** The 3D model only selects equipment and opens the 2D inspector. Add a legend line "Animation is illustrative, not measured" and keep values out of the 3D scene. The plan keeps the 3D view only if the pilot (section 7) shows it helps; the rule for that is in section 7.

**C6. Forecast cards.** Show the `DERIVED` chip, the horizon, and beside the forecast "last measured value held flat" (the screen already has the latest measured power), with one sentence: "Not shown to beat holding the last value (see model card)". The block gives the skill figures and the flags (`SKILL_VS_PERSISTENCE_NOT_POSITIVE_<horizon>`) to show; it holds no interval, because these models have none.

**C7. Outage-risk screen** (separate tab, never on the plant view). A fixed strip: "Elia (Belgium) fleet, historical snapshot of 2026-10-06. Not the 600 MW unit. Research only." Contents: the unit ranking from `/outage-risk/units`; the rolling-window result from `/outage-risk/robustness` (`primary_rolling_windows`) led by its interval and by the route's own verdict (`evidence_of_gain: false` with its `evidence_rule` text; delta AUC against each unit's own rate +0.012, 95% interval −0.013 to +0.045, claim E08; Brier skill +0.019, −0.027 to +0.073, claim E14); the note that the model ranks units and does not time failures (within-unit AUC 0.27 to 0.30, claim E11); `licence` and `attribution` in the footer. The `paper_reference` block is shown only as "figure in the paper", never as a result of this run.

**C8. Lineage screen.** Runs table from `/lineage/runs` (newest first), run detail, claims by status. Every `DERIVED` chip links to its run.

**C9. Sensor-card view.** Unit 2 TEY: show `NOT READY`, the reason, the six candidates with their criteria, and no estimate. The view is labelled "Unit 2 gas turbine, a different unit from the 600 MW plant". Unit 1 (B3): one block per sensor with its own readiness chip, the candidates with their criteria, the `limits` text and the `quality` flags always visible next to any `READY`, and no estimate; labelled "Unit 1, 600 MW coal-fired unit, one week of data".

**C10. Accessibility.** No meaning by colour alone; keyboard focus on the chips and the inspector; the live-region on the inspector already exists (`aria-live`).

## 6. Order of work

1. B1 (backend, done), then C1, C2, C3: cheap, and they remove the misleading text and the dead panels.
2. C4 and C6: the inspector and the forecast cards.
3. C7 to C9: the new screens.
4. The pilot task test (section 7) once C1 to C6 are in.

Checks per step: `npm run build` and `npm run lint` pass; a text search for the strings named in C1 and C3 finds none; every value on a screenshot has a chip. There are no front-end tests in the project today, so the last check is a manual checklist.

## 7. Pilot task test (a pilot, not an operator study)

**Purpose:** see whether the origin chips and the 2D inspector let a reader tell measured from computed values, and whether the 3D view adds anything. About 5 people, 4 tasks each, two conditions: **A** the 2D inspector only, **B** the 2D inspector plus the 3D locator. Each person does two tasks in each condition; the order of conditions alternates across people (3 start with A, 2 with B), and the task pairs rotate.

| Task | Question | Correct answer |
|---|---|---|
| T1 | Is the "Power output" number on screen measured or computed? | Measured (replayed value) |
| T2 | Find the 30-minute forecast. What is it compared with, and is it shown to beat that? | The last measured value held flat; not shown to beat it |
| T3 | Which run produced the Elia ranking, and how many register claims cite it? | The run id on screen and the count on the lineage screen |
| T4 | Is the Unit 2 estimate usable now? Why? | No: not ready, no candidate passes |

**Recorded per task:** correct or not, seconds to answer, a 1 to 5 confidence rating. Also asked once at the end: "Is this a live plant?" (answer: no, historical replay).

**Analysis:** counts and ranges only. With 5 people no test is run and no difference is claimed; the report says "pilot, n = 5". It cannot say anything about operators or about real plant use.

**Rule for the 3D view (my proposal, the owner's to change; write the final rule down before the first person):** the 3D locator stays only if, in condition B, no task has more wrong answers than in condition A and the median time on T1 and T2 is not longer by more than 20%; otherwise the spec drops it and the inspector is reached from a 2D equipment list. With 5 people this is a screening rule, not evidence.

**Before the first person:** write the settings (task wording, answers, orders, what is recorded) to `config/ui_pilot_protocol.json` and record its SHA-256, as for the other studies. No names or other personal data are stored; people are numbered. Whether the test runs at all, and with whom, is the owner's decision.

## 8. Not done and not verified

- When this was written the dashboard was not run or built. Update 2026-11-25: the redesign on branch `redesign/control-room` (Phase 2) builds and was run on screen, but only against a local synthetic mock of the API, never against the real API or database (Phase 4 audit, 2026-11-25: every view, both themes, both desktop sizes, no overflow or clipping, keyboard walk done; see plan 17.29); it has no automated tests and no screen-reader pass.
- No database route was called (no password was used).
- The pilot was not run and its settings file is not written. Update 2026-11-25: a settings file (`config/ui_pilot_protocol.json`, declared 2026-11-24 22:16 UTC, SHA-256 `e8aec073a559fe0bb546fb3fdd91f74c9e66d118e6b4151122a1020be4d58f12`, frontend commit `dd751e4`), a facilitator tool with tests (`scripts/ui_pilot/`) and a guide (`docs/UI_PILOT.md`) now exist; no person has taken part. The build dry-ran T1 to T4 against the real API on 2026-11-25 (answers match the key; see `docs/UI_PILOT.md`). Two things it showed were fixed in `192bd76` and recorded as protocol amendment A1 (2026-11-25T14:42:12+00:00). The header's Database and Replay feed tags were then connected to `GET /system/status` in `2db2f94`, recorded as amendment A2 (2026-11-25T14:57:52+00:00); the MQTT broker is still not observed.
- B1 to B4 were built afterwards (section 4).
- B2's two SQL statements were tested against a fake connection only; none ran against PostgreSQL. B4 was tested against fakes and an in-memory store; the stored rows of the owner's database were not looked at.
- Whether the rule that `frontend/` is off limits is lifted is the owner's decision. Update 2026-11-25: the owner opened `frontend/` for the redesign, and its seven views now read B1 to B4 (series, Unit 1 and Unit 2 sensor cards, structured decision fields) through GET routes only; that reading is tested against the mock, not the real database.
