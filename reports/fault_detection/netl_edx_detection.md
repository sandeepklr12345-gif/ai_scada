# NETL EDX detection study

Run `20261121T220519Z-bd8cf1c5`. Protocol `config/netl_edx_protocol.json` (sha256 `7bf2d6b2973f77e6...`), declared 2026-11-21T21:52:44Z. The inputs matched the protocol's sizes and hashes. The data are normalised and the incidents are four, so every result below is a count out of four, not a rate.

**Decision: detection shown on this data (four incidents).**

- Primary cell (detector A, a = 4.5, lead 72 h): 3 of 4 incidents detected (3 of the 3 with data on their event day); chance probability 0.0217 (needs 0.05 or less and at least 3 hits); 0.2% of scored test minutes flagged (limit 10%).
- That cell raised 19 alarms in the test period (1.4 per 30 days of scored time); 16 are unconfirmed (in no incident window), 0 incident(s) have a late alarm. In training the same rule raised 8 alarms (0.5 per 30 days), in sample.
- Scored minutes: 686,760 training and 601,860 test; blank rows dropped: 11,520 and 12,960.

## Primary cell, by incident

| incident | event time | data that day | detected | alarm starts in the lead window | hours from last alarm start to event | late alarm |
|---|---|---|---|---|---|---|
| 106788464 | 2019-07-10 10:05 | yes | yes | 1 | 57.8 | no |
| 108892970 | 2019-07-29 08:45 | yes | yes | 1 | 0.5 | no |
| 111694403 | 2019-08-27 04:45 | yes | yes | 1 | 2.2 | no |
| 123945955 | 2020-02-01 06:30 | no (blank day) | no | 0 | 2029.0 | no |

## All 18 cells (none selected)

| detector | a | lead (h) | flagged test minutes | alarms | per 30 days | unconfirmed | hits of 4 | hits of those with data | late | chance p | flagged minutes with a quarter of tags flat |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A | 3 | 24 | 0.2% | 31 | 2.2 | 28 | 3 | 2 of 3 | 0 | 0.0020 | 0% |
| A | 3 | 72 | 0.2% | 31 | 2.2 | 27 | 4 | 3 of 3 | 0 | 0.0056 | 0% |
| A | 3 | 168 | 0.2% | 31 | 2.2 | 26 | 4 | 3 of 3 | 0 | 0.0158 | 0% |
| A | 4.5 | 24 | 0.2% | 19 | 1.4 | 17 | 2 | 2 of 3 | 0 | 0.0110 | 0% |
| A | 4.5 | 72 | 0.2% | 19 | 1.4 | 16 | 3 | 3 of 3 | 0 | 0.0217 | 0% |
| A | 4.5 | 168 | 0.2% | 19 | 1.4 | 15 | 3 | 3 of 3 | 0 | 0.0913 | 0% |
| A | 6 | 24 | 0.2% | 15 | 1.1 | 14 | 1 | 1 of 3 | 0 | 0.1311 | 0% |
| A | 6 | 72 | 0.2% | 15 | 1.1 | 13 | 2 | 2 of 3 | 0 | 0.0566 | 0% |
| A | 6 | 168 | 0.2% | 15 | 1.1 | 12 | 2 | 2 of 3 | 0 | 0.2094 | 0% |
| B | 3 | 24 | 0.5% | 14 | 1.0 | 13 | 1 | 1 of 3 | 0 | 0.1214 | 74% |
| B | 3 | 72 | 0.5% | 14 | 1.0 | 13 | 1 | 1 of 3 | 0 | 0.3148 | 74% |
| B | 3 | 168 | 0.5% | 14 | 1.0 | 12 | 1 | 1 of 3 | 0 | 0.5597 | 74% |
| B | 4.5 | 24 | 0.0% | 8 | 0.6 | 7 | 1 | 1 of 3 | 0 | 0.0693 | 0% |
| B | 4.5 | 72 | 0.0% | 8 | 0.6 | 7 | 1 | 1 of 3 | 0 | 0.2052 | 0% |
| B | 4.5 | 168 | 0.0% | 8 | 0.6 | 6 | 1 | 1 of 3 | 0 | 0.4255 | 0% |
| B | 6 | 24 | 0.0% | 4 | 0.3 | 4 | 0 | 0 of 3 | 0 | 1.0000 | 0% |
| B | 6 | 72 | 0.0% | 4 | 0.3 | 4 | 0 | 0 of 3 | 0 | 1.0000 | 0% |
| B | 6 | 168 | 0.0% | 4 | 0.3 | 3 | 1 | 1 of 3 | 0 | 0.2535 | 0% |

## Tags with the largest squared residual at the alarms that fall in the primary lead windows (detector A)

- Incident 106788464: 1 alarm start(s) in the window; the last 1:
    - 2019-07-08 00:18:00: OB-BRG (3611.8), IB-BRG (2141.3), TURB-LP-BRG (568.5)
- Incident 108892970: 1 alarm start(s) in the window; the last 1:
    - 2019-07-29 08:14:00: IB-BRG (651.9), OB-BRG (379.3), TURB-HP-BRG (102.1)
- Incident 111694403: 1 alarm start(s) in the window; the last 1:
    - 2019-08-27 02:31:00: EXH-HOOD-T (242.0), SPD (82.0), DEA-LVL (59.7)
- Incident 123945955: 0 alarm start(s) in the window.

Unconfirmed means in no incident window, not false: the plant documented four incidents only. The provider's own alarms were not read. No claim is made between detectors A and B.
