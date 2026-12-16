# Guided learning

Choose **Start tour** on the live plant for a guided introduction. To explore a recording without signing in, look below the running plant for **Demo mode** and **Practice scenarios**. When the simulator is unavailable, both links appear below the four readings. You can also use **Menu → More tools → Demo mode** or **Menu → Simulation Lab → Practice scenarios**. Opening a recording pauses live monitoring in this tab. Return to the live plant to check its current status.

## Explore the live plant

The seven stops cover the overview, boiler, turbine, generator, transformer, grid delivery and AI monitoring. Move at your own pace and inspect equipment at any stop. Selecting equipment leaves the camera under your control. Use **List** to pick a machine with the keyboard. Press Escape in the inspector to return to the button that opened it.

Autoplay advances every 12 seconds when enabled. Inspection, a critical notice, hiding the tab or a reduced-motion preference stops automatic progress. The browser saves the tour position locally. Resuming is optional and never changes the startup route.

## Show the plant in two and a half minutes

Open `#/demo` and press **Play** or select a chapter. The demo uses the meter failure recording in real time, with one sample every five seconds. Inspect a machine to pause, then choose **Follow chapter** to restore the chapter selection. Drawing and list views work without WebGL.

| Time | Chapter | What to look for |
| --- | --- | --- |
| 0:00 | Overview | Compare net export with customer demand. |
| 0:20 | Flow | Follow steam through the turbine to the generator and transformer. |
| 0:55 | Fault | Export becomes unavailable while generation continues. |
| 1:25 | AI advice | A deterministic freshness rule explains why a stale meter cannot establish leakage. |
| 2:00 | Recovery | Export returns. The missing interval stays blank through the end at 2:30. |

## Try the five exercises

Open `#/practice`. Each exercise plays 31 samples over 30 seconds. The chart and sample table show elapsed **plant time**, which advances faster than playback. Select a reading to chart it. Moving the slider keeps that reading selected when available. Use **Jump to event** for the first affected sample or **Review outcome** to answer the question. **Reset** rewinds only the current exercise.

| Recording | Seconds per sample | Evidence in plant time |
| --- | ---: | --- |
| `demand-7b6de802a2d7` | 5 | Demand rises from 360 to 468 MW in ten steps from 30 to 75 s. The target remains 440 MW. |
| `heat-5d00f6d3b6e0` | 20 | Increased winding resistance first affects the sample at 120 s. At 600 s the winding reaches 119.6 °C with four cooler groups running. |
| `meter-fd0c0c48d67e` | 5 | The last fresh reading is at 50 s. Export and the loss residual are absent from 55 s through 115 s. Fresh readings resume at 120 s. |
| `line-31fdfbd9ea3c` | 2 | Circuit A is unavailable at 12 s. The corridor trips by 40 s. Both circuits are available at 52 s. |
| `stop-f4f1afca7b85` | 5 | At 30 s the first recorded cause is an operator emergency stop. The breaker is open while the turbine is coasting. |

## Verify the recordings

The replay reads bundled samples, has no command path and keeps recorded warnings separate from live alarms and sound. The advice chapter explains a rule using recorded data. It makes no live model request. Switching sources discards playback and quiz state.

Run the following from the repository root with the simulator environment installed. The first command validates the shipped recordings. Run the second only to regenerate them, then review the diff and rerun the test.

```sh
python -X utf8 -m pytest -q scripts/simulator/test_record_lessons.py
python -X utf8 -m scripts.simulator.record_lessons
```

The offline recorder uses private simulator engines with seed 7 and an initial load of 440 MW, or 580 MW for the heat run. Only the demand exercise temporarily scales the three zone requests, adding 3% of baseline demand per step inside the recorder. No running service is required. Run IDs include the first 12 hexadecimal digits of the SHA-256 digest of each sorted-key JSON frame list. Review changed IDs, timings, numerical explanations and tests together whenever simulator outputs change.
