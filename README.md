# AI-SCADA

[![CI](https://github.com/sandeepklr12345-gif/ai_scada/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/sandeepklr12345-gif/ai_scada/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

AI-SCADA is a safe, simulation-only 600 MW steam-plant digital twin with a 4 Hz scheduler, optional Rust IF97 physics via PyO3, an ISA-101-inspired 3D/2D HMI and reproducible studies with verifiable provenance.

![3D plant telemetry, a stale transformer meter and a locked control loop](docs/media/demo.gif)

**45-second simulator replay** | [Recording guide](docs/media/RECORDING.md) | [Walk through the simulator](docs/AI_SCADA_Project_Report.md#demonstration)

<a id="quick-start"></a>

## 2-Minute Quickstart

### Docker Compose

From the repository root, run `docker compose up --build` and open [the dashboard](http://127.0.0.1:5173). The first build downloads dependencies and compiles Rust, so it can take longer than two minutes. Use `docker compose up` for subsequent starts. The simulator and API listen on loopback ports 8001 and 8000.

**Simulation only.** The scheduler wakes every 250 ms. Physics advances in one-second simulation steps and the dashboard polls plant state once per second. Only authenticated operators with the required role can issue simulator commands. AI never actuates controls. The separate Research workspace replays historical data.

[Project report and demo](docs/AI_SCADA_Project_Report.md) | [Presentation](docs/AI_SCADA_Presentation.pptx) | [Dashboard guide](frontend/README.md) | [Reproduce the studies](docs/REPRODUCE.md)

### On this computer

Use Python 3.11 and Node.js 24 to match CI. From the repository root in PowerShell, install the dependencies once.

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install -e .
npm --prefix frontend ci
```

Run `ai-scada-sim` in that terminal. Start the dashboard in a second terminal at the project root. The equivalent module commands below also work. For Research, run `ai-scada-api` in another activated terminal.

| Service | Command | Address |
|---|---|---|
| Simulator | `python -X utf8 -m scripts.simulator.service` | http://127.0.0.1:8001 |
| Dashboard | `npm --prefix frontend run dev` | http://127.0.0.1:5173 |
| Optional Research API | `python -m uvicorn scripts.api.main:app --host 127.0.0.1 --port 8000` | http://127.0.0.1:8000 |

Open **Home** to check generation, alarms and maintenance proposals. To send commands, [create an operator account](#operator-accounts) and sign in on **Controls**. The simulator runs without the historical workbook, GPU, MQTT broker or PostgreSQL. Research uses a [passcode](#research-passcode) and its database views require [PostgreSQL](#postgresql).

<img src="https://raw.githubusercontent.com/sandeepklr12345-gif/sandeepklr12345-gif/58e17ee3f0b63732ab9feb02069dbad16c84ff58/metro/routes/grid.svg" width="100%" alt="" />

## Inspect the 3D plant

Open **Home → Explore the plant → 3D**. Drag to orbit, right-drag to pan, and use Ctrl or ⌘ with the wheel to zoom. **Fit yard** backs out to include the transformer. **Reset camera** restores the original composition. Select a machine to inspect the simulation clock, readings, alarms and available trend. The list and drawing remain available without WebGL.

- **Conditions** retains alarm outlines and label priority. **Temperature** colours individual probe readings with separate 0–100 and 100–600 °C ramps. These cover boiler steam, turbine bearings, generator winding, transformer top oil, condenser water outlet and cooling water inlet. Only the colour is clipped. These samples do not describe continuous surface temperature or safe operating limits.
- **Health** shows available 30-day outage estimates for the six wear models. A dash indicates unavailable data. Check the inspector for estimate basis, injected faults and active warnings. The marker logic still uses explicit simulator rules. No new anomaly detector runs in the browser.
- **Explore internal parts** opens a rotatable section for the boiler, turbine, generator, condenser or transformer. Lift and close the schematic casing. These educational models simplify the internal geometry and flow paths. They have no manufacturer or dimensional validation.
- **Auto** adjusts resolution in two-second windows. **Low** uses 0.75 pixel ratio and skips environment capture and directional shadows. **High** caps pixel ratio at 1.25. Explorer adds **Showcase** for warm light and distance fog. Reduced motion keeps on-demand rendering. The existing tour provides a guided walkthrough.

The React Three Fiber scene uses shared unit primitives, instanced porcelain skirts and terminals, and a distance-switched cable tray. A local Three.js room feeds PMREM reflections. Procedural roughness maps distinguish casing, steel and concrete. No external HDR files are fetched. Existing instanced vapour and pipe trails remain illustrative. Cooling circulation follows valve opening as a proxy. Teal pulses follow the isolated phase ducts only with a closed breaker, an energised transformer and positive simulated input while time advances. Their speed is illustrative. Historical replay keeps its own animation source. These views have no physical connection or actuation.

[Matched captures, performance and limitations](docs/twin-profile.md)

## Explore the simulator

| Page | What to check |
|---|---|
| Plant | Select **Step-up transformer** for oil level, cooling, interruptions and maintenance estimates. |
| Controls | Change setpoints, switch loop modes and pause the simulation. Output entry appears in MANUAL mode. |
| Grid | Trace the 400 kV circuits through the 400/33/11 kV substation to 80 equivalent feeders. Compare delivered power, losses and unmet demand. |
| Faults | As an instructor, inject a leak or take one circuit out of service. Follow the [demonstration](docs/AI_SCADA_Project_Report.md#demonstration). |
| Alarms and AI checks | Review the event log and compare predictions with subsequent simulator outcomes. |

### Transformer predictive maintenance

The oil outlook estimates time to the configured spill warning after a minute of consistent accumulation. The insulation outlook projects 24 hours of equivalent thermal ageing from five minutes of valid readings. Missing or unreliable data can suspend either estimate. Neither forecasts a real failure date. See the [cooling study](reports/simulated_transformer/cooling_study.md).

### Transmission and distribution

The grid model uses simulated transformer export before meter errors. The wider grid absorbs surplus power. At sufficient load, losing one circuit can overload the other and trip the corridor after 30 simulated seconds. The [grid demonstration](docs/AI_SCADA_Project_Report.md#grid-demonstration) covers the assumptions, power balance and recovery.

### System map

```mermaid
flowchart TD
  UI["React dashboard"] <-->|Readings and operator commands| Sim["Simulator on port 8001"]
  Sim --> History["SQLite history"]
  Sim --> Plant["Thermal plant and transformer"]
  Plant --> Grid["Transmission and distribution"]
  UI -->|Read-only Research| API["Replay API on port 8000"]
  API --> Reports["Models and study results"]
  API --> DB["PostgreSQL"]
  CSV["Historical replay"] --> MQTT["MQTT publisher and subscriber"]
  MQTT --> DB
```

<a id="docker-alternative"></a>

## Docker setup and state

`compose.yaml` runs the same three services in containers on the same addresses, published on 127.0.0.1 only. Stop the local processes first, because they use the same ports.

```powershell
docker compose up --build -d
```

- **Images:**
  - `ai-scada-backend` has Python 3.11.9, the lock file and the Rust steam module built inside. It runs as a non-root user and serves both the API and the simulator.
  - `ai-scada-dashboard` is the built dashboard, served by nginx.
- **Data:** `data/` is mounted read-only.
- **State:** operator accounts, the decision review log, the passcode hash and the simulator history live in the `ai-scada_state` volume. The volume starts empty, so create an account and set the passcode inside it:

  ```powershell
  docker compose exec simulator python -m scripts.simulator.access add OP-0001 "Your Name" INSTRUCTOR
  ```

  ```powershell
  docker compose exec api python -m scripts.api.research_lock set
  ```

- **PostgreSQL (optional):**
  - The API reaches it on the host through `host.docker.internal`.
  - Set `AI_SCADA_DB_PASSWORD` in your shell before `docker compose up`. It is passed in at run time and never stored in the image.
- **Logs and shutdown:** `docker compose logs -f simulator` shows the log. `docker compose down` stops everything, and adding `-v` also deletes the state volume.

## Simulated plant

`scripts/simulator/` steps a virtual steam unit four times a second. The modelled equipment is:

- boiler and coal mills
- drum
- superheater spray
- single-expansion turbine
- generator
- condenser and cooling water
- feed pump
- step-up transformer, transmission lines, substation and feeder groups

Steam properties come from IF97. The equations and assumptions are in `docs/simulator_physics.md`. This is an educational simulation, not a validated digital twin of a real unit.

- **Controls:** six PI loops, each in AUTO or MANUAL. Alarms and trips use fixed limits.
- **Faults and wear:** an instructor can inject faults such as a tube leak, condenser fouling or a load rejection. The instructor can also change the time speed and the wear.
- **Rust fast path:** the optional `ai_scada_steam` module (`rust/steam`) runs the steam properties, the one-second plant step and the steam, coal, spray and pump-current helpers in Rust.
  - It is a line-by-line port and gives the same numbers as the Python. `scripts/simulator/test_steam_rust.py` checks this.
  - States it does not cover, and older builds of the module, fall back to Python.
  - `AI_SCADA_STEAM=python` forces the Python path.
  - Install it with `pip install ./rust/steam`, which needs a Rust toolchain.
- **History:** the simulator keeps its history in its own SQLite files.

### AI layers

Each layer was trained and tested under a protocol in `config/` that was declared before its data was made. A layer appears on screen only where it passed.

1. **Forecasts** (`forecast.py`): eight process values at +2, +10 and +30 minutes, using linear regression. Where a value and horizon failed the test, the screen shows persistence and says so.
2. **Machine health** (`outage_ai.py`): remaining service time and the chance of an outage in 7 and 30 days for six wearing machines. It is trained on simulated machine lives (`lives.py`).
3. **Decision support** (`advice.py`): maintenance proposals that an operator accepts or rejects. Nothing is sent to the plant by the AI.

Results are in `reports/simulated_forecast/` and `reports/simulated_lives/`. They come from simulated failures only and say nothing about a real machine.

**Live checks** (`validation.py`, `GET /sim/validation`, the AI checks page). Every AI output of the running simulator is kept in its SQLite history and scored once its outcome is known:

- **Forecasts:** each forecast against the 2-minute mean when its time came, next to persistence on the same forecasts (MAE, RMSE, bias, interval coverage).
- **Machine estimates:** remaining hours and the outage chance against the hour the machine then failed. The AI is shown next to the hours-only baseline. A life ended by maintenance counts only for what it outlasted.
- **Maintenance proposals:** whether the machine failed within the window (168 running hours for NOW, 720 for SOON), and how many failures came without a proposal.
- **Forecast warnings:** whether the value crossed the alarm limit in time, and how many crossings came without a warning.

The truth is the simulator's own readings, so these checks say how well the AI reads this simulator, not a real plant. The counts of independent outcomes are shown with every score. Nothing here is a declared pass mark.

### Operator accounts

A command needs a signed-in account. There are two roles:

- **OPERATOR** runs the unit.
- **INSTRUCTOR** can also inject faults and change the time speed and the wear.

Accounts are managed on this computer:

```powershell
python -X utf8 -m scripts.simulator.access add <id> "<name>" OPERATOR
```

The other subcommands are `list`, `password`, `role`, `disable`, `enable` and `remove`. Passwords are always asked for and never passed on the command line. The API's decision review log uses the same accounts.

## Research (replay)

### 600 MW forecasting path

```text
data/integration/runtime_simulation/600mw_scada_replay.csv   (5,649 rows, 71 raw fields)
  └─► scripts/mqtt/scada_replay_publisher.py
        └─► MQTT topic ai_scada/scada/600mw
              └─► scripts/mqtt/scada_ai_subscriber.py
                    └─► ReplayRuntimeFeatureAdapter600MW   (raw history in memory)
                          └─► RuntimeFeatureBuilder600MW   (119 features, manifest order)
                                └─► POST /decision          (forecasts and advisory)
                                      └─► PostgreSQL measurements + ai_predictions
```

The three frozen LinearRegression models in `models/forecasting/600mw/` use exactly 119 features:

- 71 raw source fields
- 44 lag features: 11 fields at lags 1, 2, 5 and 10
- 4 time features

The models are never retrained at run time. The builder checks:

- the source names
- timestamp order
- the two-minute cadence
- the manifest order

It withholds rows until enough history has built up. In the validated MQTT run of 20 messages:

- messages 1 to 10 were `NOT_READY` while the history filled
- messages 11 to 20 all produced forecasts
- there were 10 measurement writes and 30 prediction writes
- there were no invalid values

| Validation | Horizon | R² | RMSE |
|---|---:|---:|---:|
| Temporal robustness | +2 min | 0.998253 | 3.639 MW |
| Temporal robustness | +10 min | 0.974143 | 12.599 MW |
| Temporal robustness | +30 min | 0.814217 | 34.491 MW |
| Historical replay | +2 min | 0.9993 | 2.34 MW |
| Historical replay | +10 min | 0.9893 | 9.28 MW |
| Historical replay | +30 min | 0.9413 | 21.75 MW |

**Temporal robustness guard.** A replacement must beat persistence at every horizon on chronological folds and pass the provenance checks. Delta-target Ridge won at ten minutes and HistGradientBoosting at thirty, but none beat persistence at two. The frozen models remain unchanged. Persistence means forecasting that power stays at its current value. On the same temporal-robustness folds, persistence scores RMSE 3.54, 11.68 and 27.92 MW, which is better than the frozen models. So these R² values are not evidence of forecast skill. See the [model card](docs/MODEL_CARD_unit1_forecast.md) and [fold results](reports/forecasting/delta_benchmark.json).

**Checked against measured power.** The Load forecast page also scores the stored forecasts against the power measured later in the replay, next to persistence on the same moments (`GET /runtime/forecast-scores`). This is a descriptive check over one window, not a declared test.

### Studies in `reports/`

| Folder | What it holds |
|---|---|
| `forecasting/` | Unit 1 forecast-versus-persistence evaluation |
| `outage_risk/` | Outage-risk studies on Elia, Elexon BMRS (gas, descriptive only) and CEA open data |
| `virtual_sensors/` | Sensor-card studies (Unit 2 TEY, Unit 1 sensors) |
| `fault_detection/` | NETL EDX feed-pump detection run against recorded incident dates |
| `data_audit/` | Audits of each source dataset |
| `simulated_forecast/`, `simulated_lives/` | Tests of the simulated-plant AI layers |

Every result is listed in `docs/claims_register.csv`, with the run that produced it. Its protocol is a JSON file in `config/`, and the file's hash is recorded in the report.

### API routes

| Method | Endpoint | Behaviour |
|---|---|---|
| GET | `/health`, `/models` | Service status; model names, horizons and feature counts |
| POST | `/forecast` | `{"features": {...}}` → `power_2min`, `power_10min`, `power_30min` |
| POST | `/decision` | Decision level and action for a 600 MW feature set (other schemas: 422) |
| GET | `/runtime/latest`, `/predictions/latest` | Latest stored measurement and forecasts |
| GET | `/runtime/series` | Measured power with the forecast for each moment and the residual |
| GET | `/runtime/forecast-scores` | Stored forecasts and persistence scored against the power measured later (MAE, RMSE, bias, skill) |
| GET | `/system/status` | Whether the database answers and replay rows are arriving |
| GET, POST | `/research/session`, `/research/session/end` | Unlock or lock the Research pages |
| GET, POST | `/decision/reviews` | A signed-in operator's answer to a stored decision event (never a command) |
| GET | `/outage-risk/*`, `/lineage/*`, `/virtual-sensors/*`, `/contract/*` | Read-only study results, run register and data contract |

`docs/API_CONTRACT.md` and `GET /contract/routes` give the origin of every field: measured, derived, status or context. `start_api.ps1` starts the API on loopback.

### Research passcode

The Research data routes answer only when the request carries a token from the passcode. `/health`, `/system/status` and the session routes stay open. Set the passcode once on the machine that runs the API:

```powershell
python -X utf8 -m scripts.api.research_lock set
```

- `status` says whether a passcode is set, and `clear` removes it.
- Only a hash of the passcode is stored.
- The token lives only in the browser tab's memory. Reloading, leaving the Research pages or pressing Lock asks for the passcode again.

### PostgreSQL

- **Database:** `ai_scada`.
- **Reference tables:** `plants`, `data_sources`, `equipment` and `parameters`.
- **Runtime tables:** `measurements` and `ai_predictions`.
- **Contents:** replay and reference data only, not live telemetry.

Set these variables in the shell. The code does not read `.env` files, so never commit a password.

| Variable | Default |
|---|---|
| `AI_SCADA_DB_HOST` | `localhost` |
| `AI_SCADA_DB_PORT` | `5432` |
| `AI_SCADA_DB_NAME` | `ai_scada` |
| `AI_SCADA_DB_USER` | `postgres` |
| `AI_SCADA_DB_PASSWORD` | required when the server asks for one |

### Decision support

`scripts/decision_support/decision_engine.py` scores the current power and two previous samples against power ten minutes earlier. A deviation of at least three times the reference persistence RMSE (3 x 11.68 MW) counts as a flag. Only the uninterrupted sequence ending at the current sample counts. Repeated requests cannot accumulate flags. A legacy caller can request higher escalation through `persistent_anomaly_count`.

At startup, the MQTT AI subscriber prompts for the [Research passcode](#research-passcode). It keeps the session token in memory and disconnects on expiry. Restart it to sign in again. It sends the 119 features to `POST /decision` and receives both forecasts and an advisory. The score is a residual magnitude in units of the reference RMSE. Load ramps can trigger it. It is an illustrative statistical rule with no validated failure probability.

| Anomaly state | Level | Action |
|---|---|---|
| `NORMAL` | 1 | `AUTOMATIC` |
| `ANOMALY` | 2 | `APPROVAL_REQUIRED` |
| `ANOMALY` persisting 3 or more times | 3 | `HUMAN_ONLY` |
| `INSUFFICIENT_HISTORY` or `UNAVAILABLE` | 2 | `APPROVAL_REQUIRED` |

The legacy level 1 label `AUTOMATIC` means no review event. No level commands equipment. If PostgreSQL is unavailable, levels 2 and 3 still return an advisory with the `DECISION_EVENT_NOT_STORED` quality flag. The HAI 22.04 and 23.05 security work was removed on 2026-11-22, because it does not address the plant-fault question.

## Dashboard

The [frontend guide](frontend/README.md) covers development, checks, service addresses and navigation. The simulation and historical replay use separate services and access controls.

## Tests and reproducibility

```powershell
python -X utf8 -m pytest -q
python -X utf8 -m scripts.provenance.repro_check --tests
```

`repro_check` checks four things, and `--tests` also runs the whole suite:

- the raw-file hashes in `SHA256SUMS`
- the claims register
- the protocol hashes recorded in each report
- the run IDs

`docs/REPRODUCE.md` explains how to re-run each study. It also says what each check does and does not prove.

The [CI workflow](.github/workflows/ci.yml) runs three checks on pull requests.

- **Python** on Ubuntu and Windows installs the editable project with locked dependencies, then runs `pip check`, `repro_check` and pytest.
- **Frontend** runs lint, Vitest, design token and contrast checks in both themes, then the production build.
- **Docker Compose** builds without the private workbook or a database and checks all three services.

The MQTT checks in `scripts/mqtt/` need a local broker and the replay publisher running separately. The database checks need the PostgreSQL variables above.

## File structure

| Path | Contents |
|---|---|
| [scripts/simulator](scripts/simulator/) | Plant and grid physics, controls, fault scenarios, maintenance models and tests |
| [frontend](frontend/) | React, TypeScript, Vite and the Three.js plant scene |
| [scripts/api](scripts/api/) | Research API and replay endpoints |
| [scripts/mqtt](scripts/mqtt/) | Historical replay publisher and subscriber |
| [reports](reports/) | Study results, protocols and evaluation metrics |
| [docs](docs/) | Project report, presentation, physics assumptions and reproducibility guides |
| [rust/steam](rust/steam/) | Optional accelerated steam calculations |

### Data not included

The 600 MW one-week workbook is not in this repository because it has no recorded licence. The Unit 1 replay, forecasting and sensor scripts expect it at `data/raw/600mw/600 MW unit one-week operating data.xlsx`. If you have a copy, compare its SHA-256 with `workbook_sha256` in the [benchmark report](reports/forecasting/delta_benchmark.json). The repository checksum file covers only Git-tracked raw data. The simulated plant, the open-data studies and the code run without it.


## Limitations

- The MQTT publisher replays historical data. It is not live plant SCADA.
- PostgreSQL holds replay and reference data only.
- The frozen 600 MW models do not beat persistence on their own test folds.
- The replay detector flags large deviations, including possible normal load ramps. The transformer cooling detector runs in the simulator.
- The simulated plant is an educational model with assumed controls, limits and wear. Its AI results come from simulated failures only.
- The header's database and replay-feed status come from `/system/status`. The MQTT broker itself is not tested.

## Roadmap

- Add a read-only OPC-UA connector for an isolated test environment, keeping AI separate from controls.
- Evaluate alarm shelving and flood suppression against EEMUA 191 guidance.
- Add Playwright end-to-end tests for operator roles, interlocks and alarm acknowledgement.

## Licence

The code is released under the MIT licence (see `LICENSE`). The licence covers the code only.

- **Data files:** files under `data/raw/` keep their own terms, listed in `docs/DATASHEET.md`. The 600 MW workbook (`data/raw/600mw/600 MW unit one-week operating data.xlsx`) has no recorded licence, so it is **not included in this repository**.
- **Elia:** results under `reports/outage_risk/` use Elia open data (Elia Transmission Belgium SA, ODS202 and ODS039) under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). The figures here are modified from it.
- **Elexon:** contains BMRS data © Elexon Limited copyright and database right 2025-2026 (https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/).
