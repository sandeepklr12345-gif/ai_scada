# AI-SCADA dashboard: product definition

Phase 0 of the redesign, 2026-11-25. Branch `redesign/control-room`. Requirements baseline: `docs/FRONTEND_SPEC.md` (findings F1 to F10, changes C1 to C10) and `docs/API_CONTRACT.md`. This file says what the product is; `SHAPE.md` says how the views are organised.

## What it is

A **read-only** dashboard for an AI and SCADA research system. It shows replayed data from a 600 MW coal-fired unit, the forecasts and rule-based decisions computed from that data, and the research results that sit beside it (Elia outage risk, virtual-sensor cards), with the run behind every computed number.

It is not a control system and has no connection to a plant. Every reply of the backend says so (`X-Data-Mode: HISTORICAL_REPLAY`, `X-Control-Path: false`) and the screen must say so on every view.

## Who reads it

1. **An operator-style reader** (the design target for density and speed). Watches for hours; must find an abnormal state in 2 seconds; needs units on every number and low eye strain.
2. **A reviewer** (paper reviewer, supervisor, team member). Needs to see where a number came from, what was tested, and what failed.

No operator study exists. "Operator" here is a design intent, not evidence. The pilot in spec section 7 (n = 5) can only screen the design; it cannot say anything about real plant use.

## Principles, in priority order

1. **Source before polish.** A reader can tell, for any number on screen and without leaving it, whether it is measured, derived, context or a status, and which layer it belongs to.
2. **Never imply more than the data supports.** No live plant, no anomaly or outage detector for the 600 MW unit, no attack classifier, no interval where the model has none, no estimate where a sensor card says NOT READY.
3. **Missing is a state.** Anything without a source reads "Not connected" (or "No data", "Not ready"). It is never blank, never zero, never a sample number.
4. **Grey by default.** Colour marks abnormal states only, on one severity scale. Data-quality states use a different palette and never read as alarms. Nothing is carried by colour alone.
5. **Dense, calm, legible.** Tabular numbers, units everywhere, no decoration, motion only for alarm arrival, state change and value update.
6. **Read-only.** GET requests only. No control that can write, in the design or in the code.

## Data layers and lanes (never mixed on one chart, table or colour scale)

| Layer or lane | What | Source | Label on screen |
|---|---|---|---|
| Layer 2, `plant_signals` | 600 MW coal unit, one stored week, replayed | `/runtime/*`, `/predictions/latest`, `/decision/history`, `/virtual-sensors/*` | LAYER 2 · 600 MW REPLAY · historical |
| Layer 1, lab node | ESP32 demonstration node | None. Planned hardware, not built, no route | LAYER 1 · LAB NODE · not plant data |
| `outage_events` | Elia (Belgium) fleet outage risk, snapshot 2026-10-06 | `/outage-risk/*` | ELIA FLEET · research only · not the 600 MW unit |
| `system` | Contract, lineage, claims | `/contract/*`, `/lineage/*` | CONTEXT |
| `security` | Reserved, empty (HAI removed) | none | not shown |

## Vocabulary

- **Origin chips:** MEASURED (a stored plant value, replayed), DERIVED (computed by a model or rule), CONTEXT (background, such as the banner or run list), STATUS (a state such as READY or NOT READY).
- **Decision levels** (from the rule engine): Level 1 automatic (never stored), Level 2 approval required, Level 3 human only (`HUMAN_ONLY`). The API's own labels are shown, not renamed.
- **Quality flags:** the strings in `contract.quality`, shown as data-quality badges with a plain-language line.

## What it will not do (non-goals)

- On the replay views: no control, approval, acknowledgement or any other write. The designed buttons for those are disabled and labelled "Not connected: no write route". Controls and acknowledgement on the simulation views act on the simulator only; no AI moves a valve. Accept and Reject on an AI proposal write the answer to the simulator's log and change nothing in the plant; Machine Health says the AI was tested on simulated failures only.
- No connection to a live plant, MQTT or a database from the browser.
- No anomaly or outage detection for the 600 MW unit; no attack classifier.
- No mobile layout. Primary 1920×1080, checked at 1366×768.
- No claim of compliance with ISA-101 or IEC 62682. They are design references only.

## Checkable success criteria

1. A banner names the source on every view: the replay banner on replay views, the SIMULATED PLANT banner on simulation views (default since 2026-11-26). "Live" appears only in negation or as "live simulation".
2. Every number on a screenshot has an origin chip, a unit and a time.
3. Every DERIVED chip links to its run.
4. Every forecast sits beside "last measured value held flat", its skill flag and "no interval".
5. An abnormal decision event is findable within 2 seconds by a reader who has never seen the screen (checked by the pilot task test, as a screening step only).
6. No `attack_classification` or `anomaly` string except the one allowed line; no PUT, PATCH or DELETE in `frontend/src`, and POST only in `src/sim/client.ts`, which can reach only the simulated plant.
7. Both themes pass WCAG AA text contrast; every control works by keyboard; `prefers-reduced-motion` is respected.
8. `npm run build` and `npm run lint` pass.
