# CEA daily outage report: descriptive study

Run `20261121T202301Z-87588d9b`. Protocol `cea_descriptive_protocol.json` (SHA-256 `3965c88b3026`, declared 2026-11-19T16:37:38Z), written before any duration, gap or overlap was computed. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

**Decision: descriptive_only: no rates, no AUC.**

## Reproduction of the register

7752 register events, 7752 groups in the parsed daily rows; 0 register events and 0 groups unmatched. Derived fields that differ: start_utc 0, first or last seen date 0 / 0, duration 0.

## Grouping

- Events that would merge if station names were normalised: 1.
- Events with a presence gap (listed, absent, listed again): 248 (3.2%); gap length median 1.0 days.
- Same station and unit listed with two start times on one day: 0 unit-days, 0 events.
- Hand-off pairs (a row without a return vanishes and a new start appears the next day): 496, 58.4% of the 849 rows without a return.
- Events that overlap another event of the same unit: 273 (3.5%).
- Events whose reason text changed between days: 488.

PDF recall: 58,862 date-time tokens in the text against 58,862 parsed start and return times; 0 of 365 PDFs differ (net +0).

Stratified sample: 99 of 100 events pass every check. Listed-row checks {'strict': 311}; day-before and day-after checks {'absent': 171, 'present': 2}. Failing events: 1.

## Clock

- Rows with a start later than the end of their own report day: 0; with a return later than that: 0 (of 51,952 rows).
- Starts at exactly 00:00: 4.61% (even spread would give 0.07%); starts at minute 00: 10.5% (even spread 1.7%).
- If the clock were UTC, the start date would differ for 25.7% of events.
- Published returns whose last listing day is the return date: 99.9% (days between, clipped: {'-2': 0, '-1': 0, '0': 6740, '1': 1, '2': 1, '3': 7}).
- Durations and counts do not depend on the zone. Only alignment with other series (weather, demand, other countries) does. The files cannot identify the zone.

## How events enter the report

- First listed on the start date: 95.2% of 7565 events starting inside the window; days after start: {'-1': 0, '0': 7203, '1': 157, '2': 39, '3': 166}.
- Closed events shorter than 24 h: 3200 (47.4% of closed events); their listing lag in days: {'-1': 0, '0': 3165, '1': 35, '2': 0, '3': 0}.

## Durations (Kaplan-Meier with delayed entry, hours from start)

Primary treatment: a row that left the report with no return time is an event at the end of its last listing day. Median with 95% interval; survival at 24 h, 7 d, 30 d, 90 d.

| Group | n | Events | Censored | Median h | S(24 h) | S(7 d) | S(30 d) | S(90 d) |
|---|---|---|---|---|---|---|---|---|
| all events | 7751 | 7598 | 153 | 31.6 (29.9 to 33.4) | 0.54 | 0.13 | 0.04 | 0.00 |
| class: planned | 321 | 303 | 18 | 749.2 (636.7 to 833.1) | 0.98 | 0.87 | 0.53 | 0.01 |
| class: forced | 5693 | 5573 | 120 | 48.3 (46.5 to 50.5) | 0.68 | 0.13 | 0.03 | 0.00 |
| class: other | 1737 | 1722 | 15 | 4.4 (4.2 to 4.6) | 0.01 | 0.00 | 0.00 | 0.00 |
| forced, equipment cause | 4071 | 4026 | 45 | 49.1 (47.3 to 51.0) | 0.72 | 0.11 | 0.02 | 0.00 |
| forced, non_equipment cause | 1507 | 1435 | 72 | 43.7 (34.7 to 51.1) | 0.57 | 0.20 | 0.04 | 0.00 |
| forced, other cause (unknown, planned_work) | 115 | 112 | 3 | 46.8 (37.2 to 61.8) | 0.66 | 0.15 | 0.04 | 0.01 |
| forced equipment: boiler | 2499 | 2484 | 15 | 55.0 (53.4 to 56.7) | 0.83 | 0.08 | 0.01 | 0.00 |
| forced equipment: turbine | 428 | 423 | 5 | 32.1 (25.8 to 43.1) | 0.56 | 0.18 | 0.04 | 0.01 |
| forced equipment: generator_electrical | 574 | 563 | 11 | 14.5 (13.1 to 18.5) | 0.41 | 0.13 | 0.04 | 0.01 |
| forced equipment: auxiliaries | 503 | 491 | 12 | 53.2 (44.6 to 58.7) | 0.72 | 0.18 | 0.04 | 0.01 |
| forced equipment: control_instrumentation | 60 | 59 | 1 | 8.7 (5.2 to 11.8) | 0.32 | 0.06 | 0.02 | n/a |
| forced equipment: nuclear_island | 7 | 6 | 1 | 53.4 (24.0 to 177.0) | 0.83 | 0.17 | 0.00 | 0.00 |

Other treatments of rows without a return time (median h and S(7 d)):

| Treatment | Group | n | Median h | S(7 d) |
|---|---|---|---|---|
| lower | all events | 7751 | 29.4 (27.2 to 31.3) | 0.13 |
| lower | forced, equipment cause | 4071 | 47.3 (45.6 to 49.0) | 0.11 |
| upper | all events | 7751 | 35.8 (33.6 to 37.8) | 0.13 |
| upper | forced, equipment cause | 4071 | 51.6 (50.2 to 53.6) | 0.11 |
| censored | all events | 7751 | 35.6 (33.1 to 37.8) | 0.15 |
| censored | forced, equipment cause | 4071 | 53.3 (51.3 to 54.9) | 0.13 |

Sensitivities for forced events with an equipment cause:

| Variant | n | Events | Median h | S(7 d) |
|---|---|---|---|---|
| as_primary | 4071 | 4026 | 49.1 (47.3 to 51.0) | 0.11 |
| hand_off_pairs_merged | 3779 | 3733 | 53.8 (51.9 to 55.3) | 0.12 |
| events_in_an_overlap_dropped | 3932 | 3888 | 48.5 (46.9 to 50.8) | 0.10 |
| left_truncated_dropped | 4031 | 3989 | 49.0 (47.2 to 51.0) | 0.11 |
| cause_from_latest_printed_reason | 4071 | 4026 | 49.1 (47.3 to 51.0) | 0.11 |
| cause_from_longest_printed_reason | 4103 | 4058 | 49.3 (47.4 to 51.2) | 0.11 |
| post hoc: fragments merged by state, unit and start | 3952 | 3907 | 48.7 (47.0 to 50.8) | 0.10 |

Post hoc (added after the first look at the durations and after one sample event failed, not in the declared settings):

- Class `other` is 1736 events with no class stated (every MW column was 0.00 on the only day they were listed) and 2 with mixed classes. Of the 3202 closed events shorter than 24 h, 50.8% have no class stated and 49.1% are classed forced. An event with no class was only ever listed with zero MW, so whether it was forced or planned is unknown, and the forced curves leave these events out.
- Station names are cut at page breaks: 65 station texts are a leading or trailing part of a longer text in the same state (407 events), and 289 events (3.7%) share their state, unit and start time with another event under a different station text. 0 event keys span several states. Event and unit counts are therefore overstated, and station-level figures are not reliable.


Dropped or floored in the primary run: {'no_usable_end': 1, 'exit_not_after_entry': 0, 'floored_to_minimum': 17}.

## Cause groups

- Forced events: 5693; equipment cause 4071 (71.5%), non-equipment cause 1507, other cause 115.
- Non-equipment split (all classes): {'reserve_or_low_schedule': 1735, 'grid_or_commercial': 144, 'fuel_or_water_supply': 60, 'other_non_equipment': 9}.
- Mapping applied again to the stored texts differs from the register for 0 of 7752 events.
- With a leading word boundary on every pattern, 0 events (0.0%) change group; largest: [].
- Reasons cut at a page break or reworded: 488 events; group changes if the latest printing alone is used: 0, if the longest: 86.

| Cause group | planned | forced | other |
|---|---|---|---|
| auxiliaries | 0 | 503 | 158 |
| boiler | 0 | 2499 | 527 |
| control_instrumentation | 0 | 60 | 51 |
| generator_electrical | 0 | 574 | 346 |
| non_equipment | 3 | 1507 | 438 |
| nuclear_island | 0 | 7 | 0 |
| planned_work | 306 | 22 | 14 |
| turbine | 0 | 428 | 177 |
| unknown | 12 | 93 | 27 |

## Roster test

796 units have an event. No independent unit list was supplied. Units seen in the outage rows are not independent: they are the units that had an event, so they cannot supply units at risk with none.

Concentration: 797 units at 272 stations; the top 3 stations hold 14.7% of events, the top 10 24.4%.

## Limits

- The report lists units that are out; units that never had an event are absent, so no event rate per unit-year exists in these files.
- Time zone is assumed. Durations and survival do not depend on it.
- Events shorter than the report's own cadence may be missed or seen late (see the listing lag above).
- Cause groups come from keyword rules on free text and are a coarse guide, not a diagnosis.
- India only. Nothing here concerns the 600 MW unit.
