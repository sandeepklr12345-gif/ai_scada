# AI-SCADA

[![CI](https://github.com/sandeepklr12345-gif/ai_scada/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/sandeepklr12345-gif/ai_scada/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Follow steam from the boiler to the grid in a **600 MW power plant simulator**. Explore the 3D equipment, read the instruments and see how an operator responds when a meter stops updating.

![Animated tour of the current 3D plant, generator bus and transformer cutaway. The export trace breaks when the meter freezes, resumes after recovery, and the load loop stays in AUTO during shutdown.](docs/media/demo.gif)

**45-second annotated replay** · At **00:17**, the export meter freezes while power still reaches the transformer. Watch for the gap in the chart. Plotting zero would imply a blackout.

[Offline rendering and transcript](docs/media/RECORDING.md) · [Actual dashboard screenshot](docs/media/twin-after.png) · [3D performance measurements](docs/twin-profile.md)

<a id="quick-start"></a>

## 2-Minute Quickstart

From the repository root, run

```sh
docker compose up --build
```

Open [the dashboard](http://127.0.0.1:5173) and choose **Home → Explore the plant → 3D**. Select the **step-up transformer** and open **Explore internal parts**. You can look around without signing in.

The first build compiles Rust and can take longer than two minutes. Subsequent starts use `docker compose up`. The simulator runs without the historical workbook or a GPU.

<a id="operator-accounts"></a>
<a id="docker-alternative"></a>
<a id="research-passcode"></a>
<a id="postgresql"></a>

[Run without Docker](docs/REFERENCE.md#on-this-computer) · [Operator accounts](docs/REFERENCE.md#operator-accounts) · [Docker setup](docs/REFERENCE.md#docker-setup-and-state) · [Research access](docs/REFERENCE.md#research-passcode) · [PostgreSQL](docs/REFERENCE.md#postgresql)

<img src="https://raw.githubusercontent.com/sandeepklr12345-gif/sandeepklr12345-gif/58e17ee3f0b63732ab9feb02069dbad16c84ff58/metro/routes/grid.svg" width="100%" alt="" />

## Where the power goes

![The boiler sends steam to the turbine. Its shaft drives a 21 kV generator. The transformer steps voltage up to 400 kV for the grid. The condenser returns water to the boiler.](docs/media/steam-to-grid.svg)

The [physics engine](docs/simulator_physics.md) advances in one-second steps on a 4 Hz scheduler. Optional Rust acceleration via PyO3 handles IF97 steam properties. The ISA-101-inspired dashboard shows the same simulated equipment in 3D and 2D.

## Who controls the plant?

```mermaid
flowchart LR
  S["Simulated plant"] -->|Readings| H["Dashboard"]
  S -->|Telemetry| A["AI checks"]
  A -->|Advice only| H
  O["Signed-in operator"] -->|Command| G{"Role and interlocks allow it?"}
  G -->|Yes| S
  G -->|No| R["Command refused"]
```

**Simulation only.** AI has no command path. During shutdown, even an authorised operator cannot switch the load loop to manual. The [walkthrough](docs/AI_SCADA_Project_Report.md#demonstration) shows how to test the interlock.

## Can a forecast beat the last reading?

The separate **Research** workspace uses historical data. The simplest forecast, *persistence*, assumes power stays at its last measured value.

![Mean forecast error across three chronological folds. Persistence wins at two minutes with 3.54 MW, Ridge at ten with 10.82 MW and histogram gradient boosting at thirty with 27.68 MW. Each column has its own scale.](docs/media/forecast-error.svg)

No challenger beat persistence at all three horizons, so the frozen models stayed unchanged. [Model card](docs/MODEL_CARD_unit1_forecast.md) · [Benchmark data](reports/forecasting/delta_benchmark.json) · [Reproduce the studies](docs/REPRODUCE.md)

## Explore further

| Goal | Start here |
|---|---|
| Learn the plant | [Guided tour](docs/GUIDED_LEARNING.md) · [Dashboard guide](frontend/README.md) |
| Run a scenario | [Transformer maintenance](docs/REFERENCE.md#transformer-predictive-maintenance) · [Grid fault and recovery](docs/AI_SCADA_Project_Report.md#grid-demonstration) |
| Review the engineering | [Technical reference](docs/REFERENCE.md) · [Limitations](docs/REFERENCE.md#limitations) · [Project report](docs/AI_SCADA_Project_Report.md) · [Slides](docs/AI_SCADA_Presentation.pptx) |

## Roadmap

Read-only OPC-UA connector · EEMUA 191 alarm shelving and flood suppression · Playwright tests for operator workflows

[MIT licence](LICENSE) for code. [Data terms](docs/DATASHEET.md) vary by source. The 600 MW workbook is excluded.

<details>
<summary>Data credits and licences</summary>

- **Elia** · The outage risk reports adapt Elia Transmission Belgium SA datasets ODS202 and ODS039 under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Elexon** · Contains BMRS data © Elexon Limited copyright and database right 2025–2026. [BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/)

</details>
