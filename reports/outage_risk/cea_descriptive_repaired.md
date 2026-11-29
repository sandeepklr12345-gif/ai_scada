# CEA daily outage report: descriptive study on the repaired events

Run `20261121T202339Z-87588d9b`. Adoption protocol `cea_adoption_protocol.json` (SHA-256 `bcc29775efc0`, declared 2026-11-19T19:22:38Z), written before this study was run on the repaired rows. **Post hoc:** the project owner adopted the repaired events after the repair failed one declared acceptance count. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

**The repair's declared verdict is unchanged: repair failed: keep the unrepaired results; any change to the rule is post hoc.** Events sharing state, unit and start: 55 against a limit of 29; 47 of the 55 in excess are different stations listed on the same days (post hoc).

433 page-break pairs were joined (866 of 51,952 daily rows). Settings are those of the descriptive protocol, unchanged; the PDF sample is redrawn from the repaired events, a cut row is checked as its two printed halves, and the date-time token count is on the rows as parsed.

## Unrepaired and repaired side by side

| | Unrepaired | Repaired |
|---|---|---|
| Events | 7,752 | 7,518 |
| Units (station and unit number) | 797 | 668 |
| Stations | 272 | 221 |
| Events in excess of state, unit and start keys | 289 | 55 |
| Station texts that are part of a longer text in the same state | 65 | 3 |
| Events with such a station text | 407 | 148 |
| Hand-off pairs | 496 | 500 |
| Events in an overlap | 273 | 268 |
| Events with a presence gap | 248 | 156 |
| Events with more than one printed reason | 488 | 341 |
| Events that merge under normalised names | 1 | 1 |
| All events, median h | 31.6 (29.9 to 33.4); S(7 d) 0.129 | 30.8 (28.9 to 32.8); S(7 d) 0.121 |
| Forced equipment, median h | 49.1 (47.3 to 51.0); S(7 d) 0.109 | 48.5 (46.8 to 50.8); S(7 d) 0.103 |
| Share of events at the top 3 stations | 14.7% | 15.4% |

Top 3 stations after the repair: SHREE CEMENT LTD TPS (853), WANAKBORI TPS (158), OBRA TPS (149).

## Study on the repaired events (the numbers below are the repaired ones)

In this run the "register" is the set of events rebuilt from the repaired rows with the builder's rules, which reproduce the stored register on the unrepaired rows; the next section is a consistency check, not a reproduction of the stored file.


Run `20261121T202339Z-87588d9b`. Protocol `config/cea_descriptive_protocol.json` (SHA-256 `3965c88b3026`, declared 2026-11-19T16:37:38Z), written before any duration, gap or overlap was computed. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

**Decision: descriptive_only: no rates, no AUC.**

## Consistency of the rebuilt events

7518 register events, 7518 groups in the parsed daily rows; 0 register events and 0 groups unmatched. Derived fields that differ: start_utc 0, first or last seen date 0 / 0, duration 0.

## Grouping

- Events that would merge if station names were normalised: 1.
- Events with a presence gap (listed, absent, listed again): 156 (2.1%); gap length median 1.0 days.
- Same station and unit listed with two start times on one day: 0 unit-days, 0 events.
- Hand-off pairs (a row without a return vanishes and a new start appears the next day): 500, 76.3% of the 655 rows without a return.
- Events that overlap another event of the same unit: 268 (3.6%).
- Events whose reason text changed between days: 341.

PDF recall: 58,862 date-time tokens in the text against 58,862 parsed start and return times; 0 of 365 PDFs differ (net +0).

Stratified sample: 100 of 100 events pass every check. Listed-row checks {'strict': 322}; day-before and day-after checks {'absent': 166}. Failing events: 0. Cut rows checked as two printed halves: 2.

## Clock

- Rows with a start later than the end of their own report day: 0; with a return later than that: 0 (of 51,519 rows).
- Starts at exactly 00:00: 4.60% (even spread would give 0.07%); starts at minute 00: 10.4% (even spread 1.7%).
- If the clock were UTC, the start date would differ for 25.6% of events.
- Published returns whose last listing day is the return date: 99.9% (days between, clipped: {'-2': 0, '-1': 0, '0': 6702, '1': 1, '2': 1, '3': 7}).
- Durations and counts do not depend on the zone. Only alignment with other series (weather, demand, other countries) does. The files cannot identify the zone.

## How events enter the report

- First listed on the start date: 97.6% of 7331 events starting inside the window; days after start: {'-1': 0, '0': 7158, '1': 103, '2': 21, '3': 49}.
- Closed events shorter than 24 h: 3174 (47.3% of closed events); their listing lag in days: {'-1': 0, '0': 3144, '1': 30, '2': 0, '3': 0}.

## Durations (Kaplan-Meier with delayed entry, hours from start)

Primary treatment: a row that left the report with no return time is an event at the end of its last listing day. Median with 95% interval; survival at 24 h, 7 d, 30 d, 90 d.

| Group | n | Events | Censored | Median h | S(24 h) | S(7 d) | S(30 d) | S(90 d) |
|---|---|---|---|---|---|---|---|---|
| all events | 7517 | 7366 | 151 | 30.8 (28.9 to 32.8) | 0.53 | 0.12 | 0.04 | 0.00 |
| class: planned | 300 | 283 | 17 | 782.6 (684.1 to 839.2) | 0.98 | 0.86 | 0.55 | 0.01 |
| class: forced | 5498 | 5379 | 119 | 47.7 (46.0 to 49.8) | 0.68 | 0.12 | 0.02 | 0.00 |
| class: other | 1719 | 1704 | 15 | 4.4 (4.2 to 4.6) | 0.01 | 0.00 | 0.00 | 0.00 |
| forced, equipment cause | 3972 | 3927 | 45 | 48.5 (46.8 to 50.8) | 0.72 | 0.10 | 0.02 | 0.00 |
| forced, non_equipment cause | 1429 | 1358 | 71 | 41.7 (34.0 to 50.5) | 0.57 | 0.18 | 0.03 | 0.00 |
| forced, other cause (unknown, planned_work) | 97 | 94 | 3 | 43.1 (33.6 to 61.8) | 0.64 | 0.14 | 0.03 | 0.00 |
| forced equipment: boiler | 2450 | 2435 | 15 | 55.2 (53.5 to 57.1) | 0.83 | 0.08 | 0.01 | 0.00 |
| forced equipment: turbine | 413 | 408 | 5 | 31.0 (23.8 to 42.0) | 0.55 | 0.16 | 0.03 | 0.00 |
| forced equipment: generator_electrical | 569 | 558 | 11 | 14.1 (12.9 to 17.6) | 0.40 | 0.13 | 0.04 | 0.01 |
| forced equipment: auxiliaries | 474 | 462 | 12 | 50.2 (41.8 to 56.9) | 0.71 | 0.17 | 0.04 | 0.01 |
| forced equipment: control_instrumentation | 59 | 58 | 1 | 8.7 (5.2 to 11.8) | 0.32 | 0.06 | 0.02 | n/a |
| forced equipment: nuclear_island | 7 | 6 | 1 | 53.4 (24.0 to 177.0) | 0.83 | 0.17 | 0.00 | 0.00 |

Other treatments of rows without a return time (median h and S(7 d)):

| Treatment | Group | n | Median h | S(7 d) |
|---|---|---|---|---|
| lower | all events | 7517 | 28.6 (26.3 to 30.7) | 0.12 |
| lower | forced, equipment cause | 3972 | 47.2 (45.5 to 48.9) | 0.10 |
| upper | all events | 7517 | 34.1 (32.4 to 36.3) | 0.12 |
| upper | forced, equipment cause | 3972 | 50.9 (49.1 to 52.7) | 0.11 |
| censored | all events | 7517 | 33.7 (31.8 to 36.0) | 0.14 |
| censored | forced, equipment cause | 3972 | 52.1 (50.5 to 54.0) | 0.12 |

Sensitivities for forced events with an equipment cause:

| Variant | n | Events | Median h | S(7 d) |
|---|---|---|---|---|
| as_primary | 3972 | 3927 | 48.5 (46.8 to 50.8) | 0.10 |
| hand_off_pairs_merged | 3675 | 3629 | 53.4 (51.5 to 55.1) | 0.11 |
| events_in_an_overlap_dropped | 3833 | 3789 | 48.1 (46.3 to 50.2) | 0.10 |
| left_truncated_dropped | 3932 | 3890 | 48.5 (46.7 to 50.7) | 0.10 |
| cause_from_latest_printed_reason | 3972 | 3927 | 48.5 (46.8 to 50.8) | 0.10 |
| cause_from_longest_printed_reason | 3994 | 3949 | 48.8 (47.0 to 50.9) | 0.10 |
| post hoc: fragments merged by state, unit and start | 3965 | 3920 | 48.5 (46.9 to 50.8) | 0.10 |

Post hoc (added after the first look at the durations and after one sample event failed, not in the declared settings):

- Class `other` is 1718 events with no class stated (every MW column was 0.00 on the only day they were listed) and 2 with mixed classes. Of the 3176 closed events shorter than 24 h, 51.0% have no class stated and 48.9% are classed forced. An event with no class was only ever listed with zero MW, so whether it was forced or planned is unknown, and the forced curves leave these events out.
- After the repair: 3 station texts are still a leading or trailing part of a longer text in the same state (148 events), and 55 events (0.7%) share state, unit and start with another event under a different station text; 47 of those are different stations listed on the same days, so the remainder is mostly not cuts. Renames and spelling variants are not repaired.


Dropped or floored in the primary run: {'no_usable_end': 1, 'exit_not_after_entry': 0, 'floored_to_minimum': 17}.

## Cause groups

- Forced events: 5498; equipment cause 3972 (72.2%), non-equipment cause 1429, other cause 97.
- Non-equipment split (all classes): {'reserve_or_low_schedule': 1654, 'grid_or_commercial': 142, 'fuel_or_water_supply': 60, 'other_non_equipment': 9}.
- Mapping applied again to the stored texts differs from the register for 0 of 7518 events.
- With a leading word boundary on every pattern, 0 events (0.0%) change group; largest: [].
- Reasons cut at a page break or reworded: 341 events; group changes if the latest printing alone is used: 0, if the longest: 72.

| Cause group | planned | forced | other |
|---|---|---|---|
| auxiliaries | 0 | 474 | 157 |
| boiler | 0 | 2450 | 525 |
| control_instrumentation | 0 | 59 | 50 |
| generator_electrical | 0 | 569 | 344 |
| non_equipment | 3 | 1429 | 433 |
| nuclear_island | 0 | 7 | 0 |
| planned_work | 287 | 22 | 12 |
| turbine | 0 | 413 | 175 |
| unknown | 10 | 75 | 24 |

## Roster test

667 units have an event. No independent unit list was supplied. Units seen in the outage rows are not independent: they are the units that had an event, so they cannot supply units at risk with none.

Concentration: 668 units at 221 stations; the top 3 stations hold 15.4% of events, the top 10 25.5%.

## Limits

- The report lists units that are out; units that never had an event are absent, so no event rate per unit-year exists in these files.
- Time zone is assumed. Durations and survival do not depend on it.
- Events shorter than the report's own cadence may be missed or seen late (see the listing lag above).
- Cause groups come from keyword rules on free text and are a coarse guide, not a diagnosis.
- India only. Nothing here concerns the 600 MW unit.
