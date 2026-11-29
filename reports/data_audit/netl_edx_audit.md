# NETL EDX DANCE4CFDD plant data audit

Run `20261121T213654Z-b1d6d6c4`. 698,280 training rows and 614,820 test rows, 21 tags. Values are normalised by the provider, so physical units cannot be recovered.

- Training 2018-01-01 00:00:00 to 2019-04-30 23:59:00; test 2019-05-01 00:00:00 to 2020-06-30 23:59:00. Test continues training: True (gap 1 min).
- Step sizes in seconds: training {60: 698277, 3660: 2}, test {60: 614818, 3660: 1}; duplicates 0 and 0.
- Blank minutes (every tag missing): training 11,520, test 12,960. Whole blank days: 8 and 9; on the 1st of a month: 8 and 9. Rows with only some tags missing: 0 and 0.
- Tags scaled to exactly 0 and 1 over both files: 21 of 21.
- Label-like columns: none. Exact duplicate tag groups: 0; near-duplicate pairs: 0.

## Blank days

Training: 2018-02-01, 2018-03-01, 2018-05-01, 2018-06-01, 2018-07-01, 2018-08-01, 2018-10-01, 2019-01-01.

Test: 2019-06-01, 2019-08-01, 2019-10-01, 2019-12-01, 2020-01-01, 2020-02-01, 2020-03-01, 2020-05-01, 2020-06-01.

## Tags flat at the same time

A tag is flat when its value repeats exactly for 60 minutes or more. For each share of tags, the minutes in which at least that share is flat at once, and the longest unbroken stretch. All four shares are shown; none is selected. A blank day beside a stretch hides where it really starts or ends.

| file | at least | minutes | share of non-blank minutes | longest stretch |
|---|---|---|---|---|
| train | 25% of tags | 181,348 | 26.4% | 2018-04-02 13:29:00 to 2018-04-30 23:59:00 (28.4 days) |
| train | 50% of tags | 61,848 | 9.0% | 2018-11-16 12:01:00 to 2018-11-28 07:27:00 (11.8 days) |
| train | 75% of tags | 7,683 | 1.1% | 2018-11-10 03:32:00 to 2018-11-10 12:43:00 (0.4 days) |
| train | 90% of tags | 24 | 0.0% | 2018-11-01 18:23:00 to 2018-11-01 18:37:00 (0.0 days) |
| test | 25% of tags | 65,410 | 10.9% | 2020-03-12 18:53:00 to 2020-03-15 00:35:00 (2.2 days) |
| test | 50% of tags | 6,661 | 1.1% | 2019-08-20 09:11:00 to 2019-08-21 14:38:00 (1.2 days) |
| test | 75% of tags | 66 | 0.0% | 2019-08-20 18:20:00 to 2019-08-20 19:17:00 (0.0 days) |
| test | 90% of tags | 0 | 0.0% | none |

## Tags

| tag | description | decimals | minutes in flat runs, train / test | longest flat train (min, value, ends) | longest flat test (min, value, ends) | test mean shift (train SD) |
|---|---|---|---|---|---|---|
| DEA-LVL | DEAERATOR LEVEL | 4 | 14.2% / 5.9% | 17007 at 0.0123, 2018-11-28 07:27 | 1658 at 0.0123, 2019-10-31 10:43 | +0.10 |
| BRG-OIL-P | BRG OIL | 4 | 31.5% / 14.5% | 40951 at 0.2811, 2018-04-30 23:59 | 1813 at 0.2811, 2019-08-21 15:23 | +0.45 |
| DISC-P | DISCH PRESS | 4 | 23.1% / 19.5% | 17007 at 0.0013, 2018-11-28 07:27 | 14386 at 0.0006, 2020-03-22 09:33 | +0.01 |
| DMD | DEMAND | 4 | 29.2% / 26.5% | 65521 at 0.2031, 2018-11-16 12:00 | 40320 at 0.2031, 2020-02-29 23:59 | +0.02 |
| F | FLOW | 4 | 22.0% / 16.9% | 17007 at 0.0058, 2018-11-28 07:27 | 1874 at 0.0066, 2020-02-12 03:51 | -0.29 |
| IB-BRG | INBD BRG | 4 | 10.6% / 5.8% | 33181 at 0, 2018-11-11 23:31 | 1658 at 0, 2019-10-31 10:43 | +0.14 |
| KPPH-F | FLOW | 4 | 27.4% / 25.1% | 44087 at 0, 2018-11-01 14:46 | 40320 at 0, 2020-02-29 23:59 | -0.17 |
| OB-BRG | OTBD BRG | 4 | 9.5% / 3.2% | 33171 at 0, 2018-11-11 23:19 | 1658 at 0, 2019-10-31 10:43 | +0.18 |
| SEAL-WTR-T | SEAL H2O | 4 | 16.4% / 12.6% | 21129 at 0, 2018-12-13 10:47 | 1658 at 0, 2019-10-31 10:43 | +0.35 |
| SPD | SPEED | 4 | 28.1% / 25.2% | 29164 at 0.0105, 2018-11-01 14:47 | 30741 at 0.0105, 2020-03-23 09:20 | +0.02 |
| TBRG | THRST BRG | 4 | 19.0% / 0.7% | 42425 at 0.8011, 2018-04-30 23:59 | 1813 at 0.8011, 2019-08-21 15:23 | +0.53 |
| BRG-2-MTL-T | BEARING 2 METAL TEMP | 4 | 12.3% / 5.7% | 40951 at 0, 2018-04-30 23:59 | 1813 at 0, 2019-08-21 15:23 | +0.33 |
| BRG-3-MTL-T | BEARING 3 METAL TEMP | 4 | 22.4% / 12.5% | 40951 at 0, 2018-04-30 23:59 | 1813 at 0, 2019-08-21 15:23 | -0.00 |
| BRG-4-MTL-T | BEARING 4 METAL TEMP | 4 | 21.0% / 13.9% | 40951 at 0, 2018-04-30 23:59 | 1813 at 0, 2019-08-21 15:23 | +0.01 |
| CAS-N-DRN-T | NORTH CASING DRAIN TEMP | 4 | 3.3% / 0.9% | 17007 at 0, 2018-11-28 07:27 | 1658 at 0, 2019-10-31 10:43 | +0.49 |
| CAS-S-DRN-T | SOUTH CASING DRAIN TEMP | 4 | 3.4% / 0.9% | 17007 at 0, 2018-11-28 07:27 | 1658 at 0, 2019-10-31 10:43 | +0.53 |
| EXH-HOOD-T | EXH HOOD TEMP | 4 | 30.8% / 34.0% | 17007 at 0.6862, 2018-11-28 07:27 | 1658 at 0.6862, 2019-10-31 10:43 | +0.14 |
| HP-DRN-T | HP DRAIN TEMP | 4 | 12.8% / 0.6% | 82952 at 0, 2018-11-28 14:31 | 1658 at 0, 2019-10-31 10:43 | +0.24 |
| OIL-T | TURBIN OIL TEMP | 4 | 13.0% / 11.8% | 17007 at 0, 2018-11-28 07:27 | 1658 at 0, 2019-10-31 10:43 | +0.37 |
| TURB-HP-BRG | TURB HP BRG | 4 | 7.7% / 0.7% | 40951 at 0, 2018-04-30 23:59 | 1813 at 0, 2019-08-21 15:23 | +0.36 |
| TURB-LP-BRG | TURB LP BRG | 4 | 7.7% / 0.7% | 40951 at 0, 2018-04-30 23:59 | 1813 at 0, 2019-08-21 15:23 | +0.36 |

Descriptions shared by several tags: FLOW: F, KPPH-F.

Files: plant_data/train_data_round.csv 115,161,432 B sha256 51b258a2cabba48b...; plant_data/test_data_round.csv 101,042,172 B sha256 304bc84c1ed99ea7...; plant_data/tags.csv 500 B sha256 57e54100860adfec....
