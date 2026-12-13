# AI-SCADA launch copy

Post after the repository is public. Check that the links and badges load while signed out. The demo GIF is optional.

## GitHub About

```text
A 600 MW steam-plant digital twin with Rust IF97 physics, a 3D/2D SCADA dashboard, advisory AI and reproducible benchmarks.
```

## GitHub topics

```text
digital-twin, scada, power-plant, fastapi, react-three-fiber, pyo3, industrial-ai, isa-101
```

## LinkedIn

What should a power plant dashboard show when a meter stops updating?

I built AI-SCADA to explore that question in a simulated 600 MW steam plant. Freeze the transformer’s export meter and the dashboard flags the stale reading and hides the loss estimates that depend on it. AI can recommend a review. Only an authorized operator can change simulator controls.

I moved the IF97 steam calculations from Python to Rust and exposed them through PyO3. The Python implementation still runs as a fallback and gives me a reference for testing the Rust results.

The forecasting benchmark taught me just as much. Across three chronological splits, Ridge cut 10-minute RMSE from 11.68 to 10.82 MW. At two minutes, simply holding the last reading beat every candidate. No model won at all three horizons, so I kept the frozen models unchanged.

Try the simulator and explore the results on GitHub.
https://github.com/sandeepklr12345-gif/ai_scada

#SCADA #DigitalTwin #Rust #IndustrialAI

## Hacker News

**Title**

Show HN: AI-SCADA – A simulated 600 MW steam plant with a 3D operator console

**URL**

https://github.com/sandeepklr12345-gif/ai_scada

**First comment**

I built a steam-plant simulator to test what an operator can still trust when a reading goes stale. Try freezing the transformer export meter. The console hides the affected loss estimates, and you can inspect the alarm history. AI has no control path.

The simulator runs in Python with an optional Rust IF97 module exposed through PyO3. Docker Compose builds the Rust module and starts the simulator, FastAPI service and React dashboard. The demo needs no external database or private dataset.

The separate historical forecasting study uses three chronological splits. None of the candidates beat holding the last reading at all three horizons. I included the fold results and input hashes. Rerunning that study requires a one-week workbook I can’t redistribute.

How would you distinguish a normal load ramp from a persistent anomaly without flooding the operator with alerts?
