# Elia forced-outage risk: robustness

Run `20261119T120944Z-45d51270`. Protocol `elia_protocol.json` (SHA-256 `0d64c491da0d`, declared 2026-11-19T12:00:38Z) was written before the first run; nothing is committed, so this is not a registered pre-registration. Belgian fleet, historical snapshot, research only.

## Primary: rolling windows, 30 days, strict, all units

8 quarterly test windows, each trained only on earlier data (purge of 30 days plus 7-day embargo). Pooled: 28,699 unit-days, 7,823 positive.

| | B1 per-unit rate | B2 recency | M1 logistic | M2 boosting |
|---|---|---|---|---|
| Pooled AUC | 0.788 | 0.766 | 0.800 | 0.783 |

- **Pooled delta AUC M1 minus B1: +0.012 [-0.013, +0.045]** (unit-clustered 95% interval). M1 is above B1 in **5 of 8** windows.
- Delta AUC M1 minus B2: +0.033 [+0.017, +0.050]; M1 above B2 in 7 of 8 windows.
- Brier skill M1 vs B1: 0.019 [-0.027, +0.073]. Calibration of M1: slope 1.01, ECE 0.051.
- Rule declared in advance: M1 is said to improve on the per-unit rate B1 only if the pooled delta-AUC interval excludes zero. Otherwise the result is reported as no demonstrated gain. **Result: the pooled interval includes zero (no demonstrated gain over B1).**

### Windows

| window | test rows | positives | AUC B1 | AUC B2 | AUC M1 | AUC M2 | delta M1-B1 (95% CI) |
|---|---|---|---|---|---|---|---|
| 2024Q4 | 3,496 | 837 | 0.699 | 0.767 | 0.768 | 0.672 | +0.069 [-0.006, +0.140] |
| 2025Q1 | 3,420 | 930 | 0.785 | 0.749 | 0.736 | 0.769 | -0.049 [-0.113, +0.005] |
| 2025Q2 | 3,466 | 1,037 | 0.836 | 0.751 | 0.786 | 0.771 | -0.049 [-0.123, +0.006] |
| 2025Q3 | 3,588 | 908 | 0.730 | 0.744 | 0.754 | 0.750 | +0.024 [-0.063, +0.116] |
| 2025Q4 | 3,707 | 966 | 0.859 | 0.778 | 0.844 | 0.849 | -0.015 [-0.059, +0.026] |
| 2026Q1 | 3,916 | 1,048 | 0.772 | 0.733 | 0.783 | 0.750 | +0.011 [-0.040, +0.068] |
| 2026Q2 | 4,070 | 1,169 | 0.843 | 0.818 | 0.866 | 0.857 | +0.023 [-0.016, +0.069] |
| 2026Q3 | 3,036 | 928 | 0.750 | 0.771 | 0.815 | 0.839 | +0.065 [-0.017, +0.188] |

### Decision metric: top 10% of units each day

Share of positive unit-days that fall among the top 10% of units by score that day (recall), and the hit rate among flagged unit-days relative to the base rate (lift). A unit-day is positive when an episode starts within the next 30 days. No interval; the windows show the spread. Random flagging gives recall of about 10% and lift 1.

| model | recall | precision | lift |
|---|---|---|---|
| B1 | 26.0% | 65.5% | 2.40 |
| B2 | 20.1% | 50.6% | 1.86 |
| M1 | 26.2% | 66.0% | 2.42 |
| M2 | 24.6% | 62.0% | 2.27 |

## Where the gain sits

Scores come from the all-unit fit; AUC is pooled within each group. Within-unit AUC is the mean over units with both classes. In the strict folds B1 is constant within a unit, so its within-unit AUC is exactly 0.5 and anything above 0.5 for M1 is timing information. In the pooled windows B1 is refreshed each window, so it can drift off 0.5.

### Rolling windows pooled

| fuel class | units (with event) | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |
|---|---|---|---|---|---|---|---|
| NG | 18 (16) | 5,394 | 0.736 | 0.657 | 0.725 | -0.011 [-0.047, +0.011] | 0.452 / 0.412 (16) |
| NU | 6 (4) | 255 | 0.455 | 0.571 | 0.557 | +0.102 [-0.314, +0.411] | 0.417 / 0.353 (4) |
| Other | 1 (1) | 112 | 0.368 | 0.683 | 0.666 | +0.299 n/a | 0.368 / 0.666 (1) |
| UNMAPPED | 12 (9) | 877 | 0.776 | 0.798 | 0.811 | +0.035 [-0.085, +0.176] | 0.379 / 0.298 (9) |
| WA | 6 (6) | 1,090 | 0.652 | 0.686 | 0.675 | +0.023 [-0.061, +0.216] | 0.324 / 0.444 (6) |
| WI | 3 (2) | 95 | 0.488 | 0.498 | 0.511 | +0.023 n/a | 0.406 / 0.320 (2) |

### Strict test_2025

| fuel class | units (with event) | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |
|---|---|---|---|---|---|---|---|
| NG | 18 (16) | 2,851 | 0.721 | 0.687 | 0.735 | +0.014 [-0.049, +0.066] | 0.500 / 0.373 (16) |
| NU | 6 (4) | 206 | 0.427 | 0.573 | 0.480 | +0.053 [-0.448, +0.340] | 0.500 / 0.201 (4) |
| Other | 1 (1) | 112 | 0.500 | 0.614 | 0.606 | +0.106 n/a | 0.500 / 0.606 (1) |
| UNMAPPED | 7 (6) | 247 | 0.713 | 0.551 | 0.442 | -0.272 [-0.442, -0.132] | 0.500 / 0.178 (6) |
| WA | 6 (3) | 392 | 0.818 | 0.766 | 0.754 | -0.064 [-0.174, -0.014] | 0.500 / 0.304 (3) |
| WI | 3 (1) | 33 | 0.500 | 0.583 | 0.295 | -0.205 n/a | 0.500 / 0.060 (1) |

### Strict test_2026

| fuel class | units (with event) | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |
|---|---|---|---|---|---|---|---|
| NG | 18 (15) | 1,903 | 0.733 | 0.620 | 0.729 | -0.004 [-0.086, +0.076] | 0.500 / 0.243 (15) |
| NU | 6 (0) | 0 | one class only | | | | |
| Other | 1 (0) | 0 | one class only | | | | |
| UNMAPPED | 12 (6) | 620 | 0.766 | 0.904 | 0.900 | +0.134 [-0.026, +0.372] | 0.500 / 0.314 (6) |
| WA | 6 (6) | 560 | 0.569 | 0.535 | 0.513 | -0.056 [-0.161, +0.015] | 0.500 / 0.290 (6) |
| WI | 3 (1) | 62 | 0.318 | 0.418 | 0.437 | +0.118 n/a | 0.500 / 0.194 (1) |

### Feature-group ablation (M1 refit without the group; drop in AUC, positive = the group helped)

| fold | subset | AUC full | recency | counts | planned | size |
|---|---|---|---|---|---|---|
| test_2025 | all (3,841 pos.) | 0.780 | +0.004 | +0.025 | -0.003 | -0.004 |
| test_2025 | NG (2,851 pos.) | 0.735 | -0.003 | +0.055 | -0.002 | -0.004 |
| test_2025 | non_NG (990 pos.) | 0.663 | +0.010 | -0.019 | -0.002 | -0.023 |
| test_2026 | all (3,145 pos.) | 0.825 | -0.011 | +0.043 | +0.003 | -0.001 |
| test_2026 | NG (1,903 pos.) | 0.729 | -0.029 | +0.102 | +0.001 | +0.002 |
| test_2026 | non_NG (1,242 pos.) | 0.837 | -0.014 | +0.011 | +0.008 | -0.002 |

## Post-hoc checks (NOT declared in advance)

Added after seeing that M1's within-unit AUC is below 0.5. Two explanations were tested once each; treat them as explanations to confirm, not as results.
- *Available units only*: a unit already in a forced outage cannot start a new episode (episodes are merged), so its label is mechanically 0. Here both training and test keep only units that are not in a forced outage on day t.
- *Seen units only*: B1 falls back to the global rate for a unit with no training rows, so units that enter late favour M1. Here the test keeps only units present in training.

| fold | subset | test rows | positives | AUC B1 | AUC B2 | AUC M1 | delta M1-B1 (95% CI) | within-unit AUC B1 / M1 (units) |
|---|---|---|---|---|---|---|---|---|
| test_2025 | available_only | 14,027 | 3,777 | 0.779 | 0.761 | 0.784 | +0.005 [-0.039, +0.048] | 0.500 / 0.301 (31) |
| test_2025 | seen_units_only | 13,870 | 3,764 | 0.780 | 0.756 | 0.777 | -0.003 [-0.048, +0.042] | 0.500 / 0.296 (29) |
| test_2026 | available_only | 10,643 | 2,988 | 0.771 | 0.783 | 0.829 | +0.058 [+0.001, +0.124] | 0.500 / 0.264 (28) |
| test_2026 | seen_units_only | 10,127 | 2,869 | 0.770 | 0.768 | 0.819 | +0.049 [-0.008, +0.117] | 0.500 / 0.257 (25) |

- test_2025: 1.1% of test rows are units already in a forced outage (positive rate 41.6% against 26.9% for available units); 2.2% of test rows belong to units absent from training.
- test_2026: 3.4% of test rows are units already in a forced outage (positive rate 41.4% against 28.1% for available units); 8.1% of test rows belong to units absent from training.

## Sensitivity grid (descriptive; all settings reported, none selected)

36 settings: horizon [7, 14, 30] days, merge gap [12, 24, 48] h, test messages in or out, uninformative reasons in or out. Strict folds, 200 bootstrap resamples per cell (coarse).

| fold | settings | M1 above B1 | interval excludes zero (above) | interval excludes zero (below) | delta AUC min / median / max |
|---|---|---|---|---|---|
| test_2025 | 36 | 29 | 0 | 0 | -0.026 / +0.024 / +0.074 |
| test_2026 | 36 | 36 | 12 | 0 | +0.011 / +0.056 / +0.068 |

| setting | 2025 delta M1-B1 (CI) | 2026 delta M1-B1 (CI) | 2025 delta M1-B2 | 2026 delta M1-B2 |
|---|---|---|---|---|
| H7_gap12h_with-tests_all-reasons | +0.030 [-0.017, +0.072] | +0.068 [+0.013, +0.114] | +0.015 | +0.038 |
| H7_gap12h_with-tests_stated-reason | +0.058 [-0.056, +0.171] | +0.051 [-0.004, +0.122] | -0.011 | +0.002 |
| H7_gap12h_no-tests_all-reasons | +0.028 [-0.019, +0.065] | +0.067 [+0.009, +0.111] | +0.016 | +0.033 |
| H7_gap12h_no-tests_stated-reason | +0.020 [-0.145, +0.167] | +0.030 [-0.036, +0.094] | -0.068 | +0.008 |
| H7_gap24h_with-tests_all-reasons | +0.032 [-0.013, +0.079] | +0.065 [+0.012, +0.111] | +0.013 | +0.039 |
| H7_gap24h_with-tests_stated-reason | +0.074 [-0.039, +0.201] | +0.058 [-0.002, +0.115] | -0.012 | +0.011 |
| H7_gap24h_no-tests_all-reasons | +0.027 [-0.021, +0.067] | +0.064 [+0.007, +0.109] | +0.015 | +0.034 |
| H7_gap24h_no-tests_stated-reason | -0.026 [-0.222, +0.138] | +0.032 [-0.033, +0.095] | -0.113 | +0.012 |
| H7_gap48h_with-tests_all-reasons | +0.028 [-0.016, +0.075] | +0.056 [+0.007, +0.099] | +0.018 | +0.040 |
| H7_gap48h_with-tests_stated-reason | +0.069 [-0.041, +0.192] | +0.050 [-0.007, +0.108] | -0.012 | +0.007 |
| H7_gap48h_no-tests_all-reasons | +0.024 [-0.022, +0.066] | +0.056 [+0.004, +0.097] | +0.016 | +0.036 |
| H7_gap48h_no-tests_stated-reason | -0.026 [-0.223, +0.139] | +0.028 [-0.036, +0.091] | -0.111 | +0.012 |
| H14_gap12h_with-tests_all-reasons | +0.021 [-0.023, +0.056] | +0.062 [+0.009, +0.107] | +0.022 | +0.048 |
| H14_gap12h_with-tests_stated-reason | +0.053 [-0.065, +0.161] | +0.045 [-0.019, +0.116] | -0.022 | +0.006 |
| H14_gap12h_no-tests_all-reasons | +0.024 [-0.021, +0.061] | +0.062 [+0.005, +0.110] | +0.021 | +0.043 |
| H14_gap12h_no-tests_stated-reason | +0.027 [-0.146, +0.173] | +0.034 [-0.036, +0.103] | -0.065 | +0.014 |
| H14_gap24h_with-tests_all-reasons | +0.025 [-0.019, +0.063] | +0.059 [+0.007, +0.102] | +0.023 | +0.048 |
| H14_gap24h_with-tests_stated-reason | +0.070 [-0.047, +0.176] | +0.049 [-0.020, +0.111] | -0.024 | +0.012 |
| H14_gap24h_no-tests_all-reasons | +0.024 [-0.021, +0.061] | +0.062 [+0.004, +0.110] | +0.022 | +0.045 |
| H14_gap24h_no-tests_stated-reason | -0.012 [-0.207, +0.142] | +0.035 [-0.036, +0.103] | -0.099 | +0.017 |
| H14_gap48h_with-tests_all-reasons | +0.023 [-0.020, +0.062] | +0.056 [+0.004, +0.101] | +0.026 | +0.048 |
| H14_gap48h_with-tests_stated-reason | +0.067 [-0.047, +0.175] | +0.044 [-0.022, +0.104] | -0.023 | +0.011 |
| H14_gap48h_no-tests_all-reasons | +0.023 [-0.022, +0.061] | +0.058 [+0.004, +0.106] | +0.023 | +0.045 |
| H14_gap48h_no-tests_stated-reason | -0.012 [-0.207, +0.144] | +0.033 [-0.036, +0.101] | -0.098 | +0.017 |
| H30_gap12h_with-tests_all-reasons | -0.000 [-0.045, +0.043] | +0.060 [-0.003, +0.128] | +0.020 | +0.050 |
| H30_gap12h_with-tests_stated-reason | +0.030 [-0.077, +0.128] | +0.035 [-0.045, +0.106] | -0.028 | -0.009 |
| H30_gap12h_no-tests_all-reasons | +0.004 [-0.043, +0.044] | +0.062 [-0.009, +0.135] | +0.018 | +0.042 |
| H30_gap12h_no-tests_stated-reason | +0.015 [-0.117, +0.153] | +0.011 [-0.064, +0.091] | -0.038 | -0.019 |
| H30_gap24h_with-tests_all-reasons | +0.003 [-0.043, +0.048] | +0.059 [-0.004, +0.125] | +0.022 | +0.050 |
| H30_gap24h_with-tests_stated-reason | +0.036 [-0.065, +0.143] | +0.037 [-0.044, +0.103] | -0.032 | -0.006 |
| H30_gap24h_no-tests_all-reasons | +0.004 [-0.042, +0.043] | +0.062 [-0.010, +0.134] | +0.019 | +0.043 |
| H30_gap24h_no-tests_stated-reason | -0.010 [-0.159, +0.130] | +0.016 [-0.063, +0.093] | -0.054 | -0.013 |
| H30_gap48h_with-tests_all-reasons | +0.001 [-0.044, +0.045] | +0.057 [-0.003, +0.124] | +0.022 | +0.049 |
| H30_gap48h_with-tests_stated-reason | +0.033 [-0.065, +0.136] | +0.035 [-0.047, +0.097] | -0.033 | -0.006 |
| H30_gap48h_no-tests_all-reasons | +0.003 [-0.046, +0.044] | +0.060 [-0.010, +0.134] | +0.019 | +0.043 |
| H30_gap48h_no-tests_stated-reason | -0.010 [-0.159, +0.130] | +0.015 [-0.062, +0.092] | -0.054 | -0.012 |

## Limits

- About 46 units; one extra high-event unit can move an interval. Windows overlap in what they learn from, so the pooled interval is not a count of independent tests.
- Labels are operator-reported forced unavailability; 58.7% of final forced messages say 'Awaiting information'. The reason filters judge each version on its own text.
- The first rolling windows train on only a few months of data.
- Nothing here concerns the 600 MW unit or any plant outside Belgium.
