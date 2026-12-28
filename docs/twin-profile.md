# Plant renderer comparison

Both captures use the original home pose at (27, 26, 30), target (0, 8.4, −0.8), vertical FOV 42°, the same CSS tokens and a 1920 × 1080 canvas. The lower edge intentionally retains the original crop. Use **Fit yard** for a wider view.

| Main at 2468e20 | Upgraded daylight, High |
| --- | --- |
| ![Original thermal plant](media/twin-before.png) | ![Upgraded thermal plant](media/twin-after.png) |

## Local observations

Edge headless, ANGLE Direct3D 11, Intel UHD Graphics. The High setting rendered at device pixel ratio 1 in this session. Low used 0.75, giving a 1440 × 810 buffer. Avoid comparing Low as equal-resolution output.

| Metric | Main | High, final run | Low |
| --- | ---: | ---: | ---: |
| Average FPS over 60 frame intervals | 32.92 | 32.77 | 52.63 |
| First observed rendered frame from navigation, ms | 3030 | 3130 | 4276 |
| Renderer calls | 1127 | 1082 | 722 |
| Triangles | 160986 | 162010 | 93522 |
| Resident geometry count | 751 | 187 | 187 |
| Texture count | 9 | 15 | 12 |
| Sampled JS heap, decimal MB | 24.75 | 17.17 | 19.33 |

High reduced geometry allocations and calls while adding textures and triangles. Frame rate was essentially flat in the final comparison. A separate isolated upgraded run reached 38.72 FPS with a 6339 ms first frame. An overlapping workload produced 21.59 FPS. Startup, heap and short-run throughput vary with caching, garbage collection and system load. No RTX 4050 run or VRAM measurement was available. The 60 FPS goal is unverified.

## Measurement scope

A local Vite production harness mounted ThermalPowerPlant directly with no selection, grid payload, HTML labels or API traffic. It used the default illustrative animation. CSS theme tokens were embedded with the bundle. Screenshots came from canvas.toDataURL after the fourth rendered frame in a separate capture run. Timing used a real-time browser clock, independent of capture. A requestAnimationFrame observer waited for renderer.info.render.calls to become positive, recorded performance.now(), timed intervals 5 to 65, then read renderer.info.render, renderer.info.memory and performance.memory.usedJSHeapSize with precise memory reporting. These are renderer observations, not end-to-end dashboard latency, a sustained interaction benchmark or GPU memory bytes.

## Validation and remaining work

The isolated frontend production build and lint passed. Vitest passed 98 tests across 15 files, including missing temperature, zero, clipping and stale export-meter checks. Source files came from the pinned GitHub revision with local installed dependencies. No backend or simulator changes were made. Full operator walkthroughs against a running simulator, hardware-specific tuning and long-session leak tests remain open.

The existing tower vapour is instanced. Raymarched volumes and light shafts were deferred to keep alarms legible and avoid unmeasured cost. Distance-based detail switching is limited to tray rungs. Sections load on demand and use simplified geometry with explanatory labels. They do not trace fluid dynamics or winding fields. No manufacturer drawings, physical telemetry or new AI estimates are implied.
