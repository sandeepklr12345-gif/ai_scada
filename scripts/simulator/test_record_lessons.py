"""Check the shipped samples and the claims made by the guided exercises."""

import hashlib
import json

from scripts.simulator.record_lessons import OUTPUT, PLANS, SEED


def test_recording_identity_and_lesson_evidence():
    runs = json.loads(OUTPUT.read_text(encoding="utf-8"))
    assert set(runs) == set(PLANS)
    for name, run in runs.items():
        frames = run["frames"]
        interval, start, restore, _ = PLANS[name]
        digest = hashlib.sha256(json.dumps(frames, sort_keys=True, allow_nan=False).encode()).hexdigest()
        assert run["run"] == f"{name}-{digest[:12]}"
        assert (run["seed"], run["interval"], run["start"], run["restore"]) == (SEED, interval, start, restore)
        assert [row["t"] for row in frames] == [i * interval for i in range(31)]
        assert frames[0]["state"] == "RUNNING" and not frames[0]["alarms"] and not frames[0]["first"]

    demand = runs["demand"]["frames"]
    assert (demand[0]["demand"], demand[-1]["demand"]) == (360, 468)
    assert all(row["target"] == 440 for row in demand)
    assert 79 < demand[-1]["unmet"] < 81
    heat = runs["heat"]["frames"]
    assert heat[-1]["winding"] == 119.6 and heat[-1]["coolers"] == 4
    assert heat[-1]["oil"] > heat[0]["oil"] and "Transformer winding hot" in heat[-1]["alarms"]

    for row in runs["meter"]["frames"]:
        missing = 55 <= row["t"] < 120
        assert row["age"] == (row["t"] - 50 if missing else 0)
        assert (row["exportMW"] is None) == (row["residual"] is None) == missing
        assert row["power"] > 400 and bool(row["alarms"]) == missing
    line = runs["line"]["frames"]
    assert line[6]["circuits"] == [False, True] and line[6]["loading"] == 127.4
    assert line[6]["delivered"] == 360 and line[20]["gridTrip"] and line[20]["delivered"] == 0
    assert not line[-1]["gridTrip"] and line[-1]["delivered"] == 360
    stop = runs["stop"]["frames"][6]
    assert stop["state"] == "TRIPPED" and stop["first"] == "Emergency stop by the operator"
    assert not stop["breaker"] and stop["speed"] > 0 and stop["delivered"] == 0
