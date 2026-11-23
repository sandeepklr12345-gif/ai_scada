# CEA cut rows checked against the PDFs

Run `20261121T202404Z-87588d9b`. Protocol `cea_cut_row_check_protocol.json` (SHA-256 `132c47be786b`, declared 2026-11-19T19:51:22Z), written before any cut row was checked. **Post hoc**, added at the project owner's request after the adoption sample reached only 2 cut rows. Nothing is committed, so this is a declared protocol, not a registered pre-registration.

**433 of 433 pairs pass (100.0%):** both printed halves match their parsed text token for token on their own page, the top half on page p and the bottom half on page p+1. 258 PDFs were read.

- Top half status: {'strict': 433}.
- Bottom half status: {'strict': 433}.
- Bottom half is always on the page after the top half: True.

## By state

| State | Pairs | Passing |
|---|---|---|
| Andhra Pradesh | 18 | 18 |
| Bihar | 2 | 2 |
| Chhatisgarh | 20 | 20 |
| Gujarat | 61 | 61 |
| Jharkhand | 9 | 9 |
| Karnataka | 15 | 15 |
| Madhya Pradesh | 15 | 15 |
| Maharashtra | 44 | 44 |
| Odisha | 11 | 11 |
| Rajasthan | 49 | 49 |
| Tamil Nadu | 75 | 75 |
| Telangana | 13 | 13 |
| Uttar Pradesh | 52 | 52 |
| West Bengal | 49 | 49 |

## What this shows and does not show

- Each printed half is what was parsed, and the halves sit on consecutive pages.
- That a bottom half belongs to the top half rests on the equality of unit, MW columns, start and return, which the pair rule already requires, and on the 400-of-400 agreement of joined names with uncut listings (repair report).
