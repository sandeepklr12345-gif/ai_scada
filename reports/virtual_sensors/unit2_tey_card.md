# Unit 2 TEY virtual sensor: card results

Run `20261119T123123Z-69e924b3`. Settings `tey_protocol.json` (SHA-256 `c2677b64ebf0`, declared 2026-11-19T12:19:31+00:00) were written before the run; nothing is committed, so this is a declared protocol, not a registered pre-registration. Data: UCI gas-turbine files from the merged repository, read only, 5 of 5 hashes verified against its manifest (CC BY 4.0, DOI 10.24432/C5WC95). Unit 2 gas turbine (UCI data), turbine energy yield estimated from other tags. DERIVED, a consistency check on the TEY reading, not a forecast and not a property of the 600 MW unit.

## Design `primary`: fit [2011, 2012], calibration [2013], test [2014, 2015]
15,039 fit rows, 7,152 calibration rows, 14,542 test rows. RMSE in MWh; ratio is RMSE(model) / RMSE(B1), 95% moving-block interval. B0 = fit-row mean, B1 = best single input of the tier.

| tier | series | RMSE 2014 | RMSE 2015 | RMSE 2014-15 | R2 | ratio vs B1 2014 | ratio vs B1 2015 | 90% interval coverage | NOT_READY | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| A0 | B0 | 13.662 | 16.179 | 14.993 | -0.0024 |  |  |  |  |  |
| A0 | B1 (AFDP) | 10.665 | 12.693 | 11.739 | 0.3855 |  |  |  |  |  |
| A0 | ridge | 9.386 | 10.900 | 10.183 | 0.5376 | 0.880 [0.844, 0.925] | 0.859 [0.807, 0.926] | 96.6% [0.941, 0.988] | 2.3% | rejected (S2) |
| A0 | hgb | 10.732 | 13.873 | 12.427 | 0.3114 | 1.006 [0.928, 1.106] | 1.093 [1.018, 1.184] | 96.5% [0.942, 0.984] | 2.3% | rejected (S1, S2) |
| A1 | B0 | 13.662 | 16.179 | 14.993 | -0.0024 |  |  |  |  |  |
| A1 | B1 (TIT) | 5.725 | 6.496 | 6.128 | 0.8325 |  |  |  |  |  |
| A1 | ridge | 4.529 | 4.236 | 4.383 | 0.9143 | 0.791 [0.691, 0.928] | 0.652 [0.532, 0.838] | 3.0% [0.006, 0.065] | 3.2% | rejected (S2) |
| A1 | hgb | 4.572 | 4.063 | 4.321 | 0.9167 | 0.799 [0.692, 0.942] | 0.625 [0.503, 0.810] | 8.0% [0.053, 0.115] | 3.2% | rejected (S2) |
| A2 | B0 | 13.662 | 16.179 | 14.993 | -0.0024 |  |  |  |  |  |
| A2 | B1 (CDP) | 2.456 | 2.146 | 2.303 | 0.9763 |  |  |  |  |  |
| A2 | ridge | 3.290 | 3.004 | 3.148 | 0.9558 | 1.340 [1.207, 1.492] | 1.400 [1.259, 1.552] | 9.7% [0.062, 0.136] | 25.9% | rejected (S1, S2) |
| A2 | hgb | 1.942 | 1.689 | 1.818 | 0.9853 | 0.791 [0.678, 0.915] | 0.787 [0.705, 0.882] | 60.4% [0.557, 0.648] | 25.9% | rejected (S2) |

## Design `paper_style`: fit [2011, 2012, 2013], calibration none, test [2014, 2015]
22,191 fit rows, 0 calibration rows, 14,542 test rows. RMSE in MWh; ratio is RMSE(model) / RMSE(B1), 95% moving-block interval. B0 = fit-row mean, B1 = best single input of the tier.

| tier | series | RMSE 2014 | RMSE 2015 | RMSE 2014-15 | R2 | ratio vs B1 2014 | ratio vs B1 2015 | 90% interval coverage | NOT_READY | verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| A0 | B0 | 13.616 | 16.185 | 14.976 | -0.0000 |  |  |  |  |  |
| A0 | B1 (AFDP) | 10.164 | 11.666 | 10.953 | 0.4651 |  |  |  |  |  |
| A0 | ridge | 8.556 | 10.741 | 9.727 | 0.5781 | 0.842 [0.794, 0.899] | 0.921 [0.823, 1.049] | none | 2.3% | S1 fails |
| A0 | hgb | 10.661 | 10.271 | 10.465 | 0.5117 | 1.049 [0.960, 1.147] | 0.880 [0.794, 0.980] | none | 2.3% | S1 fails |
| A1 | B0 | 13.616 | 16.185 | 14.976 | -0.0000 |  |  |  |  |  |
| A1 | B1 (TIT) | 5.764 | 6.541 | 6.171 | 0.8302 |  |  |  |  |  |
| A1 | ridge | 4.625 | 4.368 | 4.496 | 0.9099 | 0.802 [0.703, 0.937] | 0.668 [0.548, 0.848] | none | 3.2% | S1 ok |
| A1 | hgb | 4.453 | 4.051 | 4.254 | 0.9193 | 0.773 [0.670, 0.910] | 0.619 [0.506, 0.789] | none | 3.2% | S1 ok |
| A2 | B0 | 13.616 | 16.185 | 14.976 | -0.0000 |  |  |  |  |  |
| A2 | B1 (CDP) | 2.454 | 2.146 | 2.303 | 0.9764 |  |  |  |  |  |
| A2 | ridge | 3.413 | 3.169 | 3.291 | 0.9517 | 1.391 [1.246, 1.547] | 1.477 [1.344, 1.624] | none | 25.9% | S1 fails |
| A2 | hgb | 1.773 | 1.650 | 1.712 | 0.9869 | 0.723 [0.618, 0.837] | 0.769 [0.688, 0.864] | none | 25.9% | S1 ok |

### Against the paper's figures (U2-01: RMSE 1.744 MWh, R2 0.9864 on 2014-15)

The paper's exact model and inputs are not in this repository, so this is a comparison of order and ranking, not a reproduction.

| tier | model | RMSE 2014-15 | R2 |
|---|---|---|---|
| A0 | ridge | 9.727 | 0.5781 |
| A0 | hgb | 10.465 | 0.5117 |
| A1 | ridge | 4.496 | 0.9099 |
| A1 | hgb | 4.254 | 0.9193 |
| A2 | ridge | 3.291 | 0.9517 |
| A2 | hgb | 1.712 | 0.9869 |

## The 2014 shift (U2-02): mean residual, TEY minus estimate, MWh

Documented position: row 359 of the 2014 file, +1.04 MWh. The free search is exploratory and carries no interval. No cause is assigned: no maintenance log exists.

| design | tier | model | calibration 2013 | 2014 rows before the documented row | 2014 rows from it | 2015 | shift at documented row | free shift: first row after, size |
|---|---|---|---|---|---|---|---|---|
| primary | A0 | ridge | +5.39 [+2.29, +8.24] | +6.22 [+3.89, +8.60] | +3.38 [+1.57, +5.33] | +6.26 [+4.82, +7.88] | -2.84 [-5.93, +0.19] | 2013 row 2012, -8.85 |
| primary | A0 | hgb | +4.74 [+1.73, +7.50] | +5.07 [+2.94, +7.39] | +2.54 [+0.82, +4.15] | +7.16 [+5.47, +8.90] | -2.53 [-5.44, +0.12] | 2013 row 5628, +4.40 |
| primary | A0 | B1 (AFDP only) | +5.52 [+1.95, +8.94] | +7.38 [+5.00, +9.92] | +2.76 [+0.24, +5.26] | +8.80 [+7.14, +10.68] | -4.62 [-8.33, -1.03] | 2013 row 1992, -10.45 |
| primary | A1 | ridge | -0.31 [-0.42, -0.18] | +6.22 [+6.15, +6.27] | +4.13 [+3.71, +4.50] | +4.16 [+4.06, +4.26] | -2.09 [-2.51, -1.70] | 2013 row 7142, +4.51 |
| primary | A1 | hgb | -0.36 [-0.47, -0.22] | +5.25 [+4.66, +5.80] | +4.05 [+3.67, +4.41] | +3.54 [+3.29, +3.80] | -1.20 [-1.87, -0.54] | 2013 row 7141, +4.18 |
| primary | A1 | B1 (TIT only) | -0.12 [-1.43, +1.26] | +7.97 [+6.82, +9.05] | +2.69 [+1.64, +3.81] | +3.92 [+2.88, +5.09] | -5.27 [-6.84, -3.70] | 2013 row 5957, +4.16 |
| primary | A2 | ridge | -0.42 [-0.53, -0.30] | +4.57 [+4.51, +4.62] | +2.89 [+2.51, +3.22] | +2.80 [+2.59, +3.00] | -1.68 [-2.06, -1.35] | 2013 row 7142, +3.31 |
| primary | A2 | hgb | -0.39 [-0.48, -0.29] | +1.78 [+1.57, +1.99] | +1.11 [+0.82, +1.44] | +0.85 [+0.65, +1.06] | -0.67 [-1.02, -0.29] | 2013 row 7141, +1.39 |
| primary | A2 | B1 (CDP only) | -0.17 [-0.66, +0.29] | +1.67 [+1.23, +2.09] | -0.26 [-0.86, +0.32] | -0.12 [-0.54, +0.33] | -1.93 [-2.64, -1.23] | 2013 row 1956, -1.95 |
| paper_style | A0 | ridge | n/a | +2.06 [-0.29, +4.36] | +1.78 [+0.30, +3.10] | +3.71 [+1.93, +5.48] | -0.28 [-2.86, +2.56] | 2015 row 2805, +3.43 |
| paper_style | A0 | hgb | n/a | +0.65 [-1.31, +2.73] | +2.03 [+0.07, +3.83] | +4.66 [+3.10, +6.38] | +1.38 [-1.51, +4.07] | 2014 row 6205, +4.58 |
| paper_style | A0 | B1 (AFDP only) | n/a | +4.13 [+1.61, +6.84] | +0.77 [-1.49, +3.01] | +6.05 [+4.36, +7.91] | -3.36 [-6.67, +0.09] | 2014 row 6247, +7.33 |
| paper_style | A1 | ridge | n/a | +6.36 [+6.30, +6.42] | +4.22 [+3.77, +4.64] | +4.29 [+4.20, +4.39] | -2.14 [-2.60, -1.72] | 2014 row 1512, -1.98 |
| paper_style | A1 | hgb | n/a | +5.24 [+4.73, +5.70] | +3.98 [+3.60, +4.32] | +3.65 [+3.42, +3.89] | -1.26 [-1.87, -0.64] | 2014 row 1512, -1.69 |
| paper_style | A1 | B1 (TIT only) | n/a | +8.05 [+6.92, +9.20] | +2.74 [+1.63, +3.87] | +3.97 [+2.86, +5.13] | -5.31 [-6.87, -3.72] | 2014 row 1295, -4.51 |
| paper_style | A2 | ridge | n/a | +4.80 [+4.74, +4.86] | +3.03 [+2.69, +3.35] | +3.04 [+2.90, +3.17] | -1.77 [-2.11, -1.44] | 2014 row 1512, -1.61 |
| paper_style | A2 | hgb | n/a | +1.59 [+1.40, +1.75] | +1.03 [+0.75, +1.30] | +0.92 [+0.74, +1.11] | -0.56 [-0.90, -0.23] | 2014 row 3241, -0.89 |
| paper_style | A2 | B1 (CDP only) | n/a | +1.74 [+1.31, +2.15] | -0.21 [-0.81, +0.39] | -0.07 [-0.51, +0.35] | -1.95 [-2.73, -1.20] | 2014 row 2502, -2.47 |

## Error by operating regime (primary design, RMSE MWh, regimes are terciles of CDP in the fit rows)

| tier | model | low CDP | mid CDP | high CDP |
|---|---|---|---|---|
| A0 | ridge | 7.139 | 6.704 | 14.604 |
| A0 | hgb | 10.334 | 9.614 | 16.126 |
| A1 | ridge | 4.325 | 4.709 | 4.198 |
| A1 | hgb | 4.023 | 4.887 | 4.230 |
| A2 | ridge | 3.055 | 3.454 | 3.020 |
| A2 | hgb | 1.344 | 2.658 | 1.540 |

## Input envelope and error inside / outside it (primary design)

NOT_READY = any input outside its 0.1 to 99.9 percentile range in the fit and calibration rows, or a joint distance above its 99.9th percentile there.

| tier | NOT_READY share of test rows | flagged by range | flagged by joint distance only | inputs outside range (share of test rows) | model | RMSE inside | RMSE outside |
|---|---|---|---|---|---|---|---|
| A0 | 2.3% | 2.2% | 0.1% | AT 1.1%, AP 0.9% | ridge | 10.092 | 13.535 |
| | | | | | hgb | 12.273 | 17.857 |
| A1 | 3.2% | 3.2% | 0.0% | AT 1.1%, AP 0.9%, TIT 0.5%, TAT 0.6% | ridge | 4.385 | 4.303 |
| | | | | | hgb | 4.321 | 4.329 |
| A2 | 25.9% | 4.1% | 21.8% | AT 1.1%, AP 0.9%, TIT 0.5%, TAT 0.6%, GTEP 0.9% | ridge | 3.129 | 3.202 |
| | | | | | hgb | 1.693 | 2.136 |

## Input and TEY level by year (POST-HOC description, not in the declared settings)

Mean (standard deviation) of each tag by year, all rows. Added after the first run showed that inputs of tier A2 fall outside the fit-year range.

| year | AFDP | AH | AP | AT | CDP | GTEP | TAT | TIT | TEY |
|---|---|---|---|---|---|---|---|---|---|
| 2011 | 4.09 (0.66) | 79.17 (13.47) | 1014.17 (6.29) | 17.11 (7.43) | 12.21 (1.15) | 25.66 (4.33) | 544.50 (8.29) | 1084.73 (16.13) | 135.75 (16.21) |
| 2012 | 4.31 (0.83) | 79.07 (14.11) | 1012.26 (6.38) | 18.40 (7.66) | 12.00 (1.05) | 25.18 (4.01) | 546.26 (7.33) | 1082.89 (16.85) | 132.68 (15.30) |
| 2013 | 3.70 (0.81) | 80.46 (14.13) | 1012.00 (6.29) | 17.60 (6.86) | 11.97 (1.13) | 25.11 (4.35) | 545.78 (7.36) | 1081.57 (17.39) | 132.17 (16.35) |
| 2014 | 3.91 (0.71) | 82.14 (13.00) | 1012.38 (5.97) | 18.22 (6.99) | 12.02 (0.95) | 25.74 (3.68) | 547.64 (4.61) | 1078.84 (16.57) | 132.91 (13.60) |
| 2015 | 3.60 (0.61) | 68.65 (13.54) | 1014.51 (6.90) | 17.23 (8.10) | 12.10 (1.14) | 26.13 (4.47) | 546.64 (5.49) | 1078.97 (19.76) | 133.99 (16.18) |

## Do the drivers still sit on their relation to CDP? (POST-HOC, not in the declared settings)

Each driver of tiers A1 and A2 is regressed on CDP in the fit rows (primary design). The table gives the mean residual by period in standard deviations of the fit residual, with a 95% circular-block interval. Zero means the driver is where its relation to CDP says it should be. It asks whether the TEY residual shift sits in TEY or in the inputs.

| driver | fit residual SD | calibration 2013 | 2014 rows before the documented row | 2014 rows from it | 2015 |
|---|---|---|---|---|---|
| TIT | 7.62 | -0.06 [-0.18, +0.05] | -1.17 [-1.38, -0.97] | -0.48 [-0.61, -0.35] | -0.62 [-0.75, -0.49] |
| TAT | 5.25 | -0.06 [-0.18, +0.05] | -0.05 [-0.27, +0.15] | +0.37 [+0.25, +0.47] | +0.23 [+0.10, +0.36] |
| GTEP | 0.465 | +0.38 [+0.26, +0.50] | +1.34 [+1.27, +1.40] | +1.33 [+1.17, +1.48] | +1.57 [+0.97, +2.19] |

## Amendments after the first run

- 2026-11-19T12:28:21+00:00: Bootstrap changed from a moving block that does not wrap to a circular block, so rows near the ends of a short period are as likely to be drawn as the others. In the first run the interval for the 359-row period (2014 rows before the documented row) sat at the upper edge of its own point estimate, which is the end-effect of the non-wrapping version. No pass or fail verdict changed; the interval for that period moved from [6.13, 6.24] to [6.15, 6.27] for A1 ridge. Intervals for periods of only a few blocks remain crude.
- 2026-11-19T12:28:21+00:00: Added diagnostics after seeing the first results: drift rows for B1 (the best single input), the split of NOT_READY rows into range and joint-distance flags, error inside and outside the envelope, and a table of input and TEY levels by year (labelled post-hoc in the report). The first run showed inputs of tier A2 outside the fit-year range for about a quarter of test rows and a 2014 residual shift whose size depends on the tier. No existing number or criterion was changed; the extra bootstrap draws shift the random stream, so intervals differ in the last digit from the first run.
- 2026-11-19T12:30:45+00:00: Added a post-hoc check of whether TIT, TAT and GTEP still sit on their straight-line relation to CDP, by the same periods as the TEY residual. The TEY residual shift differed by tier and the CDP-only line showed none, so the question became whether the shift sits in the extra inputs. Own random stream; no declared result or criterion changed.

## Limits

- Files hold no clock; rows are in file order and about 16% of hours are missing, so blocks of 168 rows are not weeks and gaps cannot be located.
- A period of a few hundred rows holds only two or three blocks, so its interval is crude; a narrow interval there means the residuals are close to constant, not that the mean is known precisely.
- One turbine, one site, five years. Seven duplicate rows are kept.
- The interval is split conformal on one calibration year; it assumes the calibration year resembles the test years, which is the question the drift check asks.
- A2 contains CDP and GTEP, which are strongly tied to TEY by the turbine's own physics. Its accuracy is a consistency check between sensors, not independent evidence of the energy yield.
- Not a forecast, no outage claim, nothing here concerns the 600 MW unit.
