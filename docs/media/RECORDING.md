# Record the 45-second AI-SCADA demo

The [README demo](demo.gif) pairs the project's 3D scene and operator panels with annotated telemetry from a 45-second simulator run. It uses one snapshot per simulated second. The export meter goes stale at 17 seconds and recovers at 27 seconds. Shutdown begins at 35 seconds.

Use a fresh local simulator at 1× speed and a WebGL browser. Sign in as an [instructor](../../README.md#operator-accounts) before recording. Capture only the dashboard, keep the simulation notice visible and crop out account details. AI stays advisory throughout.

1. **0–15 s · Follow the power.** Open **Plant → 3D**. Pan from the generator to the step-up transformer. Select the transformer and hold the input and export readings in view long enough to see them update.
2. **15–30 s · Lose a reading.** On **Faults**, click **Inject** beside **Transformer export meter stops updating**. Return to **Plant**, select the transformer and show **Export meter stale** where the export and loss values were. Clear the fault on **Faults**.
3. **30–45 s · Show the interlock.** Open **Controls** with the unit running. Show the Load loop in **AUTO**, where direct output entry is hidden. Click the simulated unit’s **Stop** button. During shutdown, hover over the disabled **MANUAL** switch and hold on the sequence explanation. Leave the output untouched.

Export at 1,280 px wide and 10–12 fps as `docs/media/demo.gif`. Check the loop for legible readings and private details before replacing the GIF. The [README](../../README.md) embeds it directly.
