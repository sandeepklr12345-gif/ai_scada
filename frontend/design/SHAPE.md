# AI-SCADA dashboard: shape plan (Phase 0)

2026-11-25. Read `PRODUCT.md` first. This plan sets operator tasks, information hierarchy and navigation for the seven views. It decides structure, not colours or type (Phase 1). Nothing under `frontend/src` has been changed.

## 1. What exists today (read from the source; the dashboard was not run)

- **One scrolling page.** `App.tsx` has a top bar with two tabs that only scroll (`Plant View (3D)`, `Analytics & Graphs`), a 3D plant with a right sidebar (Plant Overview, AI System Status, Recent Alerts), then Main Plant Parameters, then Analytics (three forecast cards, seven chart cards, Decision Support, decision history), then a footer.
- **Data.** `api.ts` polls six routes every second: `/health`, `/models`, `/runtime/latest`, `/predictions/latest`, `/decision/history`, `/runtime/raw`. It ignores the `contract` block and the `X-Data-Mode` header. No POST anywhere.
- **Equipment.** Eleven selectable items in the 3D scene (`equipment.ts`): coal handling, coal mill (instances), boiler, chimney, turbine, generator, condenser, feedwater system, feedwater pump (instances), cooling system, process pipes. Values are looked up in `/runtime/raw` by exact tag name (`RAW_NAMES`, a name with a line break and a full-width bracket in some cases).
- **Look.** Dark teal-grey panels, green and amber accents, a blue gradient on the active tab. `App.css` (1,229 lines) has 3 gradient rules, 2 glow shadows on the status dots and 1 text shadow, 9 media queries, 1 `prefers-reduced-motion` rule and no CSS keyframes (the motion is in the 3D scene). Colour tokens exist only as 12 variables (`--page`, `--panel`, `--panel-raised`, `--line`, `--text`, `--muted`, `--green`, `--amber` and the four process-flow colours).

**Reuse:** the 3D scene (`components/plant/*`), `equipment.ts`, the idea of the tag lookup. **Replace:** `App.tsx`, `Panels.tsx`, `api.ts`, `App.css`. **Delete:** `api/aiScadaApi.ts`, the Attack Classifier and Anomaly rows, the seven empty chart cards, every "LIVE" string.

## 2. A data fact the design must respect

The Unit 1 data audit (`reports/data_audit/unit1_audit.json`) lists **77 numeric tags**, with units `%`, `MPa`, `MW`, `g/kWh`, `kJ/kWh`, `t/h`, `℃`. There is **no** condenser vacuum or temperature, cooling-water flow, turbine speed or pump current tag (and no `bar`, `m³/h`, `A` or `RPM` unit). The current inspector lists those readings for Condenser, Cooling System and Turbine Speed, and always shows "N/A" for them.

Consequences:

- Condenser and Cooling System stay selectable in 3D, and their inspector says "No measured tag for this equipment in the 600 MW data". The readings are removed, not shown empty.
- 49 of the 77 tags are not used today (the 28 that are: power output, 12 coal-mill outputs and 15 steam, feedwater and flue-gas tags). The unused ones are air preheater and flue-gas temperatures, desuperheater and spray flows, FD fan inlet, blowdown, boiler efficiency, turbine heat rate, unit efficiency, net power and auxiliary power. They can be shown, which is a decision for the user (section 8, question 2).
- Which tags the raw route serves is checked at build time against `/runtime/raw` (`feature_count` and names), not assumed from the audit.
- Only generator power has history (`/runtime/series`). Every other tag exists only as the latest value.

## 3. Shell, on every view

1. **Replay banner**, fixed at the top, full width: text from `GET /contract/banner`, with a CONTEXT chip.
2. **Header:** product name; status cluster (API from `/health`; Database: "Not connected (replay)"; MQTT: "Not connected (replay)"); "Last updated hh:mm:ss" and the replay clock of the data; theme toggle (dark, light).
3. **Navigation: a left rail grouped by lane**, so lane separation is structural:
   - LAYER 2 · 600 MW REPLAY: Plant Overview, Load Forecast, Alarms and Decisions, Sensor Cards
   - SIMULATED PLANT: Plant, Controls, Trends, Machine Health, Alarms and Log, Fault Injection (added 2026-11-26; shown instead of the replay lanes by the source switch in the rail. The lab node lane was removed: no hardware is used)
   - OTHER SOURCES: Outage Risk (Elia), Lineage
   At 1366 px the rail collapses to icons with text tooltips; the lane label stays as a divider.
4. **Routing:** hash routes (`#/plant`, `#/controls`, `#/trends`, `#/health`, `#/sim-alarms`, `#/faults` for the simulation; `#/overview`, `#/forecast`, `#/alarms`, `#/sensor-cards`, `#/outage-risk`, `#/lineage/<run_id>` for the replay), written by hand, no router dependency. A DERIVED chip links to `#/lineage/<run_id>`.
5. **Data layer:** one typed client (GET only) with a per-view list of routes, a declared poll interval (10 s or slower for replay data, 60 s for lineage and outage), pause when the tab is hidden, abort on view change. A failed request turns that element to "Not connected", never to a stale or made-up value. It reads the `contract` block of each reply.

## 4. The seven views

Each view lists the operator's tasks, then zones in reading order.

### 4.1 Plant Overview (Layer 2)

**Tasks:** (a) Is anything abnormal? (b) What is the plant doing now: power, steam, flue gas, feedwater, coal? (c) Where is equipment X and what are its numbers? (d) Is what I see measured or computed?

**Zones:**
1. KPI strip, six tiles from the old "live parameters": Output power, Steam pressure, Steam temperature, Flue gas O₂, Feedwater flow, Total coal flow. Each: value, unit, MEASURED chip, replay time. A seventh tile, "Latest decision", shows the level and action from `decision` (DERIVED), with the age of the event.
2. The 3D plant (hero), with a "Show equipment list" toggle that gives the same 11 items as a keyboard-reachable 2D list (and the fallback if WebGL fails). Legend line: "Animation is illustrative, not measured". No values inside the scene (the process-flow motion uses fixed multipliers, F8).
3. Equipment inspector (right, opens on selection): **Measured** (value, unit, tag name, replay time, quality), **Derived** (only for the generator: three forecasts with run link; elsewhere "no derived value"), **Residual** (generator only, from `/runtime/series`; elsewhere "not available"), **Lineage** (run id, commit, hashes, claims citing the run). Default state with nothing selected: a short plant summary and "Select equipment".
4. Bottom strip: AI status (Forecast model: loaded; Decision engine: rules; the one allowed line "Anomaly detection: not offered (no 600 MW model)") and the last five decision events.

**Not connected:** Condenser and Cooling System readings (no tags); a decision "active" count (see 4.3).

### 4.2 Load Forecast (Layer 2)

**Tasks:** (a) How did measured power and the forecasts move over the last hours? (b) How far off were past forecasts? (c) Does the forecast beat holding the last value? (d) Which model, what run, how fresh?

**Zones:**
1. Header strip: model name, horizons (2, 10, 30 minutes), last update (replay clock), run link, window selector (60, 120, 360, 720 points; the route caps at 720).
2. Trend chart: measured power as a line; the forecast issued h minutes earlier as markers for the chosen horizon; legend with MEASURED and DERIVED chips.
3. Residual chart under it: signed (measured minus forecast), zero line, horizon toggle. Same time axis.
4. Three forecast cards (2, 10, 30 min): forecast value, DERIVED chip, "last measured value held flat: X MW" and the difference, the skill flag text (read from `contract.quality`, for example "Not shown to beat holding the last value"), and "no interval". The skill percentages come from `contract.lineage`, never hard-coded.
5. Footer notes from the flags: `WINDOW_CUT_AT_REPLAY_RESTART`, `FORECAST_UNPAIRED_FOR_SOME_POINTS`, `REPLAY_CLOCK_NOT_PLANT_CLOCK`.

**Not connected:** other tags' trends. The six empty chart cards are replaced by one compact table, "Other tags: latest value only, no history stored".

### 4.3 Alarms and Decision Support (Layer 2)

**Tasks:** (a) What did the decision engine last decide and why? (b) Scan the decision log by level and time. (c) What does each level ask of a human? (d) Which actions are available to me, and which are not?

**Facts that shape it:** the only alarm-like data is `/decision/history`: stored decision events at Level 2 and 3 (Level 1 is never stored), each with `decision {level, action, reason}`, a raw `severity` and `status`. There is no alarm-list route, no tag, no limit and no acknowledge. So nothing may be called an "active alarm"; the count is "Stored decision events: N (Level 2: a, Level 3: b)". `status` is shown as stored, as a STATUS chip.

**Zones:**
1. Latest decision card: level (icon plus text), action, reason, replay time, inputs (forecasts; anomaly state "unavailable"), DERIVED chip with run link.
2. Decision log (system events), newest first, level filter. Columns: time, level, action, reason, status. Columns **Tag**, **Value vs limit** and **Acknowledged** are present and read "Not connected".
3. Right panel: level legend (from `/models` `decision_support.levels`), then the action panel: Acknowledge, Approve, Reject, Override as disabled controls labelled "Not connected: no write route", and "Operator audit trail: Not connected".
4. Data-quality badges from `contract.quality`: `ANOMALY_STATE_UNAVAILABLE`, `SOME_EVENTS_NOT_PARSED`, `NO_STORED_EVENTS`.

### 4.4 Live Sensor (Layer 1, lab node): removed 2026-11-26, kept here as the record

**Tasks:** (a) Is the node online, and when was it last seen? (b) What are voltage, current, temperature and pressure, against their limits?

**Facts:** the node is planned hardware, not built; there is no route. In the merged project's plan it measures voltage, current, power (INA219) and temperature (DS18B20); a pressure sensor is not in that plan.

**Zones:** badge "LAYER 1 · LAB NODE · not plant data"; device status (online or offline, last seen) as "Not connected"; four cards (voltage, current, temperature, pressure) each with value, unit, limit band and trend frame, all "Not connected"; the pressure card also reads "sensor not specified yet"; one line: "Lab node readings are never plant data". The Figma frames show a sample-filled state tagged "DESIGN SAMPLE, NOT DATA"; the React build ships only the Not connected state. This is the only view where "live" may appear, as "Live lab node: not connected".

### 4.5 Sensor Cards (Layer 2 and Unit 2)

**Tasks:** (a) Can I use a virtual sensor's estimate? (b) If not, why not? (c) What are its limits?

**Zones:** two tabs. **Unit 1** (600 MW coal-fired, one week): three sensors (power, oxygen, air preheater), each with its own readiness chip, its six candidates with the two declared criteria, baselines, envelope; the six `limits` and the `quality` flags **always visible beside any READY**. **Unit 2** (gas turbine, a different unit): the TEY sensor, NOT READY, the reason, the six candidates with criteria. Both: "No estimate is computed" (`estimate_available` is false). Today only the air preheater reads READY, by the declared rule, with its caveats shown next to it.

### 4.6 Outage Risk (outage_events lane)

**Tasks:** (a) Which Belgian units rank as higher risk? (b) How far can this be trusted? (c) What is it not?

**Zones:** fixed strip "Elia (Belgium) fleet, historical snapshot of 2026-10-06. Not the 600 MW unit. Research only." First, the verdict card: the route's `evidence_of_gain` and its `evidence_rule` text, led by the interval from `primary_rolling_windows`. Then the unit ranking (`/outage-risk/units`), the robustness result, and the note that the model ranks units and does not time failures. Footer: licence and attribution from the route. The `paper_reference` block appears only as "figure in the paper".

### 4.7 Lineage (system lane)

**Tasks:** (a) Which run produced this number? (b) What does the register say about it? (c) Is that claim reproduced?

**Zones:** runs table (newest first: report, code commit, hashes, claims citing it); run detail (reached from any DERIVED chip) with the claims that cite it and their status; claims table with a status filter. Read-only.

## 5. Components (for Phase 1)

KPI tile; trend chart frame; residual chart frame; equipment inspector (four blocks); decision card; decision log row; origin chip (four variants, text plus shape); source badge (Layer 1, Layer 2, Elia); connection status pill; replay banner; left-rail nav item with lane divider; readiness chip (READY, NOT READY); data-quality badge; Not-connected placeholder (empty, hatched, labelled); disabled-action button; theme toggle.

## 6. States every view needs in Figma

Normal; abnormal (Level 3 event); empty (`NO_STORED_EVENTS`, no replay yet); Not connected; NOT READY; fetch error; loading. Overview and Alarms in both themes. Sizes 1920×1080 and a 1366×768 check.

## 7. Where each spec item lands

C1 shell banner and header. C2 origin chip component on every value. C3 the one allowed line in 4.1. C4 inspector in 4.1. C5 3D legend and list in 4.1. C6 forecast cards in 4.2. C7 4.6. C8 4.7. C9 4.5. C10 all views. F5 solved by B4's `decision` fields (4.3). F7: only power has a trend (4.2).

## 8. Decisions for the user, with the defaults I will use

1. **Navigation:** left rail grouped by lane (proposed) or top tabs.
2. **Unused tags:** show them (a "Tag browser" panel with all served tags and latest values, searchable, plus air-preheater and desuperheater readings in the Boiler and Chimney inspectors), or keep the current set only. Default: show them; they are real MEASURED values and cost no backend work.
3. **Condenser and Cooling System:** stay selectable with "No measured tag" (default) or are removed from the 3D scene.
4. **Time display:** replay clock with the label "replay clock" (default), plus the replay step number where the route gives it.
5. **Pressure sensor** on the lab node: does one exist? Default: the card is designed and flagged "sensor not specified yet".

## 9. Risks

- The 3D scene is heavy; the 2D list is also the fallback if WebGL is unavailable.
- Hand-written hash routing and inline-SVG charts avoid new dependencies, at the cost of more code to test; there are no frontend tests today, so Phase 3 adds Playwright checks (Phase 4).
- The seven views are a lot of Figma work; Overview, Forecast and Alarms come first, the other four reuse the same components.
- The dashboard has never been run by me; every statement about today's behaviour comes from reading the code.
