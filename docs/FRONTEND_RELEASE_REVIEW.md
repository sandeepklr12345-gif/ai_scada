# Frontend release review

Stage 8 is a review candidate based on [Stage 7](https://github.com/sandeepklr12345-gif/ai_scada/pull/22). Hold promotion until the remaining checks below have evidence. All plant data comes from the simulator. Explorer and Operator affect presentation only. AI advice and recorded exercises have no command authority.

## Findings and fixes

| Observation | Change | Evidence |
| --- | --- | --- |
| Escape from a tour inspection moved focus to the 3D selector. | Keep the original Inspect button and restore focus on Escape or Close. | Reproduced in a browser. Both close paths pass the workspace test. |
| The hidden status text extended a 720 px desktop page to 1,003 px, allowing the header to scroll away. | Position the status relative to its own heading area. | The candidate measured 720 px at 1280 × 720, with the overview scrolling inside the shell. |
| At 390 px, the canvas began below the first screen. | Tighten status spacing, move recorded exercises below the running plant and combine the tour and inspection hints. Keep the recording links visible on disconnect. | Tested the disconnected and restored states with the compact menu. Repeat the phone measurements on the final build. |
| Wide drawings needed an accessible horizontal scroll target. | Give live and recorded drawings distinct region names and keyboard focus. | The workspace test checks the live drawing. Verify arrow scrolling on touch and keyboard devices. |
| Seeking reset the selected chart, obscuring comparisons. | Retain the chosen metric when available. Reset returns to the initial chart. | The replay test follows the loss residual across the meter gap and recovery. |

## Local checks

- Strict frontend lint, generated tokens, 174 contrast pairs, 96 frontend tests in 14 files, TypeScript and Vite passed. The production bundle scan found no gallery or local review markers.
- The Python run used a separate checkout of the unchanged Stage 7 backend. The UCI workbook matched the original SHA-256 manifest. Checksums, 65 claims, 18 protocol hash comparisons across 20 reports and 14 cited run IDs passed. Pytest reported 911 passed, one skipped and one warning about CPU detection.
- Compose configuration passed. Local Docker engine access was unavailable. Confirm standalone startup without the private workbook on the PR.
- The offline dependency cache lacked a package. Comparison builds reused installed dependencies with the same lockfile. Verify a fresh dependency installation separately.

## Performance observations

The comparison used the same Windows browser at 1280 × 720 and a fixed, read-only simulator snapshot from seed 7 at a 440 MW target. The original local pre-redesign build was `808bdb0`. The review build used the Stage 8 layout before the final welcome text edit. These are individual observations in milliseconds, with different routes and startup conditions.

| Build | First Home reading | 3D ready | 3D to List |
| --- | ---: | ---: | ---: |
| Original | 513, 216, 172 | 7,507 | 73 |
| Stage 7 | 216, 478 | 1,338, 1,244 | 382 |
| Stage 8 preview | 425 | 1,475 | 376 |

The first reading was generator output on the original Home and net export on the redesigned Home. Original scene time includes navigating from Home to Plant. The redesigned Home loads 3D directly. The observer sampled the first frame with a numeric reading, a canvas without the loading message, and an equipment list following a List click. The original List measurement had more settling time. The sample cannot establish a speedup. Investigate the slower List switch before release.

Repeat five times per build with the same snapshot, browser, viewport, zoom, graphics settings and cache policy. Open Plant directly on both builds for scene timing. Allow the same settling time before pressing List. Report the median and range, including failed renders. Keep timing instrumentation out of the production bundle.

## First-time visitor trial

Use five new visitors, one at a time, in a fresh guest session. Start on Home with no tour running. Give each prompt separately, allow 60 seconds per task and avoid pointing out controls. For task three open the [meter failure exercise](GUIDED_LEARNING.md) at the event. Return to the simulated plant before task four.

| Prompt | Observer scoring rule |
| --- | --- |
| How much power is leaving this plant? | Identifies net export and its MW value. |
| Can you find the transformer and tell me what it does? | Selects it and explains that it raises voltage for transmission. Record time to first equipment selection. |
| What happened to exported power when this reading disappeared? | Identifies a stale meter and describes the value as unknown. Record any interpretation as zero. |
| Where would you look for an alarm and its history? | Locates Alarms and the investigation or trend view without issuing a command. |

Record anonymous participant number, device, seconds and outcome per task, first selection time and any confusion. Mark assistance separately. The target is at least four independent completions per task within 60 seconds and zero interpretations of missing power as zero. No participant results have been collected.

## Remaining release checks

- [ ] Repeat the candidate at 320, 390, 768, 1024, 1280 and 1440 px and 200% browser zoom in both themes. Check four readings, alarm visibility, menu focus, keyboard scrolling, inspector dismissal, reduced motion and drawing fallback. Check that only labelled regions scroll sideways.
- [ ] Run the visitor trial above and repeat the performance comparison under matched conditions.
- [ ] In an isolated simulator, review critical sound with two tabs, blocked audio, silence, acknowledgement, reconnect and recurrence. Confirm warnings and recordings remain silent. Check that live monitoring resumes without replaying old alarms.
- [ ] Confirm guest restrictions, operator emergency access, instructor restrictions, audit continuity and stale telemetry after retargeting the stacked branches. Stop promotion on any safety regression.
- [ ] Verify a fresh checkout with Git LFS, clean dependency install, independent Docker startup and all required PR checks. After an approved merge, verify the main run and refresh launch media against the shipped UI.
