# Unit 1 forecasting re-evaluation

Run `20261119T111310Z-770edf73`. One week of data (5,674 rows at 2 minutes); results describe this week only.

## 1. Replication of the README numbers

| horizon | README mean RMSE | replica mean RMSE | README mean R2 | replica mean R2 |
|---|---|---|---|---|
| 2min | 3.639 | 3.639 | 0.9983 | 0.9983 |
| 10min | 12.599 | 12.599 | 0.9741 | 0.9741 |
| 30min | 34.491 | 34.491 | 0.8142 | 0.8142 |

## 2. Against persistence (mean over the README's three folds)

| horizon | persistence RMSE | readme_replica RMSE / skill | lr_gap RMSE / skill | lr_gap_no_time RMSE / skill | ridge_change_gap_no_time RMSE / skill | hgb_change_gap_no_time RMSE / skill |
|---|---|---|---|---|---|---|
| 2min | 3.54 | 3.64 / -1.2% | 3.64 / -1.2% | 3.57 / +0.7% | 3.99 / -10.1% | 3.64 / -2.4% |
| 10min | 11.68 | 12.60 / -7.3% | 12.60 / -7.3% | 11.73 / +0.6% | 10.82 / +7.8% | 14.17 / -19.0% |
| 30min | 27.92 | 34.49 / -23.6% | 35.07 / -25.7% | 32.55 / -15.9% | 28.17 / -0.8% | 27.68 / +1.1% |

Skill = 1 - RMSE_model / RMSE_persistence; positive means better than persistence. In this table it is the mean of the three fold skills, so it need not equal 1 - (mean RMSE / mean persistence RMSE) from the columns.

## 3. Final hold-out (last 1,645 rows, gap of h rows, nothing tuned)

| horizon | persistence RMSE | variant | RMSE | R2 | skill | 95% interval |
|---|---|---|---|---|---|---|
| 2min | 3.72 | lr_gap | 5.05 | 0.9976 | -35.7% | [-69.1%, -7.2%] |
| 2min | 3.72 | lr_gap_no_time | 5.05 | 0.9976 | -35.6% | [-68.8%, -7.4%] |
| 2min | 3.72 | ridge_change_gap_no_time | 5.89 | 0.9968 | -58.2% | [-100.8%, -20.8%] |
| 2min | 3.72 | hgb_change_gap_no_time | 3.92 | 0.9986 | -5.2% | [-15.0%, +3.8%] |
| 10min | 12.01 | lr_gap | 11.27 | 0.9882 | +6.1% | [-31.4%, +34.4%] |
| 10min | 12.01 | lr_gap_no_time | 11.48 | 0.9878 | +4.4% | [-33.0%, +31.2%] |
| 10min | 12.01 | ridge_change_gap_no_time | 11.19 | 0.9884 | +6.8% | [-21.5%, +26.1%] |
| 10min | 12.01 | hgb_change_gap_no_time | 14.04 | 0.9818 | -16.9% | [-38.9%, -0.5%] |
| 30min | 28.61 | lr_gap | 43.39 | 0.8280 | -51.6% | [-144.3%, +18.4%] |
| 30min | 28.61 | lr_gap_no_time | 39.54 | 0.8571 | -38.2% | [-120.6%, +21.1%] |
| 30min | 28.61 | ridge_change_gap_no_time | 30.25 | 0.9164 | -5.7% | [-56.3%, +25.5%] |
| 30min | 28.61 | hgb_change_gap_no_time | 32.12 | 0.9058 | -12.2% | [-54.2%, +14.3%] |

## 4. Skill by regime on the final hold-out

| horizon | variant | ramp (past) | steady (past) | ramp (realised) | steady (realised) |
|---|---|---|---|---|---|
| 2min | lr_gap | -5.4% (n=366) | -80.9% (n=1279) | -4.5% (n=426) | -341.1% (n=1219) |
| 2min | lr_gap_no_time | -5.5% (n=366) | -80.5% (n=1279) | -4.6% (n=426) | -339.6% (n=1219) |
| 2min | ridge_change_gap_no_time | -20.8% (n=366) | -113.3% (n=1279) | -17.3% (n=426) | -438.3% (n=1219) |
| 2min | hgb_change_gap_no_time | +4.7% (n=366) | -22.3% (n=1279) | +4.2% (n=426) | -136.1% (n=1219) |
| 10min | lr_gap | +21.6% (n=366) | -26.1% (n=1279) | +33.5% (n=373) | -172.9% (n=1272) |
| 10min | lr_gap_no_time | +20.2% (n=366) | -28.5% (n=1279) | +32.5% (n=373) | -178.9% (n=1272) |
| 10min | ridge_change_gap_no_time | +23.2% (n=366) | -26.9% (n=1279) | +31.4% (n=373) | -161.0% (n=1272) |
| 10min | hgb_change_gap_no_time | +5.3% (n=366) | -61.8% (n=1279) | +7.2% (n=373) | -198.8% (n=1272) |
| 30min | lr_gap | -11.0% (n=366) | -103.1% (n=1279) | +15.8% (n=354) | -456.0% (n=1291) |
| 30min | lr_gap_no_time | -3.3% (n=366) | -83.0% (n=1279) | +20.8% (n=354) | -399.8% (n=1291) |
| 30min | ridge_change_gap_no_time | +17.1% (n=366) | -36.1% (n=1279) | +33.3% (n=354) | -263.5% (n=1291) |
| 30min | hgb_change_gap_no_time | +5.5% (n=366) | -37.4% (n=1279) | +15.0% (n=354) | -230.4% (n=1291) |

Ramp = top quarter of |change| in the training rows. 'Past' regimes use only what is known at time t, so they describe what an operator could act on. 'Realised' regimes are chosen from the outcome itself: persistence is near-perfect by construction when the realised change is small, so steady-realised skill is hugely negative for any model and ramp-realised skill is flattered. Read them as a decomposition of the error, not as a claim.
