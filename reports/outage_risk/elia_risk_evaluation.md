# Elia forced-outage risk: chronological evaluation

Run `20261119T100525Z-79156adb` on 2026-11-19T10:05:25Z. Snapshot 2026-10-06T14:43:16Z. Code `775bbba7713c28b5afdfd432fc848db9708363c6` (module hash `79156adb3cc9`).

Fleet-level research on Belgian generating units from a historical snapshot. It says nothing about the 600 MW unit and is not live. Scores rank units by risk of starting a forced-outage episode within H days.

**Primary comparison (declared before running):** mode `strict`, all units, 30 days, both test years. Everything else is descriptive; no multiplicity correction.

## Mode `strict`

Units enter on first sighting; 90-day burn-in; 2-day label buffer; purge of H days plus 7-day embargo; two chronological test years.

| fold | H | subset | test rows | positives | units (with event) | AUC B1 | AUC B2 | AUC M1 | AUC M2 | ΔAUC M1-B1 (95% CI) | ΔAUC M1-B2 (95% CI) | Brier skill M1 vs B1 (95% CI) | cal. slope M1 | ECE M1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| test_2025 | 7 | all | 14,181 | 1,262 | 41 (31) | 0.728 | 0.747 | 0.760 | 0.738 | [-0.015, +0.082] | [-0.011, +0.032] | 0.001 [-0.034, +0.044] | 0.93 | 0.022 |
| test_2025 | 7 | NG_scored_by_all_fit | 6,397 | 987 | 18 (16) | 0.671 | 0.669 | 0.697 | 0.678 | [-0.039, +0.098] | [-0.004, +0.053] | -0.013 [-0.056, +0.035] | 0.75 | 0.054 |
| test_2025 | 7 | NG_refit | 6,397 | 987 | 18 (16) | 0.670 | 0.669 | 0.668 | 0.640 | [-0.066, +0.078] | [-0.040, +0.041] | -0.017 [-0.073, +0.036] | 0.66 | 0.046 |
| test_2025 | 7 | non_NG_scored_by_all_fit | 7,784 | 275 | 23 (15) | 0.616 | 0.700 | 0.689 | 0.703 | [-0.089, +0.219] | [-0.088, +0.034] | 0.042 [-0.022, +0.111] | 0.75 | 0.019 |
| test_2026 | 7 | all | 12,080 | 1,133 | 46 (28) | 0.723 | 0.748 | 0.788 | 0.769 | [+0.010, +0.112] | [+0.021, +0.060] | 0.053 [+0.011, +0.088] | 1.06 | 0.023 |
| test_2026 | 7 | NG_scored_by_all_fit | 4,860 | 662 | 18 (15) | 0.662 | 0.603 | 0.672 | 0.697 | [-0.091, +0.089] | [+0.032, +0.104] | 0.008 [-0.028, +0.044] | 0.80 | 0.029 |
| test_2026 | 7 | NG_refit | 4,860 | 662 | 18 (15) | 0.662 | 0.603 | 0.681 | 0.698 | [-0.090, +0.095] | [+0.040, +0.113] | 0.015 [-0.032, +0.061] | 0.94 | 0.025 |
| test_2026 | 7 | non_NG_scored_by_all_fit | 7,220 | 471 | 28 (13) | 0.699 | 0.814 | 0.840 | 0.803 | [+0.045, +0.227] | [+0.008, +0.049] | 0.109 [+0.047, +0.154] | 1.22 | 0.020 |
| test_2025 | 30 | all | 14,181 | 3,841 | 41 (31) | 0.777 | 0.758 | 0.780 | 0.771 | [-0.041, +0.047] | [-0.006, +0.045] | 0.008 [-0.074, +0.088] | 0.94 | 0.045 |
| test_2025 | 30 | NG_scored_by_all_fit | 6,397 | 2,851 | 18 (16) | 0.721 | 0.687 | 0.735 | 0.728 | [-0.047, +0.072] | [+0.017, +0.080] | -0.015 [-0.129, +0.096] | 0.82 | 0.114 |
| test_2025 | 30 | NG_refit | 6,397 | 2,851 | 18 (16) | 0.713 | 0.687 | 0.732 | 0.713 | [-0.041, +0.097] | [+0.003, +0.085] | 0.041 [-0.069, +0.149] | 0.74 | 0.060 |
| test_2025 | 30 | non_NG_scored_by_all_fit | 7,784 | 990 | 23 (15) | 0.662 | 0.700 | 0.663 | 0.690 | [-0.151, +0.148] | [-0.138, +0.013] | 0.044 [-0.060, +0.145] | 0.65 | 0.039 |
| test_2026 | 30 | all | 11,022 | 3,145 | 46 (28) | 0.766 | 0.775 | 0.825 | 0.779 | [-0.002, +0.122] | [+0.027, +0.076] | 0.113 [-0.000, +0.210] | 1.06 | 0.068 |
| test_2026 | 30 | NG_scored_by_all_fit | 4,446 | 1,903 | 18 (15) | 0.733 | 0.620 | 0.729 | 0.746 | [-0.087, +0.075] | [+0.050, +0.169] | -0.015 [-0.130, +0.111] | 0.86 | 0.125 |
| test_2026 | 30 | NG_refit | 4,446 | 1,903 | 18 (15) | 0.733 | 0.620 | 0.739 | 0.762 | [-0.068, +0.082] | [+0.058, +0.186] | 0.021 [-0.107, +0.158] | 0.93 | 0.081 |
| test_2026 | 30 | non_NG_scored_by_all_fit | 6,576 | 1,242 | 28 (13) | 0.665 | 0.811 | 0.837 | 0.726 | [+0.027, +0.326] | [+0.007, +0.042] | 0.236 [+0.094, +0.346] | 1.09 | 0.053 |

## Mode `paper_like`

Re-creation of the earlier scratch experiment: all units at risk from 2024-01-01, no burn-in, no label buffer, training windows end before 2026, test 2026.

| fold | H | subset | test rows | positives | units (with event) | AUC B1 | AUC B2 | AUC M1 | AUC M2 | ΔAUC M1-B1 (95% CI) | ΔAUC M1-B2 (95% CI) | Brier skill M1 vs B1 (95% CI) | cal. slope M1 | ECE M1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| test_2026 | 7 | all | 12,784 | 1,140 | 47 (28) | 0.698 | 0.759 | 0.798 | 0.795 | [+0.021, +0.180] | [+0.024, +0.058] | 0.059 [+0.013, +0.097] | 1.13 | 0.022 |
| test_2026 | 7 | NG_scored_by_all_fit | 4,896 | 666 | 18 (15) | 0.666 | 0.604 | 0.673 | 0.698 | [-0.098, +0.093] | [+0.035, +0.105] | 0.014 [-0.034, +0.059] | 0.84 | 0.030 |
| test_2026 | 7 | NG_refit | 4,896 | 666 | 18 (15) | 0.666 | 0.604 | 0.687 | 0.691 | [-0.100, +0.109] | [+0.048, +0.112] | 0.027 [-0.030, +0.086] | 0.98 | 0.017 |
| test_2026 | 7 | non_NG_scored_by_all_fit | 7,888 | 474 | 29 (13) | 0.619 | 0.820 | 0.852 | 0.842 | [+0.070, +0.384] | [+0.014, +0.053] | 0.115 [+0.046, +0.167] | 1.35 | 0.024 |
| test_2026 | 30 | all | 11,703 | 3,187 | 47 (28) | 0.750 | 0.782 | 0.826 | 0.820 | [+0.009, +0.146] | [+0.027, +0.066] | 0.129 [+0.004, +0.238] | 1.15 | 0.057 |
| test_2026 | 30 | NG_scored_by_all_fit | 4,482 | 1,916 | 18 (15) | 0.731 | 0.620 | 0.720 | 0.735 | [-0.102, +0.080] | [+0.048, +0.158] | -0.024 [-0.164, +0.136] | 0.87 | 0.101 |
| test_2026 | 30 | NG_refit | 4,482 | 1,916 | 18 (15) | 0.731 | 0.620 | 0.733 | 0.758 | [-0.102, +0.102] | [+0.059, +0.170] | 0.015 [-0.145, +0.205] | 0.97 | 0.064 |
| test_2026 | 30 | non_NG_scored_by_all_fit | 7,221 | 1,271 | 29 (13) | 0.625 | 0.807 | 0.840 | 0.826 | [+0.068, +0.367] | [+0.010, +0.064] | 0.267 [+0.104, +0.382] | 1.30 | 0.053 |

## Comparison with the earlier headline

Earlier scratch result (all 45 units, 30 days, episodes <= 24 h, test 2026): B1 0.735, B2 0.769, M1 0.821, Brier skill 0.125. Compare it with the `paper_like` rows (same design, rebuilt from the description) and then with the `strict` rows. A drop from `paper_like` to `strict` is the cost of the stricter protocol, not noise.

## How to read this

- AUC pools unit-days, so it mixes between-unit ranking (which B1 already captures) with within-unit timing. Beating B1 means timing information helps beyond a unit's own average rate.
- A unit-clustered bootstrap treats units as the sampling unit; with ~40 units intervals are wide and a single high-event unit can move results.
- Positive labels are forced-outage EPISODES (messages merged when <= 24 h apart); reasons are mostly 'Awaiting information' and 100 forced messages are tests, so the label is an operator-reported unavailability, not a confirmed equipment fault.
- Units come from the snapshot itself; units with no message at all cannot appear. There is no independent roster of units at risk.
- Gas-only subsets: 'NG_scored_by_all_fit' scores gas units with the all-unit model; 'NG_refit' retrains on gas units only. Fuel comes from an exact name match against ODS039, which leaves some units unmapped.
- Each test year is one period; two folds are not a distribution of future performance. Calibration is reported but the model is not recalibrated.
