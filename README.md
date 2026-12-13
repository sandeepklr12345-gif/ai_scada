# AI_SCADA

AI_SCADA is a power-plant AI project with two halves that share one dashboard:

- **Simulated plant.** A virtual 600 MW-class coal-fired steam unit. It has its own physics, six control loops, alarms, trips and machine wear, plus three AI layers: forecasts, machine health with outage chance, and decision proposals. Operators sign in to run it.
- **Research (replay).** The published studies. Power forecasting for a real 600 MW unit is run on a historical data replay over MQTT, then FastAPI, then PostgreSQL. It also includes outage-risk, virtual-sensor and fault-detection studies on open data, all under `reports/`.

**Safety boundary.** Nothing here connects to a real plant. The replay API has no control path, and the simulator controls only the simulation. The AI never moves a valve: it proposes, and a signed-in operator decides.

## Transformer predictive maintenance

In **Plant**, select **Step-up transformer** to see the cooling monitor, interruption history and **Oil leak outlook**. After one minute of consistent simulated oil accumulation, the inspector estimates time to the configured access-area warning. A changing trend suspends the estimate. The countdown describes the current leak scenario. The insulation outlook projects 24 hours of relative thermal wear from five minutes of valid winding readings.

[Project report and demo](docs/AI_SCADA_Project_Report.md) | [PowerPoint presentation](docs/AI_SCADA_Presentation.pptx) | [Cooling study](reports/simulated_transformer/cooling_study.md)

## Transmission and distribution

Open **Grid** for the simulated 400 kV corridor, receiving station, feeder groups and power balance. The 3D model extends the plant gantry to three customer zones. Instructors can inject individual circuit, station or feeder outages in **Faults**. The [grid demonstration](docs/AI_SCADA_Project_Report.md#grid-demonstration) explains the timing, load assumptions and recovery checks.

## System map

```text
                         ┌─────────────────────────────────────────┐
                         │  Dashboard  (React, Vite)  :5173        │
                         │  Home │ Simulated plant │ Research 🔒   │
                         └──────────┬──────────────────────┬───────┘
                                    │                      │
                 commands + live    │                      │  read-only (passcode token)
                 state (signed in)  │                      │
                                    ▼                      ▼
 ┌───────────────────────────────────────────┐   ┌───────────────────────────────────────┐
 │ Simulator service  :8001                  │   │ Replay API (FastAPI)  :8000           │
 │ scripts/simulator/                        │   │ scripts/api/                          │
 │                                           │   │                                       │
 │  engine ──► controls (6 PI loops)         │   │  /forecast ◄── frozen 600 MW models   │
 │    │        alarms, trips, wear           │   │  /decision ◄── decision engine        │
 │    ▼                                      │   │  /runtime, /predictions, /series ─┐   │
 │  plant step ──► thermodynamics (IF97)     │   │  /outage-risk, /lineage,          │   │
 │    │              │                       │   │  /virtual-sensors, /contract      │   │
 │    │              └─► rust/steam (fast    │   │      ▲                            │   │
 │    │                  path, optional)     │   │      └── reports/ (study results) │   │
 │    ▼                                      │   └───────────────────────────────────┼───┘
 │  AI layers: forecast │ outage_ai │ advice │                                       │
 │    │                                      │                                       ▼
 │    ▼                                      │   ┌──────────────────────────────────────┐
 │  store (SQLite history), access (accounts)│   │ PostgreSQL  ai_scada                 │
 └───────────────────────────────────────────┘   │ measurements, ai_predictions         │
                                                 └──────────────────▲───────────────────┘
                                                                    │ writes
   Historical replay CSV ──► MQTT publisher ──► topic ai_scada/scada/600mw ──► AI subscriber
                                                                     (builds 119 features,
                                                                      calls /forecast)
```

## Quick start

### On this computer

Each process listens on 127.0.0.1 only. Run each command from the repository root:

| Service | Command | Address |
|---|---|---|
| Simulated plant | `python -X utf8 -m scripts.simulator.service` | http://127.0.0.1:8001 |
| Replay API | `python -m uvicorn scripts.api.main:app --host 127.0.0.1 --port 8000` | http://127.0.0.1:8000 |
| Dashboard | `npm install` then `npm run dev` in `frontend/` | http://127.0.0.1:5173 |

The simulator pages work without the API, and the Research pages work without the simulator. The Research pages also need the passcode (see [Research passcode](#research-passcode)). Their database-backed views also need PostgreSQL.

### With Docker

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
                                └─► POST /forecast          (frozen models, +2/+10/+30 min)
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

**Baseline caveat.** Persistence means forecasting that power stays at its current value. On the same temporal-robustness folds, persistence scores RMSE 3.54, 11.68 and 27.92 MW, which is better than the frozen models. So these R² values are not evidence of forecast skill. See `docs/MODEL_CARD_unit1_forecast.md`.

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

`scripts/decision_support/decision_engine.py` maps the anomaly state that the caller supplies to a level:

| Anomaly state | Level | Action |
|---|---|---|
| `NORMAL` | 1 | `AUTOMATIC` |
| `ANOMALY` | 2 | `APPROVAL_REQUIRED` |
| `ANOMALY` persisting 3 or more times | 3 | `HUMAN_ONLY` |
| `INSUFFICIENT_HISTORY` or `UNAVAILABLE` | 2 | `APPROVAL_REQUIRED` |

No anomaly detector is bundled, and no code path sends commands to plant equipment. The HAI 22.04 and 23.05 security work was removed on 2026-11-22, because it does not address the plant-fault question.

## Dashboard

`frontend/` is a Vite, React and TypeScript dashboard. Its design is set by `frontend/DESIGN.md` and the tokens in `frontend/design/`. The top bar switches between three areas:

- **Home:** an introduction for visitors.
- **Simulated plant:**
  - Plant (3D and drawing views)
  - Controls
  - Trends
  - Forecasts
  - Machine health
  - Alarms and log
  - Fault injection
  - AI checks
  - Details
- **Research** (behind the passcode):
  - Plant overview, with the replay player and the 3D plant
  - Load forecast
  - Alarms and decisions
  - Sensor cards
  - Outage risk
  - Lineage
  - Details

```powershell
cd frontend
npm run build   # type check and production build
npm run lint
```

`VITE_API_BASE_URL` and `VITE_SIM_BASE_URL` point the dashboard at another API or simulator address.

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

CI (`.github/workflows/ci.yml`) has two jobs:

- **Python job** (Ubuntu and Windows): installs the lock file, then runs `pip check`, `repro_check` and pytest.
- **Frontend job** (Ubuntu): runs lint, a token-freshness check, a contrast check in both themes, and the build.

The MQTT checks in `scripts/mqtt/` need a local broker and the replay publisher running separately. The database checks need the PostgreSQL variables above.

## File structure

```text
Ai_Scada/
├── README.md                      ◄ this file
├── PRODUCT.md                     product context for the dashboard
├── LICENSE                        MIT (code only)
├── SHA256SUMS                     hashes of the raw data files
├── requirements.txt               Python dependencies
├── requirements-lock.txt          exact versions used for the checks (Python 3.11.9)
├── compose.yaml                   Docker: api, simulator, dashboard on 127.0.0.1
├── start_api.ps1                  start the replay API on loopback
│
├── .github/workflows/ci.yml       CI: Python (Ubuntu + Windows) and frontend
├── docker/
│   ├── backend.Dockerfile         Rust wheel build stage ─► Python runtime (non-root)
│   ├── frontend.Dockerfile        node build ─► nginx
│   └── nginx.conf
│
├── config/                        settings and declared study protocols
│   ├── simulated_plant.json       ─► scripts/simulator/plant.py (equipment assumptions)
│   ├── simulated_*_protocol.json  ─► simulator AI layer tests
│   ├── elia_*, elexon_*, cea_*    ─► scripts/outage_risk/
│   ├── tey_*, unit1_sensor_*      ─► scripts/virtual_sensors/
│   ├── netl_edx_*                 ─► scripts/fault_detection/
│   ├── ui_pilot_protocol.json     ─► scripts/ui_pilot/
│   └── project_paths.py, forecasting_config.py, lane_keys.json
│
├── data/raw/                      source data (own licences, see docs/DATASHEET.md)
│   ├── 600mw/                     ─► 600 MW (Unit 1) models, replay and sensor study
│   └── uci_ccpp/                  UCI combined-cycle plant data (CC BY 4.0)
│
├── models/
│   ├── forecasting/600mw/         frozen +2/+10/+30 min models + 119-feature manifest ─► /forecast
│   ├── simulated_forecast/        ─► scripts/simulator/forecast.py
│   └── simulated_lives/           ─► scripts/simulator/outage_ai.py
│
├── rust/steam/                    optional Rust module ai_scada_steam
│   ├── src/lib.rs                 IF97 states, saturation, drum, plant step ◄─ thermodynamics.py, plant.py
│   ├── src/coeffs.rs              IF97 coefficients (made by gen_coeffs.py)
│   └── Cargo.toml, pyproject.toml
│
├── scripts/
│   ├── simulator/                 simulated plant service  :8001
│   │   ├── service.py             HTTP service ─► engine.py
│   │   ├── engine.py              time stepping, commands, alarms, trips ─► controls.py, plant.py, wear.py
│   │   ├── controls.py            six PI loops (AUTO / MANUAL)
│   │   ├── plant.py               plant physics step ─► thermodynamics.py ─► rust/steam
│   │   ├── thermodynamics.py      IF97 properties, drum inversion, expansion, pump current
│   │   ├── wear.py, lives.py      machine wear and simulated lives
│   │   ├── forecast.py            AI layer 1: forecasts
│   │   ├── outage_ai.py           AI layer 2: machine health and outage chance
│   │   ├── advice.py              AI layer 3: proposals for the operator
│   │   ├── validation.py          live checks of every AI output ─► store.py
│   │   ├── access.py              operator accounts and roles
│   │   ├── store.py               SQLite history
│   │   └── test_*.py
│   │
│   ├── api/                       replay API  :8000
│   │   ├── main.py                FastAPI app ─► all routes below
│   │   ├── series.py, forecast_scores.py, system_status.py, plant_contract.py
│   │   ├── outage_risk.py, lineage.py, contract.py ◄─ reports/, docs/claims_register.csv
│   │   ├── decision_events.py, reviews.py ◄─ scripts/simulator/access.py (shared accounts)
│   │   ├── research_lock.py       Research passcode
│   │   └── test_*.py
│   │
│   ├── mqtt/                      replay publisher ─► broker ─► AI subscriber ─► /forecast
│   ├── integration/               runtime feature adapter and builder, source contracts
│   ├── database/                  PostgreSQL storage helper
│   ├── decision_support/          decision engine ─► /decision
│   ├── inference/, modeling/, cleaning/, validation/   forecast pipeline utilities
│   ├── performance/               runtime benchmark
│   │
│   ├── forecasting_eval/          ─► reports/forecasting/
│   ├── outage_risk/               ─► reports/outage_risk/
│   ├── virtual_sensors/           ─► reports/virtual_sensors/
│   ├── fault_detection/           ─► reports/fault_detection/
│   ├── data_audit/                ─► reports/data_audit/
│   ├── data_fetch/                Elexon revision download
│   ├── claims/                    claims register check
│   ├── provenance/                repro_check, SHA256SUMS
│   └── ui_pilot/                  dashboard pilot scoring
│
├── reports/                       published results (read by the API)
│   ├── forecasting/  outage_risk/  virtual_sensors/  fault_detection/  data_audit/
│   └── simulated_forecast/  simulated_lives/
│
├── docs/
│   ├── simulator_physics.md       equations and assumptions of the simulated plant
│   ├── API_CONTRACT.md            every route and the origin of each field
│   ├── MODEL_CARD_unit1_forecast.md, SENSOR_CARD_unit2_tey.md
│   ├── DATASHEET.md               data sources and licences
│   ├── REPRODUCE.md, BASELINE.md, claims_register.csv
│   └── FRONTEND_SPEC.md, UI_PILOT.md
│
└── frontend/                      dashboard  :5173  ─► :8001 (simulator), :8000 (API)
    ├── DESIGN.md                  visual system
    ├── design/                    tokens.json ─► src/design/tokens.css (build-tokens.mjs)
    ├── scripts/                   token build and contrast check
    └── src/
        ├── app/                   shell, top bar, routing, Research lock
        ├── home/                  Home page
        ├── sim/                   simulated-plant screens ─► sim client ─► :8001
        ├── views/                 Research screens ─► api client ─► :8000
        ├── components/plant/      3D plant (boiler, turbine, generator, condenser...)
        ├── design/                tokens, theme and shared components
        └── api/                   API client
```

Arrows read as "feeds" or "is read by". The root `.gitignore` keeps generated content under `data/` out of git. A clean checkout may need local feature data before the replay workflows can run.

## Setup

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-lock.txt
```

`requirements-lock.txt` pins the versions the checks ran with (Python 3.11.9). `requirements.txt` gives looser ranges. The MQTT subscriber uses the Paho MQTT 2.x callback API. No GPU libraries are needed.

### Data not included

The 600 MW one-week workbook is not in this repository because it has no recorded licence. The Unit 1 replay, forecasting and sensor scripts expect it at `data/raw/600mw/600 MW unit one-week operating data.xlsx`. If you have your own copy, put it there and check it against `SHA256SUMS` (`python -m scripts.provenance.sha256sums --check`). The simulated plant, the open-data studies and the code run without it.


## Limitations

- The MQTT publisher replays historical data. It is not live plant SCADA.
- PostgreSQL holds replay and reference data only.
- The frozen 600 MW models do not beat persistence on their own test folds.
- No anomaly or fault detector is bundled. The decision engine acts on a state that the caller supplies.
- The simulated plant is an educational model with assumed controls, limits and wear. Its AI results come from simulated failures only.
- The header's database and replay-feed status come from `/system/status`. The MQTT broker itself is not tested.

## Licence

The code is released under the MIT licence (see `LICENSE`). The licence covers the code only.

- **Data files:** files under `data/raw/` keep their own terms, listed in `docs/DATASHEET.md`. The 600 MW workbook (`data/raw/600mw/600 MW unit one-week operating data.xlsx`) has no recorded licence, so it is **not included in this repository**.
- **Elia:** results under `reports/outage_risk/` use Elia open data (Elia Transmission Belgium SA, ODS202 and ODS039) under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). The figures here are modified from it.
- **Elexon:** contains BMRS data © Elexon Limited copyright and database right 2025-2026 (https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/).
