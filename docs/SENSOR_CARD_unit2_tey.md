# Sensor card: Unit 2 turbine energy yield (TEY) estimate

Run `20261119T123123Z-69e924b3`, 2026-11-19. Everything below is read from `reports/virtual_sensors/unit2_tey_card.{json,md}`.

## What it is, and what it is not

An estimate of the TEY reading from other tags on the same gas turbine (the UCI gas-turbine data, 36,733 rows, 2011 to 2015). It is `DERIVED`: a **consistency check between tags**, not a measurement, not a forecast, and not a property of the 600 MW Unit 1. It never uses CO, NOX or TEY as inputs (the code refuses a settings file that does). Outside its input envelope it is `NOT_READY`.

## Settings, written before the run

`config/tey_protocol.json` (SHA-256 `c2677b64ebf0…`, declared 2026-11-19T12:19Z). The settings were first committed to git after the run (see `docs/BASELINE.md`), so this is a declared protocol, not a registered pre-registration.

| | |
|---|---|
| Tiers | A0 AT, AP, AH, AFDP · A1 adds TIT, TAT · A2 adds CDP, GTEP |
| Models | ridge (alpha 1) and HistGradientBoosting (depth 4, 300 iterations, rate 0.05), fixed |
| Baselines | B0 fit-row mean; B1 straight line on the single best input of the tier |
| Primary split | fit 2011-12, calibrate 2013, test 2014-15 |
| Paper-style split | fit 2011-13, test 2014-15 (no interval; for comparison with the paper) |
| Interval | split conformal, 90%, acceptable coverage 85 to 95% |
| Pass rule | **S1** upper 95% bound of RMSE(model)/RMSE(B1) below 1 in 2014 and in 2015 separately, **and S2** coverage of the interval in [0.85, 0.95]. Failing either means rejected, not tuned |

The plan text said "train 2011-13, calibrate 2012-13", which overlap; I read it as fit 2011-12 and calibrate 2013, and ran fit 2011-13 as the second design. Three amendments were made after the first run and are listed in the report (circular block bootstrap; extra diagnostics; one post-hoc check). No pass or fail verdict changed.

## Result

No candidate passes. Primary design, test 2014-15, RMSE in MWh (B0 = 14.99):

| tier | series | RMSE | R2 | ratio vs B1, 2014 | ratio vs B1, 2015 | 90% interval coverage | verdict |
|---|---|---|---|---|---|---|---|
| A0 | B1 (AFDP) | 11.74 | 0.386 | | | | |
| A0 | ridge | 10.18 | 0.538 | 0.88 [0.84, 0.92] | 0.86 [0.81, 0.93] | 96.6% | rejected (S2, too wide) |
| A0 | boosting | 12.43 | 0.311 | 1.01 [0.93, 1.11] | 1.09 [1.02, 1.18] | 96.5% | rejected (S1, S2) |
| A1 | B1 (TIT) | 6.13 | 0.833 | | | | |
| A1 | ridge | 4.38 | 0.914 | 0.79 [0.69, 0.93] | 0.65 [0.53, 0.84] | 3.0% | rejected (S2) |
| A1 | boosting | 4.32 | 0.917 | 0.80 [0.69, 0.94] | 0.63 [0.50, 0.81] | 8.0% | rejected (S2) |
| A2 | B1 (CDP) | 2.30 | 0.976 | | | | |
| A2 | ridge | 3.15 | 0.956 | 1.34 [1.21, 1.49] | 1.40 [1.26, 1.55] | 9.7% | rejected (S1, S2) |
| A2 | boosting | 1.82 | 0.985 | 0.79 [0.68, 0.92] | 0.79 [0.71, 0.88] | 60.4% | rejected (S2) |

- **Accuracy.** With the paper's setting (fit 2011-13) boosting on the A2 inputs gives RMSE 1.712 and R2 0.9869 against the paper's 1.744 and 0.9864. The paper's own model is not in this repository, so this shows the figure is attainable, not that it was reproduced. **CDP alone gives R2 0.976**, and boosting beats it by 23 to 28% in RMSE; a ridge fit on the same inputs does worse than CDP alone.
- **Interval.** Residuals in 2013 do not carry to 2014-15, so the interval is wrong everywhere: 3% to 60% coverage for the sensors that matter. No calibrated uncertainty can be shown.
- **Envelope.** 25.9% of 2014-15 rows are `NOT_READY` for A2 (4.1% by range, 21.8% by joint distance only); 3.2% for A1; 2.3% for A0.
- **The 2014 shift (+1.04 MWh near row 359).** The size reproduces for A2 boosting (+1.03, +0.75 to +1.30, after row 359) but the location does not: the residual is already +1.6 in the first 359 rows, and the step sits at the 2013/2014 boundary. It is present in every tier that uses TIT, TAT or GTEP and **absent from a CDP-only line** (−0.21, −0.81 to +0.39). Post-hoc, not declared in advance: GTEP sits about +1.3 standard deviations from its relation to CDP from the start of 2014 (+0.4 in 2013), and TIT about −1.2 then −0.5; TAT stays within 0.4. A CDP-only line is stable after row 359 (but TEY sits 1.7 MWh above it in the first 359 rows), so after row 359 the shift lives in how the other tags relate to CDP and TEY, not in the TEY reading against CDP. **No cause is assigned**; no maintenance log exists.

## Suggested wording for the paper

> A gradient-boosting estimate of the turbine energy yield from the other tags (fit 2011 to 2013) gave RMSE 1.71 MWh and R2 0.987 on 2014 to 2015, but compressor discharge pressure alone gives R2 0.976 (RMSE 2.30 MWh), so we treat the estimate as a consistency check between tags and not as an independent measurement. A 90% interval calibrated on 2013 covered 60% of 2014 to 2015 values, and 26% of those rows lay outside the input envelope learned earlier, so we show no calibrated uncertainty. The mean residual rose by about 1 MWh at the start of 2014 for estimators that use the turbine inlet temperature and exhaust pressure, and not for a line on compressor discharge pressure alone; we make no claim about its cause.

## Limits

The files hold no clock: rows are in file order, about 16% of hours are missing, and blocks of 168 rows are not weeks. One turbine, one site, five years. Intervals for a period of a few hundred rows rest on two or three blocks and are crude. The conformal interval assumes the calibration year resembles the test years, which is exactly what failed. The post-hoc table of drivers against CDP is a lead for the plant's instrument records, not a finding. Nothing here concerns the 600 MW unit or an outage.

## Reproduce

```
python -X utf8 -m scripts.virtual_sensors.tey_eval --merged-repo "C:\Users\sandeep\OneDrive\Documents\AI-SCADA"
python -X utf8 -m pytest scripts/virtual_sensors -q
```

The merged repository is only read. The five CSV hashes are checked against its `data/manifest.json` (CC BY 4.0, DOI 10.24432/C5WC95).
