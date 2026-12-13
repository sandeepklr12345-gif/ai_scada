# Model card: Unit 1 (600 MW) power forecasters

Written 2026-11-19 from run `20261119T111310Z-770edf73` (`reports/forecasting/unit1_forecast_eval.{json,md}`). Everything below describes one week of one unit.

## The models

Three frozen scikit-learn `LinearRegression` models, one per horizon (+2, +10, +30 minutes), predicting the **power level in MW**. Inputs are 119 features: 71 raw tags, 44 lag features (lags 1, 2, 5 and 10 samples of 11 tags) and 4 clock features (hour, minute, day of week, day of month). The list is `models/forecasting/600mw/600mw_forecasting_feature_manifest.json`; the models were refit on all 5,649 usable rows (`600mw_forecasting_model_metadata.json`).

Data: `data/raw/600mw/600 MW unit one-week operating data.xlsx`, 5,674 rows at 2 minutes (see `docs/DATASHEET.md`). Intended use: research prototype for short-term load forecasts next to a deviation alert. Not validated for operation.

## Release criterion and temporal robustness

The README reports mean R2 and RMSE over three chronological folds (train on the first 60, 70 and 80% of rows, test on the next 20%), with no gap in the original linear model fit. Persistence is the required comparison on identical test rows.

**Reproduced.** Rebuilding the 119 features from the workbook matches the stored feature file (largest difference 2e-13 over 5,649 rows), and the folds give RMSE 3.639 / 12.599 / 34.491 MW and R2 0.9983 / 0.9741 / 0.8142, equal to the README to three decimals.

**But the models do not beat persistence** (forecast = current MW), scored on the same folds:

| Horizon | Persistence RMSE | README model RMSE | Skill (mean of 3 folds) | R2: persistence / model |
|---|---|---|---|---|
| +2 min | 3.54 MW | 3.64 MW | -1.2% | 0.9983 / 0.9983 |
| +10 min | 11.68 MW | 12.60 MW | -7.3% | 0.9808 / 0.9741 |
| +30 min | 27.92 MW | 34.49 MW | -23.6% | 0.8921 / 0.8142 |

Skill = 1 - RMSE_model / RMSE_persistence. Persistence alone scores the same or a higher R2, so the README's R2 values are not evidence of forecasting skill. By fold the models win fold 2 at every horizon (+12.9% at +2 min, +34.4% at +10, +23.1% at +30) and lose fold 3 everywhere and fold 1 at +10 and +30 min (-38.6%, -55.8%).

## What changes the result (fixed settings, nothing tuned)

Mean skill over the same three folds; "gap" drops the last h training rows so no training target falls in the test period.

| Variant | +2 | +10 | +30 |
|---|---|---|---|
| README models | -1.2% | -7.3% | -23.6% |
| + gap | -1.2% | -7.3% | -25.7% |
| + no clock features | +0.7% | +0.6% | -15.9% |
| Ridge on the change from the current value | -10.1% | +7.8% | -0.8% |
| HistGradientBoosting on the change | -2.4% | -19.0% | +1.1% |

- The gap barely matters; the **clock features** matter. With a year-less label the pipeline uses a placeholder year (1900), and in a one-week file the day features act like a time index: the test days carry values never seen in training.
- Modelling the **change** from the current value helps at +10 min, not at +2 min.

Final hold-out (last 1,645 rows, gap of h rows, 1,000-resample moving-block bootstrap; persistence RMSE 3.72 / 12.01 / 28.61 MW). Skill and 95% interval:

| Variant | +2 | +10 | +30 |
|---|---|---|---|
| Linear, no clock | -35.6% [-68.8, -7.4] | +4.4% [-33.0, +31.2] | -38.2% [-120.6, +21.1] |
| Ridge on the change | -58.2% [-100.8, -20.8] | +6.8% [-21.5, +26.1] | -5.7% [-56.3, +25.5] |
| HGB on the change | -5.2% [-15.0, +3.8] | -16.9% [-38.9, -0.5] | -12.2% [-54.2, +14.3] |

**No variant beats persistence with an interval that excludes zero.** At +2 min the linear variants are clearly worse (intervals entirely below zero). At +30 min all point estimates are negative with intervals that span zero. At +10 min the linear models are 4 to 7% better, also with intervals that span zero, while HGB on the change is worse.

## Delta-target release check

A candidate must lower mean chronological RMSE relative to persistence at **all three horizons** and pass the provenance gate. The frozen linear models remain available for reproducibility. No candidate qualified. A win on one horizon cannot justify silently replacing the suite.

| Mean fold RMSE (MW) | +2 min | +10 min | +30 min |
|---|---:|---:|---:|
| Persistence | 3.54 | 11.68 | 27.92 |
| Ridge | 3.99 | 10.82 | 28.17 |
| LightGBM | 3.66 | 13.91 | 28.02 |
| HistGradientBoosting | 3.64 | 14.17 | 27.68 |

Run `python -m scripts.forecasting_eval.delta_benchmark` with the local workbook. Each candidate predicts the change from current MW using the 115 non-clock predictors. All use the original 5,649 rows and three chronological windows above. Each fit drops the last 1, 5 or 15 training rows to keep its targets outside the test interval. The overlapping test intervals are not independent. [Fold results and hashes](../reports/forecasting/delta_benchmark.json) record LightGBM 4.6.0 and the input fingerprint. This comparison does not establish fault detection accuracy.

## Where the skill is

Regimes defined from information available at time t (ramp = |P(t) - P(t-10 min)| in the top quarter of training rows). Hold-out skill:

| Variant | Horizon | Ramp (n=366) | Steady (n=1,279) |
|---|---|---|---|
| Linear, no clock | +10 | +20.2% | -28.5% |
| Ridge on the change | +10 | +23.2% | -26.9% |
| Ridge on the change | +30 | +17.1% | -36.1% |
| HGB on the change | +2 | +4.7% | -22.3% |

The models help while load is already moving and add noise when it is steady. A gate that falls back to persistence in steady running is the obvious next candidate (the paper describes one at +2 min); it is not added here because choosing it after seeing these numbers would be tuning on the hold-out. It should be fixed in advance and checked on another week. Regimes defined from the realised change are in the report but are conditioned on the outcome and should not be quoted.

## Limits

- One unit, one week (189 h), no season, no year or time zone. The hold-out is 2.3 days of strongly autocorrelated data, hence the wide intervals.
- Settings were fixed, not tuned; a tuned model might do better, but it would need a held-out week it has not seen.
- The paper's own Unit 1 models (gated HGB at +2 min, ridge on 22 features at +10 min, HGB at +30 min) are in the merged repository, not here, so its 15.1 / 23.5 / 21.7% skill figures are **neither reproduced nor contradicted** (claim U1-01).
- The README's historical-replay rows (R2 0.9993 / 0.9893 / 0.9413) were not re-scored and could not be reproduced (claim R-03). They are typed into `scripts/validation/generate_600mw_validation_report.py`, not computed by any script here. Refitting on all 5,649 rows and scoring the same rows gives RMSE 2.82 / 7.67 / 16.99 MW, and the stated +2 min RMSE (2.34 MW) is below what any linear model can reach on those rows and targets.

## Suggested wording

"R2 0.998 / 0.974 / 0.814 at +2 / +10 / +30 min; persistence RMSE is 3.5 / 11.7 / 27.9 MW against 3.6 / 12.6 / 34.5 MW for the model, so the frozen linear models do not beat persistence on this week." Quote skill only with an interval, for a model built and checked as above. The README carries a short version of this caveat under its validation table since 2026-11-19.

## Reproduce

```
python -m scripts.forecasting_eval.unit1_eval --check-features data/features/600mw/candidates/feature_set_D_full_candidate_pool.csv
python -m pytest scripts/forecasting_eval -q
```

About 75 s, half of it reading the workbook. `--check-features` is optional and needs the local feature file.
