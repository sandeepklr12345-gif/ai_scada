# UI pilot: facilitator guide

A pilot, not an operator study. About 5 people answer 4 questions each on the redesigned dashboard, two questions with the
Overview showing the 2D drawing (condition A) and two with the 3D scene (condition B). It screens two things: whether the origin
chips and the inspector let a reader tell measured from computed values, and whether the 3D scene slows anyone down or misleads
them. With 5 people it cannot show that 3D helps, and it says nothing about operators or real plant use.

The settings are in `config/ui_pilot_protocol.json` (declared 2026-11-24 22:16 UTC, SHA-256 `e8aec073a559fe0bb546fb3fdd91f74c9e66d118e6b4151122a1020be4d58f12`, built on frontend commit `dd751e4`; amended twice: A1 at 2026-11-25T14:42:12+00:00, build `192bd76`, SHA-256 `07e8cc90a35f533bf67ec7cac5b3bd762bce0c165a5ca7923b3a501db3cf34c3`; A2 at 2026-11-25T14:57:52+00:00, build now `2db2f94`, SHA-256 now `ee87295353979f63ae986b05c7ad3942eb3840d786268a1f08e8ea4c1a2595a1`; a further change is another amendment). The tool is
`scripts/ui_pilot/pilot.py`; its tests are `scripts/ui_pilot/test_pilot.py`. Results go to `reports/ui_pilot/` (a number per person, no names).

## Before the first person (owner)

1. Read `config/ui_pilot_protocol.json`, especially `differences_from_spec`, `rule_3d` and each task's `correct_if`. It is declared, so a change is an amendment: add an entry to `amendments` by hand with the date and the reason, before the first person.
2. Choose the people. Not anyone who built, designed or reviewed these screens. Check whether your institution needs an ethics check; this repository cannot decide that.
3. Dry run with the real API (not the mock). Done once on 2026-11-25 by the build, see "Dry run" below; do it again on the machine and screen you will use. Start the API, start the dashboard (`npm --prefix frontend run dev -- --port 5173 --strictPort`), open `http://localhost:5173/#/overview`, and walk T1 to T4 yourself. If `python -X utf8 scripts/ui_pilot/pilot.py key --api <api>` prints any `problems`, settle them first.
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

Declared but not run with people. The dry run below was done by the build, not by a person seeing the screen for the first time, so it says the answers can be found and match the key; it says nothing about how long a person takes. No person has taken part. The pilot cannot say anything about operators, and with 2 to 3 people per cell it cannot support a claim about 3D.

## Dry run against the real API (2026-11-25, by the build)

Real API on 127.0.0.1:8000 (PostgreSQL behind it, GET routes only, nothing written), dashboard on 5173, 1920x1080, dark theme. The key command printed no problems and no file was saved.

| Task | Where the answer is | Matches the key |
|---|---|---|
| T1 | Overview, Generator panel: Power output 474.7 MW with the MEASURED chip | yes, measured |
| T2 | Overview, Generator panel: Forecast, 30 min 436.2 MW and "Not shown to beat holding the last value at 30 min" | yes, last measured value held flat, not shown to beat it |
| T3 | Outage Risk names run `20261119T100525Z-79156adb`; Lineage lists it with 8 claims citing it | yes |
| T4 | Sensor Cards, Unit 2 tab: Turbine energy yield NOT READY, no candidate passes both criteria | yes, not usable |

Both conditions were opened (Drawing and 3D); in both, T1 and T2 are answered without leaving the Overview. All 11 routes the dashboard reads, `/runtime/series` (first time its SQL ran on PostgreSQL, 0.3 s, 120 points) and `/runtime/raw` returned 200. No failed requests in 18 s of polling (one round of 9 routes every 4 s).

What a person might trip on. Items 1 and 2 were fixed afterwards in frontend commit `192bd76` and written into the protocol as amendment A1 (2026-11-25T14:42:12+00:00); the text below is what the dry run saw before the fix:

- The Overview shows two replay times two minutes apart: 05:58:08 for power, forecasts and the inspector (stored measurement), 06:00:08 for the other strip tags (raw replay row). The collapsed "All tags in the latest replay row" list therefore shows Power output 468.278 MW, not 474.7. Both are MEASURED, so T1's answer is the same, but a person who opens that list sees two different power numbers.
- The Unit 1 card, the first tab of Sensor Cards, opens with the API's sentence "No estimate is computed. At least one candidate passed both declared criteria (see sensors[].passing)...", which reads as a contradiction and names an API field. T4 asks about Unit 2, which is one tab over.
- The Overview picture follows the last choice stored in the browser, so the facilitator must set Drawing or 3D before every task (not changed; the guide already says so).

After the fix (same API, same day): the Overview says under the readouts that Generator power is the stored measurement at 05:58:08 and the other readings are from the replay row at 06:00:08, 2 min later, and the all-tags list says the same from its side. The Unit 1 card reads "1 of 18 candidates passed both declared criteria: air_preheater/H2/ridge. A pass is only a consistency check...". `pilot.py key --api` printed no problems and the same key for T1 to T4.
