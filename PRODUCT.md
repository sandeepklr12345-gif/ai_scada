# Product

<!-- impeccable:product-schema 1 -->

Written 2026-11-26 from the repository. The owner has not yet answered the audience question; every line marked **(inferred)** is a reading of the repo, not a confirmed answer.

## Platform

web

## Users

- **(inferred)** Two audiences share one interface: a visitor who is shown the project as a demo (a reviewer, an examiner, a hiring manager) and who has no power-plant background, and a person who plays the plant operator in that demo.
- **Open:** which of the two the front page serves first. The owner has been asked twice.

## Product Purpose

AI-SCADA shows a coal-fired power unit and an AI that reads it.

- The **simulated plant** (`scripts/simulator`) runs a virtual unit with control loops, alarms, trips, injected faults and wearing machines. An operator can start, stop and change load.
- An AI estimates how long each wearing machine has left and proposes maintenance. **The AI proposes; the operator decides. The AI never moves a valve.** An answer to a proposal is written to the log and changes nothing in the plant.
- A second, older part replays stored data from a real 600 MW unit and from public outage data (Elia, Elexon, CEA, NETL). Its forecasts, alarms and outage-risk results come with stated limits.

## Positioning

- **(inferred)** It is honest about what is simulated and what was measured, and every AI result carries the limit that applies to it. The simulated plant is labelled as simulated. A result that failed its declared test is reported as failed.

## Operating Context

- The services run locally: the API on 127.0.0.1:8000, the simulator on 127.0.0.1:8001 and the dashboard on localhost:5173.
- There is no hardware. Everything is stored or replayed data, or the simulator (owner decision, 2026-11-25).

## Capabilities and Constraints

- The simulator's state, tags, series, health, alarms, events and command log are read through HTTP GET. Commands go only to the simulator, under an operator name.
- The machine-health AI was trained and tested on simulated failures only. It says nothing about a real plant.
- The replay API serves stored rows only. The UI cannot move the replay feed.

## Brand Commitments

- Simulated values are never shown as measured, and the notice that the plant is simulated is always visible.
- The visual system for the redesign is `frontend/DESIGN.md` (draft, 2026-11-26).

## Evidence on Hand

- The live simulator and its stored run, the replay database, the research reports and the claims register in the repo.
- **Absent:** users, testimonials and field results from a real plant. These must never be invented.

## Product Principles

1. Say what it means. Main screens use plain words, and the research detail stays in the research section.
2. Normal looks quiet. Colour appears only when a person should look.
3. The person decides. The AI's output is a proposal, never an action.
4. Never blur simulated and measured.
