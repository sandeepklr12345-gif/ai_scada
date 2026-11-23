# Elexon forced gas outages: the gates re-run with revision histories

Run `20261121T202214Z-87588d9b`. Protocol `elexon_gas_revisions_protocol.json` (SHA-256 `5aad969f1f7a`, declared 2026-11-21T19:53:10Z), written before any in-scope gate number was computed on the combined files. Nothing is committed, so this is a declared protocol, not a registered pre-registration. G2 stays strict ('Yes, strict G2', 2026-11-22 local time). No tolerance, no dropping of messages with gaps, no repair of histories inside the decision.

Held extract https://data.elexon.co.uk/bmrs/api/v1/remit (2025-11-11 to 2026-11-11, retrieved 2026-11-12T06:10:33+00:00) plus the fetched files (status complete); 62,182 records (revisions 31,596, held 16,136, earlier 14,450). Every file checked against its manifest: 514 files, 0 differ. Each message is seen as of 2026-11-12T06:10:33Z: 24 records published later were left out and 0 messages with no earlier record were dropped. 49 messages have two or more records with the same highest revision number.

Amendment 1 (2026-11-21T20:20:53Z; the protocol before it had SHA-256 `580ed0c895f2`): The first run stopped at the declared reproduction check: 38 of the 16,136 held messages had another state record at the cut-off. A message's state at the cut-off is, among its records published at or before the cut-off, the one with the highest revisionNumber. Ties are broken by the record the listing gave (the held file first, then the earlier-window detail file, then the history), then by the later publishTime, then by the higher id.

**Decision: descriptive_only: no gas model is trained.** Failing: G2_point_in_time.

## Gates (G2 strict)

| Gate | Result | Detail |
|---|---|---|
| G1 count | pass | 2620 episodes on 78 units; floor 200 on 15 |
| G2 point in time | FAIL | 6068 of 6389 in-scope messages (95.0%) carry every revision 1 to n; 321 do not |
| G3 span | pass | 23.98 months; needs 15 |

G3's 15-month floor was declared after the 12-month window was known, so that gate is a design choice, not an independent test. G1 was fixed before the first extract was looked at.

## Reproduction of the held extract

The 16,136 held messages, seen as of the cut-off, are the held records themselves (0 differ) and give the same six variants (1351 primary episodes on 75 units for the held window alone).

## G2 anatomy, in-scope messages (Active and Inactive)

- 6389 messages; 4875 have a highest revision above 1; 6068 are complete; 321 have gaps (5.0%).
- Gap patterns (not exclusive): revision 1 missing 142; later revisions missing 138; duplicate revision numbers 43; exactly one revision missing 223.
- By window: earlier window only 188 of 3088; in the held extract 133 of 3301.
- By status: Active 293 of 4323; Inactive 28 of 2066.
- By highest revision: 1 0 of 1514; 2 84 of 2247; 21+ 5 of 45; 3-5 169 of 1758; 6-20 63 of 825.
- In-scope messages of every status: 7944 of 8433 complete (94.2%).

## Descriptive

- Revisions per in-scope message (highest number): median 2, p90 6, max 318.
- Publication delay of revision 1 (in-scope messages whose revision 1 is present; delay is that record's publishTime minus its eventStartTime): n 6280; median 0.0 h relative to the start (negative is before), p10 -14.4 h, p90 0.8 h; 50.9% published after the start; 142 in-scope messages lack revision 1.
- **Information only** (information only; the decision uses the strict G2): with the messages whose histories are not complete dropped, the primary variant has 2605 episodes on 78 units; the G1 floor would still hold.

## Funnel

| Step | Messages |
|---|---|
| all messages | 30,585 |
| eventType = Production unavailability | 27,646 |
| fuelType = Fossil Gas | 14,443 |
| unavailabilityType = Unplanned | 8,433 |

Status of the in-scope messages: Active 4323, Inactive 2066, Dismissed 2044.

## Episodes under each declared setting

| Setting | Messages | Units | Episodes | Open | Median per unit | Max per unit | Units with 3+ |
|---|---|---|---|---|---|---|---|
| primary | 6389 | 78 | 2620 | 2 | 30.0 | 117 | 77 |
| active_only | 4323 | 54 | 1243 | 2 | 19.5 | 96 | 48 |
| unit_key_affectedUnit | 6389 | 78 | 2620 | 2 | 30.0 | 117 | 77 |
| gap_12h | 6389 | 78 | 3021 | 2 | 33.5 | 132 | 77 |
| gap_48h | 6389 | 78 | 2300 | 2 | 27.0 | 98 | 77 |

- Primary: closed episode duration (hours) p10 1.0, median 8.0, p90 75.5; 2 open episodes cut at the cut-off; 5 start before the window; 152 messages overlap an earlier one of the same unit.
- Dropped before counting: status_not_in_list 2044, no_unit_key 0, no_start_or_end_time 0, end_before_start 0, starts_after_retrieval_kept 0.

Episodes by start month: 2024-04 2, 2024-09 1, 2024-11 92, 2024-12 108, 2025-01 112, 2025-02 100, 2025-03 105, 2025-04 82, 2025-05 98, 2025-06 111, 2025-07 105, 2025-08 95, 2025-09 107, 2025-10 126, 2025-11 120, 2025-12 109, 2026-01 115, 2026-02 92, 2026-03 105, 2026-04 82, 2026-05 105, 2026-06 117, 2026-07 130, 2026-08 134, 2026-09 110, 2026-10 120, 2026-11 37.

## Limits

- Seen as of the held retrieval time: later revisions of earlier-window messages are left out, so the two windows are comparable.
- The earlier window was fetched on 2026-11-20 and the held window on 2026-11-12; only the revisions published by the cut-off are used.
- Counts depend on the merge gap and the unit key; every declared sensitivity is shown, none is selected.
- Great Britain gas units only. Nothing here concerns the 600 MW unit.
