# CEA daily outage report: repair of station names cut at page breaks

Run `20261121T202319Z-87588d9b`. Protocol `cea_repair_protocol.json` (SHA-256 `f2e9cb309136`, declared 2026-11-19T17:06:13Z), written before the repair was applied to all rows. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

**repair failed: keep the unrepaired results; any change to the rule is post hoc.**

## What was cut

- Candidate pairs: 433; dropped because a row had two partners: 0; pairs merged: 433 (866 of 51952 daily rows, 1.7%).
- Halves with identical station and reason (the same row printed twice): 0; station text differs: 159; reason text differs: 305; both: 31.
- Post hoc, where the halves differ: one half contains the other for 0 station texts and 1 reason texts (joining would repeat words there).

## Validation

- Against listings of the same state, unit and start that were not cut: 400 pairs have one; the joined name equals it for 400 (100.0%); the top half alone would equal it for 266.
- Pairs with no such listing: 33; the joined name is a station text of the same state for 33 (100.0%).
- References that were a tie between texts: 33 (tie-break: longer text, then alphabetical (not in the declaration)).

## Rebuild of the events

The re-implementation of the register builder applied to the unrepaired rows gives 7752 events against 7752 in the register (7752 matched on station, unit and start; only in rebuilt 0, only in register 0). Events where a compared field differs: none. Reproduces the register: **True**.

## Acceptance

| Check | Value | Rule | Passes |
|---|---|---|---|
| ground_truth_agreement | 100.0% | >= 0.98 | True |
| plausibility | 100.0% | >= 0.9 | True |
| rebuild_reproduces_register | True | true | True |
| events_sharing_state_unit_start | 55 | <= 29 | False |

## Post hoc: what still shares a state, unit and start

post hoc: not part of the declared checks. The declared count treats every event that shares state, unit and start with another station text as a leftover cut.

- 49 keys carry several station texts: 55 events in excess; 47 of them are listed on the same day under another name (two rows of the report, not one row cut in two) and 8 are not.

| Kind | Keys | Events in excess | Example |
|---|---|---|---|
| different names never on the same day | 6 | 6 | Andhra Pradesh unit 1: MEENAKSHI ENERGY LTD / THAMMINAPATNAM TPS |
| listed on the same day | 41 | 47 | Andhra Pradesh unit 4: MEENAKSHI ENERGY LTD / RAYALASEEMA TPS |
| part of a longer text | 1 | 1 | Tamil Nadu unit 2: NORTH CHENNAI TPS / NORTH CHENNAI TPS STAGE 1 |
| spelling or punctuation | 1 | 1 | Tamil Nadu unit 1: METTUR TPS - II / METTUR TPS-II |

## Recount (same descriptive study, same declared settings; the PDF sample is not redrawn)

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

## Not repaired

- two spellings of one station (for example different punctuation) that are not a page-break cut
- a station whose name changed over time
- rows that never straddled a page break but still carry a short station text: counted as residual, not changed

The map of joined names (station text only) has 34 rows: `cea_station_repair_map.csv`.
