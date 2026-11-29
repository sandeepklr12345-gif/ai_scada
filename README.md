# AI_SCADA

AI_SCADA is a research and integration project for power output forecasting and decision support. It has two halves:

- **Research (replay).** A 600 MW unit forecasting path, a read-only FastAPI service, MQTT replay integration, PostgreSQL persistence, decision support logic and the published studies under `reports/`. It runs on historical data replay.
- **Simulated plant.** A separate service that steps a virtual 600 MW-class steam unit with its own control loops, alarms, trips, machine wear and three AI layers (forecasts, machine health and outage chance, decision proposals). Operators sign in to send commands to the simulation.

A React dashboard shows both. This repository does not connect to a live power plant or authorize control of plant equipment: the replay API has no control path, and the simulator controls only the simulation. The AI never moves a valve; it proposes, and a signed-in operator decides.

## Running it locally

Three processes, each on this computer only:

| Service | Command (from the repository root unless noted) | Address |
|---|---|---|
| Replay API | `python -m uvicorn scripts.api.main:app --host 127.0.0.1 --port 8000` | http://127.0.0.1:8000 |
| Simulated plant | `python -X utf8 -m scripts.simulator.service` | http://127.0.0.1:8001 |
| Dashboard | `npm install` then `npm run dev` in `frontend/` | http://127.0.0.1:5173 |

The simulator pages work without the API, and the Research pages work without the simulator. The Research pages also need a passcode and the replay data in PostgreSQL (see below).

### With Docker

`compose.yaml` runs the same three services in containers, with the same addresses, published on 127.0.0.1 only:

```powershell
docker compose up --build -d
```

Then open http://127.0.0.1:5173. Stop the processes above first, since they use the same ports.

- **Images:** `ai-scada-backend` (Python 3.11.9, the lock file and the Rust steam module, built in the image) runs both the API and the simulator; `ai-scada-dashboard` is the built dashboard served by nginx.
- **Data:** `data/` is mounted read-only, not copied into the image.
- **State:** operator accounts, the decision review log, the Research passcode hash and the simulator history are kept in the `ai-scada_state` volume. That volume starts empty, so create an account and set the passcode inside it:

  ```powershell
  docker compose exec simulator python -m scripts.simulator.access add OP-0001 "Your Name" INSTRUCTOR
  ```

  ```powershell
  docker compose exec api python -m scripts.api.research_lock set
  ```

- **PostgreSQL (optional):** the API looks for it on this computer through `host.docker.internal`. Set `AI_SCADA_DB_PASSWORD` in your shell before `docker compose up`; it is passed into the container and is not stored in the image or in `compose.yaml`. Without it the Research pages show the database as down.
- `docker compose logs -f simulator` shows the simulator log, and `docker compose down` stops everything (add `-v` to delete the state volume too).

## Current architecture

The validated 600 MW replay path is:

```text
Historical 600 MW replay CSV
  -> scripts/mqtt/scada_replay_publisher.py
  -> MQTT topic ai_scada/scada/600mw
  -> scripts/mqtt/scada_ai_subscriber.py
  -> ReplayRuntimeFeatureAdapter600MW
  -> RuntimeFeatureBuilder600MW
  -> 119 runtime generated features in frozen manifest order
  -> POST /forecast on FastAPI
  -> existing frozen Forecasting600MW models
  -> forecast response to the MQTT subscriber
  -> PostgreSQL measurements and ai_predictions writes
```

The adapter reads the replay timestamp and the 71 exact raw source fields. It does not use the replay CSV's already engineered lag or time fields as builder inputs. The FastAPI `/forecast` route receives only the generated 119-feature dictionary. The MQTT subscriber writes the original power measurement and the three forecast outputs after a successful forecast response.

The broader API exposes decision support and latest-record PostgreSQL reads. The dashboard's Research pages read these routes; they provide API status and replay data, which does not establish live physical SCADA ingestion.

## 600 MW power forecasting

The source workbook is `data/raw/600mw/600 MW unit one-week operating data.xlsx`. The three frozen LinearRegression models forecast power output at +2, +10, and +30 minutes. Runtime does not retrain these models.

The frozen model expects exactly 119 features:

- 71 `RAW_SOURCE` variables from the 600 MW source data
- 44 `LAG_DERIVED` variables, generated at row lag steps 1, 2, 5, and 10 from 11 source variables
- 4 `TIME_DERIVED` variables: hour, minute, day of week, and day of month

The feature names and their order are defined by `models/forecasting/600mw/600mw_forecasting_feature_manifest.json`. Model artifacts and metadata are in `models/forecasting/600mw/`.

### Historical validation results

These metrics describe offline temporal and replay validation. They are not live plant performance measurements.

| Validation | Forecast horizon | R² | RMSE |
|---|---:|---:|---:|
| Temporal robustness | +2 min | 0.998253 | 3.639 MW |
| Temporal robustness | +10 min | 0.974143 | 12.599 MW |
| Temporal robustness | +30 min | 0.814217 | 34.491 MW |
| Historical replay | +2 min | 0.9993 | 2.34 MW |
| Historical replay | +10 min | 0.9893 | 9.28 MW |
| Historical replay | +30 min | 0.9413 | 21.75 MW |

**Baseline caveat (added 2026-11-19).** The table has no baseline. Re-scoring the temporal-robustness folds with persistence (forecast = current power) gives RMSE 3.54, 11.68 and 27.92 MW at +2, +10 and +30 min, against 3.64, 12.60 and 34.49 MW for these frozen models, and R² of 0.9983, 0.9808 and 0.8921 for persistence alone. On this one-week file the frozen models therefore do not beat persistence, and the temporal-robustness R² values should not be read as forecast skill. The historical-replay rows were not re-scored. See `docs/MODEL_CARD_unit1_forecast.md` and `scripts/forecasting_eval/unit1_eval.py`.

## Runtime feature construction

The runtime pipeline is implemented in:

- `scripts/integration/runtime_feature_builder_600mw.py`
- `scripts/integration/replay_runtime_feature_adapter_600mw.py`
- `scripts/integration/validate_600mw_runtime_source_contract.py`

The builder validates the required source names, timestamp ordering, sampling cadence, generated feature set, and exact model manifest order. Lag values use chronological row shifts, matching model training. Rows are withheld when there is not enough history or when the required lag window has an irregular interval. The replay adapter keeps the raw source history in memory and passes only timestamped raw values to the builder.

In the validated MQTT run, messages 1 through 10 were `NOT_READY` while the lag history filled. Message 11 was the first ready row. Each ready row contained exactly 119 finite values in manifest order. The source contract records the required 71 raw fields and the expected two minute sampling interval.

## MQTT replay integration

`scripts/mqtt/scada_replay_publisher.py` publishes the historical replay file `data/integration/runtime_simulation/600mw_scada_replay.csv` to `ai_scada/scada/600mw`. The replay contains 5,649 rows and the 71 raw source variables. It is a replay and test source, not a real plant SCADA feed.

The controlled production subscriber validation processed 20 MQTT messages:

- 10 warm-up messages and 10 ready messages
- 10 successful forecast requests and no forecast failures
- 10 PostgreSQL measurement writes and 30 prediction writes
- no invalid messages, ordering failures, or cadence failures
- exact 119-feature model schema and no NaN or infinite values

This is a bounded replay validation result. It does not demonstrate continuous service operation or live plant connectivity. A later attempt to repeat the combined validation was blocked before replay by missing PostgreSQL credentials and performed no writes; that attempt is not reported as a pass.

The relevant validation scripts include:

- `scripts/integration/test_replay_runtime_feature_adapter_600mw.py`
- `scripts/mqtt/test_600mw_runtime_feature_adapter_mqtt.py`
- `scripts/mqtt/test_600mw_runtime_forecasting_mqtt.py`
- `scripts/mqtt/test_600mw_runtime_fastapi_mqtt.py`

These checks cover runtime feature construction, MQTT-shaped messages, direct frozen-model inference, the FastAPI forecast interface, and controlled MQTT replay to PostgreSQL persistence. The source contract is checked by `scripts/integration/validate_600mw_runtime_source_contract.py`.

## FastAPI service

The application is `scripts/api/main.py`. It loads the 600 MW forecast models, decision engine, and PostgreSQL storage helper.

| Method | Endpoint | Implemented behavior |
|---|---|---|
| GET | `/health` | Reports API service status. |
| GET | `/models` | Reports model names, horizons, feature counts, and supported domains. |
| POST | `/forecast` | Accepts `{"features": {name: number}}` and returns `power_2min`, `power_10min`, and `power_30min`. |
| POST | `/decision` | Evaluates a 600 MW feature set and returns a decision level and action. Any other feature schema is refused with 422. |
| GET | `/runtime/latest` | Reads the latest configured measurement from PostgreSQL. |
| GET | `/predictions/latest` | Reads the latest three configured forecast predictions from PostgreSQL. |
| GET | `/runtime/series` | Reads the newest replay's measured generator power from PostgreSQL with the forecast made for each moment and the signed residual (`tag=power`, `last=1..720`). Read-only. |
| GET | `/system/status` | Whether the database answers and whether new replay rows are being stored. |
| GET, POST | `/research/session`, `/research/session/end` | Unlock or lock the Research pages with the passcode (see below). |
| GET, POST | `/decision/reviews` | A signed-in operator's answer to a stored decision event, kept in a local review log. Never a command. |
| GET | `/outage-risk/*`, `/lineage/*`, `/virtual-sensors/*`, `/contract/*` | Read-only results of the studies in `reports/`, the run and claims register, and the data contract. |

`docs/API_CONTRACT.md` and `GET /contract/routes` list every route with the origin of each field (measured, derived, status or context).

The `/forecast` handler performs model inference in process and does not access PostgreSQL. PostgreSQL is used by the MQTT subscriber for persistence and by the latest-record API endpoints for reads.

From the repository root, a local API process can be started with:

```powershell
python -m uvicorn scripts.api.main:app --host 127.0.0.1 --port 8000
```

`start_api.ps1` runs the same command with the Python on PATH and binds to loopback by default (`-BindHost 0.0.0.0` listens on every interface). The API no longer needs the GPU libraries or WSL.

## PostgreSQL integration

The configured database name is `ai_scada`. The current integration uses these reference tables: `plants`, `data_sources`, `equipment`, and `parameters`. Runtime data is stored in `measurements` and `ai_predictions`.

The 600 MW MQTT subscriber persists the replay's raw power output as a measurement and the successful +2, +10, and +30 minute forecasts as prediction rows. PostgreSQL currently contains replay or reference integration data; it is not a source of live plant telemetry. The validated 600 MW runtime feature input comes from the historical replay, not from a complete set of PostgreSQL SCADA tags.

Database settings use these environment variables, matching `scripts/integration/postgres_scada_reader.py` and the PostgreSQL storage helper:

- `AI_SCADA_DB_HOST` (default `localhost`)
- `AI_SCADA_DB_PORT` (default `5432`)
- `AI_SCADA_DB_NAME` (default `ai_scada`)
- `AI_SCADA_DB_USER` (default `postgres`)
- `AI_SCADA_DB_PASSWORD` (required when PostgreSQL authentication requires it)

### Windows PowerShell

```powershell
$env:AI_SCADA_DB_HOST="localhost"
$env:AI_SCADA_DB_PORT="5432"
$env:AI_SCADA_DB_NAME="ai_scada"
$env:AI_SCADA_DB_USER="postgres"
$env:AI_SCADA_DB_PASSWORD="<your-password>"
```

### WSL

When PostgreSQL runs on Windows, WSL may need to use the Windows gateway address instead of `localhost`. Check the gateway with `ip route show default`, then set it as the host:

```bash
export AI_SCADA_DB_HOST="$(ip route show default | awk '{print $3}')"
export AI_SCADA_DB_PORT="5432"
export AI_SCADA_DB_NAME="ai_scada"
export AI_SCADA_DB_USER="postgres"
export AI_SCADA_DB_PASSWORD="<your-password>"
```

The root `.gitignore` excludes `.env` files. The Python code does not automatically load a `.env` file; export the variables in the shell or configure them in the process manager. Do not commit database passwords.

## Decision support

`scripts/decision_support/decision_engine.py` returns decision levels and actions based on the supplied anomaly state and persistence count:

- `NORMAL` → Level 1 (`AUTOMATIC` action label)
- `ANOMALY` → Level 2 (`APPROVAL_REQUIRED`)
- persistent anomaly count of 3 or more → Level 3 (`HUMAN_ONLY`)
- `INSUFFICIENT_HISTORY` or `UNAVAILABLE` → Level 2 (`APPROVAL_REQUIRED`)

Level 1 is an API decision result. No code path here sends control commands to plant equipment. The API reports anomaly assessment as unavailable because no anomaly detector is bundled; the engine acts on an anomaly state supplied by the caller.

## Removed: HAI 23.05 security work

The HAI 22.04 and 23.05 datasets and everything built on them were removed from this repository on 2026-11-22 (owner's decision): the Candidate C Isolation Forest, the temporal attack classifier, their scripts, models and data, the `/anomaly` route and the HAI branch of `/decision`. HAI is a lab-scale ICS testbed with scripted attacks, which is not the plant-fault or outage question this project asks, and its results (validation F1 about 0.235 and 0.197 for the detector; zero at the fixed 0.5 threshold for the classifier) did not support a detector claim. The files are kept outside the repository; git history still holds the committed versions until it is rewritten.

### Research passcode

The Research data routes answer only with a token from the Research passcode, because they show the project's confidential results. `/health`, `/system/status` and the session routes stay open. Set the passcode once on the machine that runs the API:

```powershell
python -X utf8 -m scripts.api.research_lock set
```

`status` says whether one is set and `clear` removes it. Only a hash is stored. The token lives in the browser tab's memory: leaving the Research pages, reloading or pressing Lock asks for the passcode again.

## Simulated plant

`scripts/simulator/` steps a virtual steam unit four times a second: boiler, drum, superheater spray, a single-expansion turbine, generator, condenser and feed pump, with IF97 steam properties. `docs/simulator_physics.md` lists the equations and assumptions. It is an educational simulation, not a validated digital twin of the real unit. Six PI loops run in AUTO or MANUAL; alarms and trips use fixed limits. History is kept in the simulator's own SQLite files.

The steam-property hot path runs in Rust when the optional `ai_scada_steam` module from `rust/steam` is installed (`pip install ./rust/steam`, needs a Rust toolchain). Without it, the Python falls back to `iapws`.

**AI layers.** Each one was trained and tested by a protocol in `config/` declared before its data was made, and is shown only where it passed:

1. **Forecasts** (`forecast.py`): eight process values at +2, +10 and +30 minutes by the research page's linear-regression recipe. Where a value and horizon did not pass its test, the screen shows persistence and says so.
2. **Machine health** (`outage_ai.py`): remaining service time and outage chance in 7 and 30 days for six wearing machines, trained on simulated lives (`lives.py`).
3. **Decision support** (`advice.py`): maintenance proposals that an operator accepts or rejects. Nothing is sent to the plant by the AI.

Results are in `reports/simulated_forecast/` and `reports/simulated_lives/`. They say nothing about a real machine.

**Operator accounts.** A command needs a signed-in account. OPERATOR runs the unit; INSTRUCTOR can also inject faults and change time speed and wear. Accounts are managed on this computer:

```powershell
python -X utf8 -m scripts.simulator.access add <id> "<name>" OPERATOR
```

`list`, `password`, `role`, `disable`, `enable` and `remove` do the rest. Passwords are asked for, never passed on the command line.

## React frontend

`frontend/` is a Vite, React and TypeScript dashboard. The top bar switches between the simulated plant and Research.

- **Simulated plant:** Plant (3D and drawing views), Controls, Trends, Forecasts, Machine health, Alarms and log, Fault injection and Details. Trends shows any number of tags, three charts per row. Charts on Trends and Forecasts, the range bars on Machine health and the alarms on Alarms and log open a large view when clicked.
- **Research:** Plant overview, Load forecast, Alarms and decisions, Sensor cards, Outage risk, Lineage and Details, behind the Research passcode. They read the replay API every 10 seconds (60 for slow-changing results). Values come from historical replay, not live SCADA.

```powershell
cd frontend
npm run build   # type check and production build
npm run lint
```

`VITE_API_BASE_URL` and `VITE_SIM_BASE_URL` point the dashboard at another API or simulator address.

## Validation and testing

The repository's validation work covers:

- standalone runtime feature-builder and replay-adapter validation
- MQTT feature-adapter validation
- MQTT-to-frozen-model inference validation
- MQTT-to-FastAPI forecast validation
- controlled MQTT replay to PostgreSQL persistence validation
- 600 MW runtime source-contract validation

The 600 MW MQTT checks use a local broker and the historical publisher. Start the broker if needed, start the selected subscriber or validation script, and run the replay publisher separately. The subscriber tests wait for MQTT messages; they do not launch the publisher. Database-backed validation additionally requires the PostgreSQL environment variables above.

Results of the studies in `reports/` can be checked without the outside data:

```powershell
python -X utf8 -m scripts.provenance.repro_check --tests
```

It checks the raw-file hashes, the claims register, the settings-file hashes recorded in each report and the whole test suite. `docs/REPRODUCE.md` has the command for re-running each study and what each check does and does not prove.

## Repository structure

```text
config/                              Project paths and forecasting configuration
data/
  raw/                               600 MW, Steam Generator, and UCI CCPP source data
  features/                          Model feature data
  integration/                       Runtime contracts, replay input, validation reports
models/
  forecasting/600mw/                 Frozen forecast models and feature manifest
frontend/                            React dashboard
reports/                             Published study results and the simulated-plant AI tests
rust/steam/                          Optional Rust port of the simulator's steam-property hot path
docs/                                API contract, model and sensor cards, datasheet, reproduction guide
scripts/
  api/                               FastAPI application and Research passcode
  simulator/                         Simulated plant service, AI layers and operator accounts
  outage_risk/, virtual_sensors/,
  forecasting_eval/, provenance/     Studies behind reports/ and the reproduction check
  database/                          PostgreSQL storage and database checks
  decision_support/                  Decision engine
  inference/                          Forecast inference code
  integration/                        Runtime adapter, feature builder, and contracts
  mqtt/                              Replay publisher and MQTT subscribers/tests
  cleaning/                           Data cleaning
  dataset_creation/                   Dataset and target construction
  inspection/                         Raw-data inspection
  modeling/                            Forecast model validation and freezing
  processing/                          Dataset and artifact utilities
  validation/                          Validation report generation
README.md
requirements.txt
```

The root `.gitignore` excludes generated content under `data/` while allowing `data/raw/**`. A clean checkout may need the required local feature data and model artifacts before the API and inference workflows can load them.

## Setup

The workspace has been used with Python 3.11; the repository does not declare a formal Python version constraint.

```powershell
python -m venv .venv
.venv/Scripts/Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`requirements-lock.txt` pins the exact versions the checks in `docs/REPRODUCE.md` ran with (Python 3.11.9, Windows); use it instead of `requirements.txt` to match them.

The requirements cover the implemented Python API, frozen model inference, data preparation and validation, PostgreSQL access, and MQTT replay integration. The MQTT subscriber uses the Paho MQTT 2.x callback API. CUDA, PyTorch, CuPy, and cuDF are not required by the documented runtime path; GPU experiments are separate from the supported runtime dependencies.

## Limitations and current status

- The MQTT publisher is a historical replay/test source, not live plant SCADA.
- PostgreSQL holds replay or reference integration data; this does not demonstrate live SCADA ingestion or a complete 71-variable PostgreSQL source.
- The 600 MW forecasting models are frozen and infer from exactly 119 runtime-built features; runtime retraining is not implemented.
- No anomaly or fault detector is bundled. The decision engine acts on an anomaly state supplied by the caller.
- Decision support returns a level and action label. It does not autonomously control plant equipment.
- The dashboard's Research pages show replay-backed data, not verified live physical SCADA ingestion. The header's database and replay-feed status come from `/system/status`; the MQTT broker itself is not tested.
- The simulated plant is an educational model with assumed controls, limits and wear. Its AI results come from simulated failures only.

## Licence

The code in this repository is released under the MIT licence (see `LICENSE`). The licence covers the code only. Data files under `data/raw/` keep their own terms, which are listed in `docs/DATASHEET.md`; the 600 MW workbook has no recorded licence, so do not redistribute it on the strength of the MIT licence.

Results under `reports/outage_risk/` are calculated from third-party data and carry its attribution. Elia open data (Elia Transmission Belgium SA, ODS202 and ODS039) is licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/); the figures here are modified from it. Contains BMRS data © Elexon Limited copyright and database right 2025-2026 (https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/). The licence notes, and what is still unconfirmed, are in `docs/DATASHEET.md`.
