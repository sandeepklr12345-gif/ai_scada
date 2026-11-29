# Elexon forced gas outages: audit and gate

Run `20261121T202255Z-87588d9b`. Protocol `elexon_gas_protocol.json` (SHA-256 `1791b27c77e1`, declared 2026-11-19T16:28:20Z), written before any gas episode or unit was counted. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

Source https://data.elexon.co.uk/bmrs/api/v1/remit, window 2025-11-11 to 2026-11-11, retrieved 2026-11-12T06:10:33+00:00. 16,136 messages from 404 message files; 457 files in the manifest (message files and weekly id lists) checked, 0 differ.

**Decision: descriptive_only: no gas model is trained.**

## Gates

| Gate | Result | Detail |
|---|---|---|
| G1 count | pass | 1351 episodes on 75 units; floor 200 on 15 |
| G2 point in time | FAIL | 25.0% of messages carry all their revisions; 2475 have a revision above 1 |
| G3 span | FAIL | 11.99 months; needs 15 |

G3's 15-month floor was declared after the 12-month window was known, so that gate is a design choice, not an independent test. G1 was fixed before the extract was looked at.

## Funnel

| Step | Messages |
|---|---|
| all messages | 16,136 |
| eventType = Production unavailability | 14,369 |
| fuelType = Fossil Gas | 7,344 |
| unavailabilityType = Unplanned | 4,657 |

Status of the in-scope messages: Active 2279, Dismissed 1356, Inactive 1022.

## Episodes under each declared setting

| Setting | Messages | Units | Episodes | Open | Median per unit | Max per unit | Units with 3+ |
|---|---|---|---|---|---|---|---|
| primary | 3301 | 75 | 1351 | 2 | 15.0 | 54 | 67 |
| active_only | 2279 | 48 | 662 | 2 | 11.5 | 51 | 37 |
| unit_key_affectedUnit | 3301 | 75 | 1351 | 2 | 15.0 | 54 | 67 |
| gap_12h | 3301 | 75 | 1570 | 2 | 16.0 | 67 | 68 |
| gap_48h | 3301 | 75 | 1185 | 2 | 15.0 | 44 | 67 |

## Primary setting, descriptive

- Gas units with any production unavailability message: 85; 88.2% of them have a forced episode.
- Closed episode duration (hours): p10 1.0, median 8.8, p90 77.5. 2 open episodes are cut at the retrieval time and left out of this.
- Normal capacity of units with a forced episode (MW): min 17, median 410, max 1230, sum 31216.
- Messages overlapping an earlier message of the same unit before merging: 37.
- Episodes starting before the window opened: 2.
- Reason text (`relatedInformation`): 63.9% empty, 0.0% on the declared uninformative list (total 63.9%); another 18.3% is the system note 'Status changed to ...', which replaces the original reason in the stored latest revision.
- Publication delay (messages whose latest stored revision is revision 1 (never revised); biased towards simple outages): n 826; published -0.3 h relative to the start time at the median (negative is before), p10 -34.1 h, p90 0.3 h; 38.7% published after the start.
- Post hoc (added after the first run): 31.3% of 3301 messages take at least 90% of normal capacity out; the rest are partial.
- Dropped before counting: status_not_in_list 1356, no_unit_key 0, no_start_or_end_time 0, end_before_start 0, starts_after_retrieval_kept 0.

Episodes by start month: 2025-11 95, 2025-12 109, 2026-01 115, 2026-02 92, 2026-03 105, 2026-04 82, 2026-05 105, 2026-06 117, 2026-07 130, 2026-08 134, 2026-09 110, 2026-10 120, 2026-11 37.

## What a fuller fetch would need

- Every revision of each in-scope message with its own publication time. The stored files hold the latest revision only. Whether the Elexon Insights API serves revision histories has not been checked; fetching them is a download and needs the user's yes.
- At least 15 months of event data (the stored window is 11.99 months). An earlier window is a download and needs the user's yes.

## Limits

- The files hold the latest revision of each message, so the state of a message at an earlier time cannot be rebuilt.
- Counts depend on the merge gap and the unit key; every declared sensitivity is shown, none is selected.
- Great Britain gas units only. Nothing here concerns the 600 MW unit.
