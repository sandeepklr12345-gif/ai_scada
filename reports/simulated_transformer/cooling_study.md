# Transformer cooling study

> Fitted and tested on the simulator only. It shows how well the monitor reads this simulator, not a real transformer.

**Claim (rules 1 to 3): PASSED.**

Tuned on the tuning runs: D2 threshold 2219, sensor threshold 10, lowered alarm 74 C oil and 94 C winding (both lowered by 16 K).

| Rule | Value | Limit | Result |
|---|---|---|---|
| 1 | 1 per 59 days | at most 1 per 30 days (95 % upper bound) | PASS |
| 2 | 95% | at least 80 % | PASS |
| 3 | 88% | at least 70 % | PASS |
| 4 | 100% | at least 80 % | PASS |

D1 catches every cooler-fails run within a minute: yes.

## False alarms in healthy time

| Detector | Count | Healthy days | 95 % upper bound per day |
|---|---|---|---|
| D0 | 0 | 3847 | 0.0008 |
| D0_lowered | 68 | 3847 | 0.0216 |
| D2 | 52 | 3847 | 0.0170 |
| sensor | 1 | 3847 | 0.0012 |

## Detection

| Fault | D0 | D0 lowered | D1 | D2 | Sensor | D2 median delay | D2 before or without D0 |
|---|---|---|---|---|---|---|---|
| radiator_fouling 0.1 | 0/20 | 11/20 | 0/20 | 20/20 | 0/20 | 92.0 h | 20 only D2, 0 both |
| radiator_fouling 0.2 | 0/20 | 10/20 | 0/20 | 20/20 | 0/20 | 67.2 h | 20 only D2, 0 both |
| radiator_fouling 0.3 | 0/20 | 14/20 | 0/20 | 19/20 | 0/20 | 53.8 h | 19 only D2, 0 both |
| cooler_blocked 0.5 | 0/20 | 8/20 | 0/20 | 20/20 | 0/20 | 11.0 h | 20 only D2, 0 both |
| cooler_blocked 0.7 | 0/20 | 11/20 | 0/20 | 18/20 | 0/20 | 8.7 h | 18 only D2, 0 both |
| cooler_blocked 0.9 | 0/20 | 14/20 | 0/20 | 19/20 | 0/20 | 5.8 h | 19 only D2, 0 both |
| top_oil_sensor_drift 3 | 0/20 | 6/20 | 0/20 | 20/20 | 20/20 | 43.6 h | 20 only D2, 0 both |
| top_oil_sensor_drift 6 | 0/20 | 10/20 | 0/20 | 20/20 | 20/20 | 25.7 h | 20 only D2, 0 both |
| top_oil_sensor_drift 10 | 0/20 | 20/20 | 0/20 | 20/20 | 20/20 | 24.5 h | 20 only D2, 0 both |
| cooler_fails 1 | 0/20 | 5/20 | 20/20 | 5/20 | 0/20 | 356.8 h | 5 only D2, 0 both |
