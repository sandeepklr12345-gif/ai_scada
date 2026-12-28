# AI-SCADA in 45 seconds

[Watch the replay](demo.gif) · [View the WebGL dashboard](twin-after.png) · [Back to the project](../../README.md)

The GIF combines offline renders of the project's 3D scene and transformer cutaway with one snapshot per simulated second from the Python engine. The clock, labels and chart are annotations added for this replay. The [browser captures](../twin-profile.md) show the interactive interface and its lighting.

## Replay transcript

| Time | View | What to look for |
|---|---|---|
| 00:00 | Plant | Steam drives the turbine. The generator produces electricity. |
| 00:06 | Generator | Follow the bus from the generator to the transformer. |
| 00:11 | Cutaway | The transformer raises voltage for transmission. |
| 00:17 | Frozen meter | Meter age rises. Transformer input is still available, but export is unknown. |
| 00:27 | Recovery | New readings resume. The chart preserves the ten-second gap. |
| 00:35 | Shutdown | The sequence holds the load loop in AUTO. At 00:36 the simulator refuses MANUAL. |

## Recreate the scenario

For the recorded trace, the simulator starts with `Engine(seed=7, power=440)`. Take an initial snapshot and advance by one second per sample. Before steps 17 and 27, turn `gt_export_meter_stale` on and off respectively. Request `stop` before step 35. After step 36, a `mode` request for `load` in `MANUAL` raises `Refused`.

To record a browser version, use a fresh local simulation at 1× speed with an [instructor account](../REFERENCE.md#operator-accounts). Keep the simulation notice visible and account details outside the frame.

1. **0–17 s** · In **Plant → 3D**, follow the generator bus. Select the transformer and open **Explore internal parts**.
2. **17–35 s** · On **Faults**, inject **Transformer export meter stops updating**. Inspect the stale reading on **Plant**. Clear the fault after ten seconds and show the return of fresh readings.
3. **35–45 s** · On **Controls**, press **Stop** for the simulated unit. Hold on the load loop in **AUTO** and the disabled **MANUAL** switch so the interlock explanation is readable.

The current loop is 1,152 × 664 at 10 fps. Check the full 45 seconds for legibility and privacy before replacing `demo.gif`.
