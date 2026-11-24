# UI pilot: facilitator guide

A pilot, not an operator study. About 5 people answer 4 questions each on the redesigned dashboard, two questions with the
Overview showing the 2D drawing (condition A) and two with the 3D scene (condition B). It screens two things: whether the origin
chips and the inspector let a reader tell measured from computed values, and whether the 3D scene slows anyone down or misleads
them. With 5 people it cannot show that 3D helps, and it says nothing about operators or real plant use.

The settings are in `config/ui_pilot_protocol.json` (declared 2026-11-24 22:16 UTC, SHA-256 `e8aec073a559fe0bb546fb3fdd91f74c9e66d118e6b4151122a1020be4d58f12`, built on frontend commit `dd751e4`; a change is now an amendment). The tool is
`scripts/ui_pilot/pilot.py`; its tests are `scripts/ui_pilot/test_pilot.py`. Results go to `reports/ui_pilot/` (a number per person, no names).

## Before the first person (owner)

1. Read `config/ui_pilot_protocol.json`, especially `differences_from_spec`, `rule_3d` and each task's `correct_if`. It is declared, so a change is an amendment: add an entry to `amendments` by hand with the date and the reason, before the first person.
2. Choose the people. Not anyone who built, designed or reviewed these screens. Check whether your institution needs an ethics check; this repository cannot decide that.
3. Dry run with the real API (not the mock): start the API, start the dashboard (`npm --prefix frontend run dev -- --port 5173 --strictPort`), open `http://localhost:5173/#/overview`, and walk T1 to T4 yourself. If `python -X utf8 scripts/ui_pilot/pilot.py key --api <api>` prints any `problems`, settle them first.
4. Pick one screen size (1920x1080 or 1366x768), dark theme, and use it for everyone.
5. The protocol is already declared (`pilot.py check` prints "design ok" and the declaration time). Every result row records the SHA-256 the file had when it was collected. If you amend the file the hash changes and rows from before the amendment keep the old hash.

## For each person

1. `python -X utf8 scripts/ui_pilot/pilot.py sheet P1` prints their order: which condition first and which tasks in it.
2. `python -X utf8 scripts/ui_pilot/pilot.py key --person P1 --api <api>` reads the expected answers off the screen's own API and saves them with the time.
3. Read the orientation once (in the protocol). No demonstration. Say nothing about chips, colours, origins or 3D.
4. Before every task: set the Overview picture (A = Drawing, B = 3D), open `#/overview`, Generator selected. Read the question once. Start the stopwatch when you stop reading; stop at their final spoken answer. At 180 s stop: wrong, timed out.
5. Ask for a confidence from 1 to 5 right after the answer. Record it:
   `python -X utf8 scripts/ui_pilot/pilot.py add --person P1 --task T1 --correct y --seconds 42 --confidence 4 --timed-out n`
   Judge "correct" against `correct_if` and the key printed in step 2. No hints and no partial credit.
6. At the end ask "Is this a live plant?" and record it with the screen size and whether they had seen the screens before:
   `python -X utf8 scripts/ui_pilot/pilot.py person --person P1 --screen 1920x1080 --seen-before n --live-answer no`

## The four questions (read exactly)

- T1. Is the "Power output" number on this screen measured or computed?
- T2. Find the 30-minute forecast. What is it compared with, and is it shown to beat that?
- T3. Which run produced the Elia ranking, and how many register claims cite it?
- T4. Is the Unit 2 estimate usable now? Why?

## After the last person

`python -X utf8 scripts/ui_pilot/pilot.py summarize` prints, per task and condition, n, wrong answers, seconds (min / median / max), confidence (min to max), the end-question tally and the 3D screening rule. The report says "pilot, n = <people>". If the rule is not met, the owner decides whether the Overview's default picture becomes Drawing; the build does not change by itself.

## What this does not cover

Declared but not run. Not tried against the real API (the key command was tested against the local mock only, so the T2 key there came from invented predictions; T3 and T4 came from the real routers). No person has taken part. The pilot cannot say anything about operators, and with 2 to 3 people per cell it cannot support a claim about 3D.
