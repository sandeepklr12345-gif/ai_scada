# Simulator physics upgrade — IF97 lumped cycle

This is an engineering-based **educational simulation**, not a validated digital
twin of the real 600 MW unit. It replaces fitted fuel/flow/power relationships
without changing the frontend, routes, database, command workflow, PI gains,
alarm thresholds or trip thresholds. The controls and protections are still
simulation assumptions, not a certified plant control system.

## Equations and boundaries

| Component | Previous calculation | Implemented calculation | Assumptions |
|---|---|---|---|
| Boiler | `0.974 * effective_coal**1.3` t/h | `Q = eta_b * fuel_kg_s * LHV`; steady steam potential `(Q-loss-drain_heat)/(h_steam-h_feed)` | Potential does not prescribe actual flow; furnace, drum and superheater store energy. |
| Drum | Pressure from a fitted flow imbalance; clipped level inventory | `dM/dt = feed + spray - all steam exits - blowdown - overflow`; `dU/dt = Q-loss + sum(m_in*h_in)-sum(m_out*h_out)` for drum + superheater | Rigid, saturated two-phase vessel with lumped metal storage. Level remains an inventory proxy plus swell, not geometric liquid level. |
| Turbine | Fitted steam-to-MW curve and linear vacuum correction | `h_out,s = h(P_cond,s_in)`; `h_out=h_in-eta_is*(h_in-h_out,s)`; `Wshaft=m*(h_in-h_out)` | Single equivalent expansion, **no reheat or extraction**. Isentropic efficiency applied once. |
| Generator | Fitted gross MW | `P_e=eta_g*Wshaft` | Gross electrical power, auxiliaries not subtracted. The existing 4-second power-tag response is retained; `electrical_mw` is the instantaneous thermodynamic value. |
| Condenser | Fixed 2100 kJ/kg drop, approximate saturation pressure | `Qin=m_t*(h_exhaust-h_condensate)+m_b*(h_bypass-h_condensate)`; `Qcw=m_cw*cp*(Tout-Tin)`; `Ccond*dTcond/dt=Qin-Qcw` | Saturated hotwell, condensate out equals incoming steam mass; lumped thermal storage and finite UA. Bypass is throttled at constant enthalpy, not expanded through the turbine. |
| Spray | Fixed degrees per t/h coefficient and forced off-grid cooling | `h_mix=(m_dry*h_hot+m_spray*h_feed)/(m_dry+m_spray)` | Spray is a separate inlet from the external feed supply, included in mass, energy and pump demand. Startup spray targets the existing 500°C off-grid schedule. |
| Feed pump | `60 + 620 * flow_fraction * wear_factor` A | `H=deltaP/(rho*g)`; `Wshaft=rho*g*Vdot*H/eta_p`; `I=Wshaft/(sqrt(3)*V_line*PF*eta_motor)` | Pressure rise includes an assumed piping margin; no validated head-flow curve. Existing flow actuator and wear reduction are retained. |
| Wear | Assumed stress and accumulated damage rules | Unchanged, explicitly labelled assumptions | IF97 does not validate remaining-life estimates. |

### Internal units

- Flow: `kg/s = (t/h)/3.6`; inverse conversion multiplies by 3.6.
- IF97: pressure MPa, absolute temperature K, enthalpy/internal energy kJ/kg,
  entropy kJ/(kg K), density kg/m³.
- Thermal state: mass kg, energy kJ, energy rate kW (`kg/s * kJ/kg`).
- Output: `MW = kW/1000`; condenser kPa = MPa × 1000.
- Pump calculations use pressure Pa = MPa × 10^6 and shaft power W.
- Existing UI tags continue to use t/h, °C, MPa, kPa, MW and A.

### Dynamic model details

The furnace's existing 30-second lag is an energy store:
`E_furnace = 30 * Q_delivered`, so its discrete energy change is
`(Q_useful - Q_delivered) * dt`. Boiler efficiency represents combustion/stack
losses; the configured vessel-to-ambient heat leak is additional and explicit.
Fuel-rich and excess-air modifiers remain assumed combustion-loss factors.

Drum pressure is recovered from mass, total internal energy and fixed volume:

```
Mv = (V - M*vf)/(vg-vf)
Udrum = (M-Mv)*uf + Mv*ug + Cmetal*(Tsat-273.15)
```

All saturated quantities come from IF97. A numerical inversion finds pressure
after each conservative mass/energy update. The numerical bracket is not used
to clamp away excess energy. Fully flooded/dry states or energy outside the
supported pressure envelope raise an explicit error.

The superheater has negligible steam inventory and a finite metal heat capacity:
`Csh*dTfree/dt = Qsh - m_dry*(h_free-h_g)`. The design heat split is
`Qsh/Q = (h_design-h_g)/(h_design-h_feed)`, an assumed heat-distribution closure,
not a distributed flue-gas heat-exchanger model. The 575°C dry design temperature
is retained. The metal cannot remain below incoming saturation temperature;
any energy needed to reach that boundary is debited from drum energy, never
created. Outlet spray then mixes enthalpy at the header pressure. At zero flow,
spray is stopped; no division by steam flow is used.

All turbine, bypass, relief and leak exits are taken at the mixed header state.
This is a deliberate simplified location for the tube-leak fault: it is not a
resolved rupture at a particular boiler tube. Blowdown and explicit flooded-vessel
overflow leave at saturated-liquid enthalpy. Inventory is not clipped to ±600 mm.
The legacy 0.6×pressure unexplained mass sink has been removed.
The steady potential also deducts drain heat `m_drain*(h_liquid-h_feed)`.
The configured numerical/operating assumptions reserve 1000 kg inventory,
limit spray to 25% of outlet flow, and spill liquid at 98% vessel liquid fill.

For the condenser, with `Cc=m_cw*cp`, finite heat transfer is
`Qcw=Cc*(1-exp(-UA/Cc))*(Tcond-Tin)` for positive flow. At zero cooling flow,
`Qcw=0`; rejected heat accumulates in the thermal store and raises saturation
pressure. There is no artificial 2% minimum cooling flow or capped vacuum tag.
The cooling actuator and ambient-water response retain their original lags.

The pressure and oxygen operating curves, valve capacities and actuator lags
are retained. Inverse load/fuel helpers, spray and level feedforward, startup
spray, no-load rolling feedforward, and the analytical `lives.steady` helper use
the revised calculations. Controller gains and protection thresholds are unchanged.
Rotor acceleration/drag, swell and bearing/winding temperatures remain the
original assumed response models; the thermal balances do not establish a
validated rotor-mechanical model. No whole-unit net efficiency claim is made.

### Parameters and property range

`config/simulated_plant.json:physics` is the source for new equipment assumptions.
Values include 18 MJ/kg fuel LHV, 0.88 boiler heat efficiency, 0.87 turbine
isentropic efficiency, 0.98 generator efficiency, 250°C maximum feed temperature,
400 m³ drum volume and 180,000 kg initial inventory. The thermal capacities,
90 MW/K clean condenser UA, 26 m³/s maximum cooling flow, pump efficiency 0.8,
motor efficiency 0.96, 6.6 kV and power factor 0.9 are illustrative, not measured.
Pump margin is 1 MPa above boiler pressure; suction is assumed 0.5 MPa and 140°C
(subcooled liquid). The pump precedes the external feedwater heater, so its
density calculation does not use 250°C water at a pressure where it would boil.
Feedwater is constrained to 5 K below local saturation during low-pressure startup.

Feedwater heating is an **external boundary supply**. There are no regenerative
extraction heaters, reheat sections, detailed stage efficiencies, cooling tower,
deaerator inventory or auxiliary-load model. Consequently this is not the full
real unit's Rankine cycle, and its fuel usage must not be compared as a validated
whole-station heat rate.

The dependency is pinned to `iapws==1.5.5`, using its documented IF97 region and
backward functions and general state class. Standard IF97 supports a wider range
than this simulator. This simulator intentionally limits drum pressure to
0.000612–21 MPa and general P/T inputs to 0.01–800°C. Saturation calculations are
subcritical; out-of-envelope and nonfinite inputs are errors. A cold/liquid
turbine inlet or a nonpositive expansion pressure ratio gives zero shaft work.

When the optional `ai_scada_steam` module (`rust/steam`) is installed, the steam properties, the
one-second plant step (`Plant.advance`) and the steam, coal, spray and pump-current helpers run in
Rust. They are line-by-line ports of the Python equations in the same order of operations, so
the results match the Python to rounding; `scripts/simulator/test_steam_rust.py` checks this,
including an hour of the plant and a run through faults and a load rejection. Any state the Rust
does not cover returns to the Python code unchanged, and `AI_SCADA_STEAM=python` forces Python.

A 4096-point log-pressure table, generated in memory from IF97 saturation states,
accelerates drum inversion and wet exhaust calculations. It is interpolation of
the maintained implementation, not an ideal-gas or liquid-cp steam substitute.
Reference checks cover saturation properties and the table's error at selected
low, operating and high pressures. Superheated P/h inversion uses the package's
backward relation followed by Newton correction with IF97 heat capacity.

## Validation and interpretation

`scripts/simulator/test_physics.py` checks official IF97 reference points, table
accuracy, pressure/enthalpy properties, conversions, inverse helpers, the turbine
efficiency application, pump current, balance closure with spray/leak/bypass,
zero flow, invalid inputs, normal loads, ramps, finite values and execution speed.
The original simulator tests are retained unchanged, including old fitted-range
expectations. See the validation results added below for the final run.

**Existing simulation-trained AI models require revalidation and likely
retraining before their predictions can be presented as validated under the new
physics.** Existing saved validation labels refer to the previous simulator.
Neither model artifacts nor persistent datasets were regenerated for this change.
Passing software tests establishes internal consistency and behaviour within
tested cases; it does not establish improved accuracy against real measurements.

## Presentation explanation

“Our simulator now uses steam-table properties and engineering mass and energy
balances. Fuel heat produces steam potential, the turbine converts an enthalpy
drop into shaft work, and the condenser transfers exhaust heat to cooling water.
Stored heat makes the response gradual. It is a simplified, non-reheat educational
cycle with stated assumptions, not a validated model of the entire real power
station. Its AI predictions need fresh validation after this physics change.”

## References checked

- [IAPWS R7-97(2012), industrial formulation and validity ranges](https://iapws.org/technical-guidance/release/IF97-Rev)
- [iapws 1.5.5 IF97 implementation, units, regions and verification examples](https://iapws.readthedocs.io/en/stable/iapws.iapws97.html)
- [DOE Steam System Survey Guide, turbine enthalpy and isentropic efficiency](https://www.energy.gov/sites/default/files/2014/04/f15/steam_survey_guide.pdf)
- [Bureau of Energy Efficiency, pumps and pumping systems](https://www.beeindia.gov.in/sites/default/files/3Ch6.pdf)

## Validation results (29 November 2026)

Across completed selections, **116 distinct checks passed and 2 failed**; 36
HTTP-fixture checks remain unverified due to the environment issue below.
The original engine/control suite completed with **60 passed, 2 failed** in
828.19 s. Its 60-hour operating test passed in 524.95 s including setup and its
additional hold (well within the existing speed requirement).

- Final focused physics suite: **13 passed** (41.99 s).
- Life-helper, existing model-loading/metric and dependency suites: **28 passed**.
  These ran together with an earlier 12-check physics suite: 40 passed total.
  The one warning was joblib falling back to logical CPU count on Windows.
  The four rest-point checks and all sixteen model-loading/metric checks were
  repeated after the pump-density correction: **20 passed**. No statistical
  real-world or new-physics AI validation is implied.
- Forecast plumbing without the HTTP fixture: **7 passed**, using the existing
  stand-in forecasts; this is not prediction-accuracy validation.
- Eight additional account and non-HTTP service checks: **8 passed**, including
  real-time stepping/pause, logging failure and known protection tags.
- All nine existing first-out protective trip scenarios and stop/restart were
  also checked directly after the dynamic changes and passed.
- Reference boiler balance tests enforce mass residual below 10^-7 kg per step
  and combined drum/superheater energy residual below 10^-5 kJ per step.
- One-hour load changes to 300 and 600 MW took about 9.9 s each in a separate
  benchmark (roughly 360× real time); both remained RUNNING and reached target.
- Python compilation and `git diff --check` passed. Parsed configuration checks
  confirm unchanged PI settings, alarms, trips, wear settings, faults and ramp.
  Control, API/service and storage source files remain unchanged.
- Final follow-up checks for open-breaker zero electrical output, turbine
  conversion and drain-inclusive balance accounting passed (3 checks already
  included in the distinct totals above).

Full-suite execution was attempted, but HTTP-fixture tests hang in this sandbox
while Python's Windows asyncio loop creates `socketpair()` (inside `accept`).
An independent minimal `TestClient(FastAPI())`, without any simulator code,
reproduced the same hang. Those HTTP tests are **unverified**, not passed. Run
`python -X utf8 -m pytest scripts/simulator -q` from a normal project terminal
to complete the HTTP coverage outside this environment.

Two retained legacy expectations require explicit interpretation:

1. `test_load_steps_settle_and_stay_inside_the_real_ranges` still demands coal
   flow above 147 t/h. The revised cycle reaches lower coal flow (about 138 t/h
   at 300 MW). The original assertion is left unchanged. New tests separately
   retain the power, pressure, temperature, oxygen and level behaviour checks
   while checking fuel against the configured actuator capacity.
2. `test_a_trip_cannot_be_reset_while_its_cause_remains` expects a flooded drum
   to recover after 2400 s with its stuck feedwater valve released. Conservation
   of previously clipped mass leaves about 265,233 kg in the drum (3158 mm
   inventory indication) at that instant. Reset is correctly refused. With the
   original 60 t/h drain, safe reset required **4034 additional simulated seconds**
   in the diagnostic run. This is a changed recovery time, not a bypassed trip.

No controller gains or protection thresholds were retuned. Normal-load and
restart checks did not establish a need for gain changes. The changed flood
recovery time should be reviewed against actual drain capacity if a particular
recovery schedule is required; increasing it merely to pass the old test would
not be justified. Real-plant calibration and AI revalidation remain outstanding.

## Changed files

- `config/simulated_plant.json` — explicit equipment assumptions and legacy-fit provenance.
- `requirements.txt` and `requirements-lock.txt` — pinned IF97 dependency.
- `scripts/simulator/thermodynamics.py` — property wrapper, drum inversion, expansion and pump calculations.
- `scripts/simulator/plant.py` — thermal and mass states, engineering equations and balance diagnostics.
- `rust/steam/src/lib.rs` — optional Rust port of the properties, the plant step and its helpers.
- `scripts/simulator/engine.py` — consistent inverse/feedforward calculations and startup spray.
- `scripts/simulator/lives.py` — revised analytical rest-point helper only; no production data generation.
- `scripts/simulator/wear.py` — clearer assumption labelling; wear equations unchanged.
- `scripts/simulator/test_physics.py` — focused physical and behavioural checks.
- `docs/simulator_physics.md` — equations, assumptions, validation and presentation explanation.

The pre-existing edit to
`scripts/integration/test_replay_runtime_feature_adapter_600mw.py` was preserved
byte-for-byte (SHA-256 `5a0647cc112d23d1b7cf37ddd607a79db83fc56813270514662a341d842d9cfe`).
