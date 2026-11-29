# Unit 1 workbook audit

Run `20261119T104156Z-d21534a9`. File `600 MW unit one-week operating data.xlsx` (sha256 `5f03b0d08665bfa6...`). 5,674 rows, 78 columns = 1 time label + 77 numeric tags.

- Missing cells: 0; duplicate rows: 0; constant tags: 0; tags without a unit: 0.
- Clock: 9/1  0:00:00 to 9/8  21:06:00, no year, no time zone. Step sizes in seconds: {120: 5673}; irregular steps: 0.
- Power output: 291.3 to 611.4 MW, mean 428.6.
- Exact duplicate tag groups: 10 (leaving 67 distinct series of 77); near-duplicate pairs (|r| >= 0.9999): 13.
- Tags flat for an hour or more: 7.

## Near-duplicate pairs

| tag A | tag B | r | identical values |
|---|---|---|---|
| A-side primary desuperheater water flow rate | B-side primary desuperheater water flow rate | 1.000000 | True |
| A-side secondary desuperheater water flow rate | B-side secondary desuperheater water flow rate | 1.000000 | True |
| A-side continuous blowdown flow rate | B-side continuous blowdown flow rate | 1.000000 | True |
| A-side air preheater outlet primary air temperature | A-side air preheater outlet primary air temperature 2 | 1.000000 | True |
| A-side air preheater outlet flue gas temperature 1 | A-side secondary air preheater outlet flue gas temperature | 1.000000 | True |
| A-side air preheater outlet flue gas temperature 2 | A-side air preheater outlet flue gas temperature | 1.000000 | True |
| B-side air preheater outlet flue gas temperature 1 | B-side secondary air preheater outlet flue gas temperature | 1.000000 | True |
| B-side air preheater outlet flue gas temperature 3 | B-side air preheater outlet flue gas temperature | 1.000000 | True |
| A-side air preheater outlet secondary air temperature | Air preheater outlet secondary air temperature 2 | 1.000000 | True |
| B-side air preheater outlet primary air temperature | B-side air preheater outlet primary air temperature 2 | 1.000000 | True |
| B-side air preheater outlet primary air temperature 1 | B-side air preheater outlet primary air temperature 3 | 0.999912 | False |
| B-side air preheater outlet primary air temperature | B-side air preheater outlet primary air temperature 1 | 0.999905 | False |
| B-side air preheater outlet primary air temperature 1 | B-side air preheater outlet primary air temperature 2 | 0.999905 | False |

## Long flat runs

| tag | samples | value |
|---|---|---|
| Reheater spray water flow rate | 354 | -0.46387 |
| #2 coal mill A-side output | 31 | 0.08545 |
| #4 coal mill A-side output | 33 | 27.7344 |
| #5 coal mill B-side output | 435 | -0.06714 |
| #6 coal mill A-side output | 240 | 0.02441 |
| #6 coal mill B-side output | 480 | 0.05493 |
| Boiler efficiency | 359 | 93.5 |

Units present: %, MPa, MW, g/kWh, kJ/kWh, t/h, ℃.
