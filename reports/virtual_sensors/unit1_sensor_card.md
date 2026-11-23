# Unit 1 exploratory virtual sensors

Run `20261123T202000Z-82eae56d` on 2026-11-23T20:20:00Z. Settings `unit1_sensor_protocol.json` (sha256 `7c75e799ab6f...`, declared 2026-11-23T20:15:50Z). Code `5846901637050e65ec6253d7354fff7c1feb873d`.

**Scope.** Unit 1, the 600 MW coal-fired unit (one week of data): exploratory virtual sensors, each tag estimated from other tags at the same instant. DERIVED, a consistency check on the target tag, not a forecast and not a diagnosis.

Rows in file order: fit 0-3404, calibration 3464-4598, test 4658-5674 (two hours of gap before calibration and before test). One week of data.

## Result: 1 of 18 candidates pass

Passing: air_preheater/H2/ridge.
Accuracy only: 0. Interval only: 3. Neither: 14.

S1: upper 95% bound of RMSE(model)/RMSE(B1) below 1 in both halves of the test block. S2: coverage of the 90% interval in [0.85, 0.95]. B1 is the straight line on the tier's best single input. Eighteen candidates, none selected, no correction for multiplicity.

## Steam side to generator power

Target `power`; fit 3404, calibration 1134, test 1016 rows.

| Tier | Model | RMSE (test) | R2 | RMSE/B1 first half | RMSE/B1 second half | 90% interval coverage | NOT_READY | Verdict |
|---|---|---|---|---|---|---|---|---|
| P0 | B0 mean | 118.751 | -0.174 | | | | | |
| P0 | B1 line on `feedwater_flow` | 149.024 | -0.850 | | | | | |
| P0 | ridge | 149.004 | -0.849 | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 75.1% [0.51, 0.97] | 18.2% | rejected (S1, S2) |
| P0 | hgb | 130.556 | -0.420 | 1.19 [1.00, 1.36] | 0.87 [0.85, 0.94] | 74.6% [0.51, 0.96] | 18.2% | rejected (S1, S2) |
| P1 | B0 mean | 118.751 | -0.174 | | | | | |
| P1 | B1 line on `fresh_steam_pressure` | 13.779 | 0.984 | | | | | |
| P1 | ridge | 53.796 | 0.759 | 0.89 [0.76, 1.04] | 4.10 [3.42, 4.46] | 74.9% [0.51, 0.96] | 33.4% | rejected (S1, S2) |
| P1 | hgb | 54.624 | 0.751 | 1.53 [1.20, 1.79] | 4.14 [3.55, 4.48] | 61.5% [0.39, 0.82] | 33.4% | rejected (S1, S2) |
| P2 | B0 mean | 118.751 | -0.174 | | | | | |
| P2 | B1 line on `fresh_steam_pressure` | 13.779 | 0.984 | | | | | |
| P2 | ridge | 55.185 | 0.746 | 0.89 [0.76, 1.02] | 4.20 [3.49, 4.58] | 74.9% [0.51, 0.96] | 32.9% | rejected (S1, S2) |
| P2 | hgb | 53.550 | 0.761 | 1.49 [1.22, 1.72] | 4.06 [3.48, 4.40] | 61.4% [0.40, 0.81] | 32.9% | rejected (S1, S2) |

## Flue gas oxygen, mean of both sides

Target `o2_mean`; fit 3404, calibration 1134, test 1016 rows.

| Tier | Model | RMSE (test) | R2 | RMSE/B1 first half | RMSE/B1 second half | 90% interval coverage | NOT_READY | Verdict |
|---|---|---|---|---|---|---|---|---|
| O0 | B0 mean | 1.787 | -0.323 | | | | | |
| O0 | B1 line on `power` | 0.877 | 0.681 | | | | | |
| O0 | ridge | 0.877 | 0.682 | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 79.2% [0.65, 0.91] | 17.9% | rejected (S1, S2) |
| O0 | hgb | 0.890 | 0.672 | 1.06 [1.00, 1.18] | 0.98 [0.92, 1.05] | 77.3% [0.65, 0.88] | 17.9% | rejected (S1, S2) |
| O1 | B0 mean | 1.787 | -0.323 | | | | | |
| O1 | B1 line on `power` | 0.877 | 0.681 | | | | | |
| O1 | ridge | 0.866 | 0.689 | 0.98 [0.98, 0.99] | 0.99 [0.98, 1.01] | 79.0% [0.65, 0.91] | 19.3% | rejected (S1, S2) |
| O1 | hgb | 0.970 | 0.610 | 1.07 [0.99, 1.21] | 1.13 [1.07, 1.18] | 69.9% [0.53, 0.85] | 19.3% | rejected (S1, S2) |
| O2 | B0 mean | 1.787 | -0.323 | | | | | |
| O2 | B1 line on `power` | 0.877 | 0.681 | | | | | |
| O2 | ridge | 0.939 | 0.635 | 0.95 [0.93, 0.98] | 1.15 [1.02, 1.20] | 75.3% [0.58, 0.91] | 22.5% | rejected (S1, S2) |
| O2 | hgb | 0.909 | 0.658 | 1.15 [1.02, 1.30] | 0.95 [0.87, 1.09] | 79.8% [0.68, 0.90] | 22.5% | rejected (S1, S2) |

## A-side air preheater outlet flue gas temperature

Target `a_flue_out_temp`; fit 3404, calibration 1134, test 1016 rows.

| Tier | Model | RMSE (test) | R2 | RMSE/B1 first half | RMSE/B1 second half | 90% interval coverage | NOT_READY | Verdict |
|---|---|---|---|---|---|---|---|---|
| H0 | B0 mean | 6.879 | -0.277 | | | | | |
| H0 | B1 line on `power` | 5.020 | 0.320 | | | | | |
| H0 | ridge | 5.019 | 0.320 | 1.00 [1.00, 1.00] | 1.00 [1.00, 1.00] | 94.1% [0.84, 1.00] | 17.9% | rejected (S1) |
| H0 | hgb | 8.087 | -0.765 | 1.49 [1.00, 1.83] | 1.63 [1.15, 2.34] | 71.2% [0.48, 0.91] | 17.9% | rejected (S1, S2) |
| H1 | B0 mean | 6.879 | -0.277 | | | | | |
| H1 | B1 line on `power` | 5.020 | 0.320 | | | | | |
| H1 | ridge | 4.913 | 0.349 | 1.05 [0.97, 1.16] | 0.97 [0.76, 1.06] | 91.6% [0.78, 1.00] | 18.0% | rejected (S1) |
| H1 | hgb | 7.409 | -0.481 | 1.37 [1.10, 1.88] | 1.49 [1.07, 2.03] | 76.3% [0.56, 0.93] | 18.0% | rejected (S1, S2) |
| H2 | B0 mean | 6.879 | -0.277 | | | | | |
| H2 | B1 line on `a_aph_primary_air_out_temp` | 2.976 | 0.761 | | | | | |
| H2 | ridge | 1.604 | 0.931 | 0.50 [0.29, 0.77] | 0.56 [0.25, 0.94] | 94.4% [0.87, 0.99] | 18.0% | **passes** |
| H2 | hgb | 1.948 | 0.898 | 0.69 [0.43, 1.08] | 0.63 [0.37, 1.03] | 86.2% [0.76, 0.95] | 18.0% | rejected (S1) |

## Reading this

- An estimate that passes would still be a consistency check between tags at the same instant, not independent evidence about the target and not a forecast.
- Power from the steam side: the generator output and the steam flows are two views of one process, so a good fit says the tags agree, not that either is right.
- The week holds no fault labels. Nothing here detects a fault, and one week cannot show seasonal change or slow degradation.
- NOT_READY is the share of test rows outside the input range or joint distance learned on the fit and calibration rows; an estimate is not shown for them.
