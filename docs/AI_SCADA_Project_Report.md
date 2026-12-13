# AI-SCADA | Predictive maintenance for a simulated thermal plant

**Project report and demonstration guide** · [Editable presentation](AI_SCADA_Presentation.pptx) · [Setup](../README.md#quick-start)

## Abstract

AI-SCADA combines a 600 MW-class thermal plant simulator, an interactive 3D dashboard and a separate historical research workspace. The simulator lets an instructor introduce repeatable equipment faults while an operator follows their consequences. The transformer case study asks whether the operator can anticipate a spill warning while a separate export meter stops updating. In six fixed-rate trials, a one-minute trend projected the configured warning 190 seconds ahead. The calculation uses physics-engine readings. Its accuracy depends on the assumed accumulation rate remaining stable.

## Design and data flow

| Layer | Input and computation | Output |
| --- | --- | --- |
| Plant | Fuel, steam, turbine, generator and control-loop state advance in one-second steps. | Generator output, equipment readings and operating state |
| Step-up transformer | Generator output less auxiliary demand supplies a simulated 720 MVA, 21/400 kV transformer. | Export, electrical losses, oil temperature, winding temperature, ageing rate and oil inventory |
| Monitoring | Forecasts, simulated machine lives, cooling residuals and access-area oil trends | Maintenance proposals, estimated time to a warning and alarm history |
| Operator dashboard | React and Three.js render the plant. FastAPI serves simulator state and accepts role-checked simulation commands. | Plant inspector, trends, operator decisions and SQLite history |
| Research replay | Historical measurements travel through MQTT, a subscriber and the research API to PostgreSQL. | Read-only research views and comparisons with baselines |

The simulator supplies its own readings. The research replay uses a separate data path. The private 600 MW workbook is unnecessary for this demonstration.

## Methods

### Plant and transformer physics

The boiler estimates useful heat from fuel flow, calorific value and efficiency. Dividing useful heat by the enthalpy increase from feedwater to steam gives steady-state steam production potential. The dynamic plant model carries state between ticks. See the [physics notes](simulator_physics.md) and [plant implementation](../scripts/simulator/plant.py).

For the healthy grid-connected scenario, with powers in MW, the [transformer model](../scripts/simulator/transformer.py) uses the following [illustrative parameters](../config/simulated_transformer.json).

- Auxiliary demand = 12 + 0.05 × gross generation.
- Transformer input = gross generation − auxiliary demand.
- Load fraction = |input| / (0.9 × 720).
- Transformer losses = 0.3 + 1.6 × load fraction².
- Grid export = transformer input − losses.

At 550 MW gross, auxiliary demand is 39.5 MW, transformer input is 510.5 MW and grid export is about 509.21 MW before simulated measurement errors. The meter comparison allows for uncertainty. A stale export meter suspends that comparison. Oil warnings remain independent.

### Forecasting and maintenance

The plant forecasts eight process values 2, 10 and 30 minutes ahead. The interface uses persistence when a model misses its evaluation criterion. Six simulated wear models support remaining service time and 7-day and 30-day outage estimates. These targets belong to the six wearing machines. The transformer has a separate cooling monitor and spill forecast.

The cooling monitor fits expected top-oil temperature to healthy simulated history. A cumulative sum of positive temperature deviations indicates sustained overheating relative to the model. A separate winding-to-oil check helps identify reading drift. Commanded and running cooler signals provide a direct check. See the [cooling evaluation](../reports/simulated_transformer/cooling_study.md).

### Forecasting the spill warning

The [oil scenario](../config/transformer_oil.json) starts with 60,000 kg of oil. A 0.01 kg/s leak sends 90% to the containment tray. The remaining 0.001 kg/s accumulates in the access area. The 0.25 kg warning level is a scenario setting.

The [forecast](../scripts/simulator/transformer_maintenance.py) reads only simulation time and estimated access-area mass, plus the configured limit. It fits a straight line to 61 consecutive one-second observations spanning 60 seconds. Each increment must agree with the fitted positive slope within 5%. The inspector displays the rate in kg/h and rounds the following estimate to seconds.

**Time to limit = (warning mass − current mass) / fitted accumulation rate in kg/s.**

After 60 seconds of leakage, the mass is 0.06 kg. At 0.001 kg/s, the remaining 0.19 kg takes 190 seconds to accumulate. A stopped trend removes the countdown. Gaps, invalid readings and decreases reset the history. A reached limit takes precedence over a steady reading. The existing alarm uses a strict greater-than comparison, so an exactly equal reading can precede alarm activation by one tick.

The simulator exposes the result at `GET /sim/transformer` under `spill_forecast`. The fields are `status`, `limit_kg`, `rate_kg_h` and `seconds_to_limit`. A null time means the interface should suppress the countdown. Operators retain control of simulated decisions.

## Results and interpretation

| Evaluation | Observed result | Interpretation |
| --- | --- | --- |
| [Cooling study](../reports/simulated_transformer/cooling_study.md) | Thermal detector flagged 59 of 60 radiator-fouling trials and 57 of 60 blocked-cooler trials. It also raised 52 alarms in 3,847 healthy simulated days. | Earlier detection has a false-alarm cost. The separate drift check matters because temperature drift also triggers the thermal detector. |
| [Paired fault sweep](../reports/simulated_transformer/fault_sweep.csv) | 24 fault trials plus six healthy controls produced 30 expected alarm records. The watched alarms stayed quiet in the paired controls. | A leak has two expected alarms. Row count therefore exceeds fault count. |
| [Spill forecast](../scripts/simulator/test_transformer_maintenance.py) | Six combinations of 350 and 550 MW with seeds 17, 23 and 31 projected 190 seconds remaining at leak second 60. The warning activated at second 250. | All six share one deterministic leak rate. This checks the implementation across loads and seeds. |
| [Mixed-fault recovery](../scripts/simulator/test_transformer_mixed_faults.py) | The spill warning persisted through meter recovery. In the dashboard walkthrough, the power-difference alarm appeared 31 seconds after fresh biased readings resumed. | Each monitor uses its own evidence. Meter bias alone can explain a power difference. |

## Demonstration

From a configured checkout, start the simulator and dashboard in separate terminals. Follow the [operator account setup](../README.md#operator-accounts) for an instructor account.

```powershell
python -X utf8 -m scripts.simulator.service
```

```powershell
cd frontend
npm run dev
```

1. Open http://127.0.0.1:5173 and sign in as an instructor. Start from a fresh simulation and let it run for at least one minute.
2. In **Faults**, inject the slow transformer oil leak. For the combined scenario, also inject the stale export meter and low export reading. Record the simulation clock at each injection.
3. In **Plant → List**, select **Step-up transformer** and return to **3D**. Read **Oil leak outlook**. Around one minute into the leak, expect about 3.6 kg/h and 190 seconds to the limit. Allow for display polling.
4. Check **Alarms**. The containment indication appears around leak second 114 and the access-area warning around second 250. Stale export readings should be labelled in the inspector.
5. After 300 simulated seconds, clear the leak and the stale-meter fault. Leave the low reading active. Confirm the power-difference warning returns while the spill persists. Clear the bias and watch the electrical warning clear. Accumulated oil stays in the scenario.
6. For a second demonstration, stop a leak before the threshold. Check that the countdown disappears. Restart the leak and wait for a new stable trend.

### Reproduction

```powershell
python -m pytest -q scripts/simulator/test_transformer_maintenance.py scripts/simulator/test_transformer_mixed_faults.py scripts/simulator/test_transformer_live.py
python -m scripts.simulator.transformer_fault_sweep
```

## Limits and next experiments

The spill trend uses a noiseless simulated mass estimate with fixed capture and no drainage. The 5% consistency test is a design choice. Independent trials with variable rates, rounding, noise and drainage should measure missed warnings, timing error and time spent without an estimate. Transformer failure probabilities and remaining insulation life would need distinct outcome labels and held-out evaluation. All thresholds and timing results here describe the simulator.
