"""The cooling monitor in the simulator service (plan step 5): its model learned from the engine's own transformer, the
study's frozen thresholds, the routes, the advisory and its answer, and the live scoring of an instructor fault.

The service runs in-process with an in-memory store; no port is opened."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from scripts.simulator import service as S
from scripts.simulator import transformer_live as L
from scripts.simulator import transformer_monitor as M
from scripts.simulator.engine import GT_TAGS, Engine
from scripts.simulator.store import Store
from scripts.simulator.test_simulator import roster, signed


@pytest.fixture
def cooled():
    runner = S.Runner(Store(":memory:"), roster=roster(), cooling=True)
    assert runner.read_cooling() and not runner.read_cooling()  # fitted once
    with TestClient(S.create_app(lambda: runner, run=False), base_url="http://127.0.0.1") as client:
        yield runner, client


def run(runner, seconds):
    with runner.lock:
        runner.store.add_samples(runner.advance(seconds))
    runner.flush()


def send(client, action, operator="IN-TEST", **args):
    return client.post("/sim/commands", json={"action": action, "args": args}, headers=signed(client, operator))


def test_the_model_learns_from_the_engines_own_transformer():
    """The same seed gives the history the engine's hidden offsets; the monitor is never told them."""
    for seed in (1, 7):
        e = Engine(seed=seed)
        assert L.own_transformer(e.gt_cfg, seed).offsets == e.gt.offsets
    assert L.own_transformer(Engine().gt_cfg, 2).offsets != Engine(seed=1).gt.offsets
    records = L.history(Engine().gt_cfg, 1, days=1)
    assert len(records) == 1440 and records[-1]["t"] == 0.0 and all(set(r) <= M.INPUT_KEYS for r in records)


def test_the_thresholds_are_the_studys_frozen_ones(tmp_path):
    chosen = json.loads(L.FROZEN.read_text(encoding="utf-8"))["chosen"]
    c = L.Cooling(Engine(), 1)
    assert all(c.cfg["monitor"][k] == chosen[k] for k in L.TUNED) and c.provisional is None
    assert c.study["claim"] == "PASSED" and [r["id"] for r in c.study["pass_rules"]] == [1, 2, 3, 4]
    missing = L.Cooling(Engine(), 1, frozen=tmp_path / "none.json", report=tmp_path / "none.json")
    assert "missing" in missing.provisional and missing.study is None
    assert missing.cfg["monitor"]["cusum_h"] == Engine().gt_cfg["monitor"]["cusum_h"]


def test_without_the_monitor_the_service_says_so():
    runner = S.Runner(Store(":memory:"), roster=roster())
    assert runner.read_cooling() is False
    with TestClient(S.create_app(lambda: runner, run=False), base_url="http://127.0.0.1") as client:
        run(runner, 120)
        body = client.get("/sim/transformer").json()
        assert body["monitor"] == "no cooling monitor is connected" and body["view"] is None and body["advice"] == []
        assert body["data_mode"] == "SIMULATED_PLANT" and set(body["readings"]) == set(GT_TAGS)


def test_the_routes_list_the_transformer(cooled):
    runner, client = cooled
    tags = {t["id"]: t for t in client.get("/sim/tags").json()["tags"]}
    assert all(tags[k]["group"] == "transformer" for k in GT_TAGS) and tags["power"]["group"] == "plant"
    limits = client.get("/sim/limits").json()
    assert "cooler_blocked" in limits["faults"] and "gt_top_oil_high" in {a["id"] for a in limits["alarms"]}
    assert "gt_top_oil" in {t["id"] for t in limits["trips"]} and limits["actions"]["cooling_advice"] == ["advice", "decision"]
    run(runner, 600)
    rows = client.get("/sim/series?tags=gt_top_oil_c,gt_coolers_running&minutes=10").json()["rows"]
    assert rows and all(r["gt_top_oil_c"] > 20 for r in rows)


def test_a_cooler_that_fails_to_run_gives_the_advisory_and_a_scored_episode(cooled):
    """Plan step 5, done when: an instructor fault in a running service gives the advisory and a scored episode."""
    runner, client = cooled
    run(runner, 1800)
    body = client.get("/sim/transformer").json()
    assert body["monitor"] == "ready" and body["view"]["status"] == "NORMAL" and body["advice"] == []
    assert body["thresholds"]["source"] == "frozen by the study" and "own healthy history" in body["model"]["basis"]
    assert send(client, "fault", fault="cooler_fails", on=True).status_code == 200
    run(runner, 180)
    body = client.get("/sim/transformer").json()
    a = body["advice"][0]
    assert body["view"]["status"] == "COOLING_WARNING" and (a["kind"], a["status"]) == ("signal", "OPEN")
    assert "D1" in a["evidence"]["detectors"] and a["evidence"]["commanded"] >= 1
    before = runner.engine.snapshot()
    assert send(client, "cooling_advice", "OP-TEST", advice=a["id"], decision="accept").status_code == 200
    assert runner.engine.snapshot() == before  # the answer moves nothing
    assert send(client, "cooling_advice", "OP-TEST", advice=a["id"], decision="accept").status_code == 409
    assert send(client, "cooling_advice", "OP-TEST", advice=99, decision="accept").status_code == 409
    log = client.get("/sim/commands").json()["commands"]  # newest first: two refusals, then the answer
    assert [(c["action"], c["result"]) for c in log[:3]] == [("cooling_advice", "REFUSED")] * 2 + [("cooling_advice", "ACCEPTED")]
    assert log[2]["operator"] == "Tester (OP-TEST)"
    assert any("Cooling advisory 1 accepted by Tester" in x["text"] for x in client.get("/sim/events?kind=ADVICE").json()["events"])
    assert send(client, "fault", fault="cooler_fails", on=False).status_code == 200
    run(runner, 600)
    assert client.get("/sim/transformer").json()["advice"][0]["status"] == "CLOSED"
    cooling = client.get("/sim/validation").json()["cooling"]
    (fault,) = cooling["faults"]
    assert fault["fault"] == "cooler_fails" and fault["off_s"] is not None and 0 < fault["delay_s"]["D1"] <= 120
    assert fault["delay_s"]["D2"] is None and fault["delay_s"]["sensor"] is None
    assert {"detector": "D1", "kind": "DETECTION", "fault": "cooler_fails"}.items() <= cooling["episodes"][0].items()
    assert cooling["healthy_days"] > 0 and cooling["false_alarms"]["D2"]["count"] == 0
    # The same fault again within the hour: D1's alarm continues its episode, but the fault still gets its delay.
    assert send(client, "fault", fault="cooler_fails", on=True).status_code == 200
    run(runner, 180)
    assert send(client, "fault", fault="cooler_fails", on=False).status_code == 200
    run(runner, 60)
    cooling = client.get("/sim/validation").json()["cooling"]
    first, again = cooling["faults"]
    assert first == fault and 0 < again["delay_s"]["D1"] <= 120
    assert [e["kind"] for e in cooling["episodes"] if e["detector"] == "D1"] == ["DETECTION"]


def test_the_answer_is_checked(cooled):
    runner, client = cooled
    for args in ({"advice": 1}, {"advice": 1, "decision": "maybe"}, {"advice": True, "decision": "accept"}):
        r = client.post("/sim/commands", json={"action": "cooling_advice", "args": args}, headers=signed(client, "OP-TEST"))
        assert r.status_code == 409, args


def test_a_partly_blocked_cooler_is_found_by_the_thermal_model_and_not_on_a_healthy_unit(cooled):
    """The model fitted on the engine's own transformer stays quiet at full load, then D2 finds the blocked group,
    which gives no running-signal evidence. About 13 simulated hours."""
    runner, client = cooled
    runner.engine.command("setpoint", {"loop": "load", "value": 600})
    run(runner, 4 * 3600)
    view = client.get("/sim/transformer").json()["view"]
    assert view["status"] == "NORMAL" and abs(view["residual_z"]) < 2.0 and runner.cooling.monitor.d2.s < 100
    assert send(client, "fault", fault="cooler_blocked", on=True).status_code == 200
    for _ in range(14):
        run(runner, 3600)
        if runner.cooling.advice:
            break
    body = client.get("/sim/transformer").json()
    a = body["advice"][0]
    assert (a["kind"], a["status_shown"]) == ("cooling", "COOLING_WARNING") and "D1" not in a["evidence"]["detectors"]
    assert a["evidence"]["measured_top_oil_c"] > a["evidence"]["band_c"][1]
    episodes = client.get("/sim/validation").json()["cooling"]["episodes"]
    d2 = [x for x in episodes if x["detector"] == "D2"]
    assert d2 and d2[0]["kind"] == "DETECTION" and d2[0]["fault"] == "cooler_blocked" and 3600 < d2[0]["delay_s"] < 14 * 3600
    assert not [x for x in episodes if x["kind"] == "FALSE"]

@pytest.mark.parametrize("fault", ["gt_oil_leak", "gt_winding_resistance", "gt_export_meter_bias", "gt_export_meter_stale"])
def test_cooling_scores_exclude_other_transformer_faults(fault):
    e = Engine()
    cooling = L.Cooling(e, 1)
    view = {"t": 60, "model": {}, "status": "NORMAL", "detectors": {d: None for d in M.DETECTORS}}
    view["detectors"]["D1"] = True

    def score():
        cooling._faults(e)
        view["t"] = e.clock_s
        cooling._score(e, view)

    e.command("fault", {"fault": fault, "on": True})
    score()
    assert not cooling.open_faults and cooling.healthy_minutes == 0 and not cooling.outbox
    e.command("fault", {"fault": "cooler_fails", "on": True})
    score()
    assert set(cooling.open_faults) == {"cooler_fails"}
    assert cooling.open_faults["cooler_fails"]["d1_s"] is None
    e.command("fault", {"fault": "cooler_fails", "on": False})
    e.command("fault", {"fault": fault, "on": False})
    score()
    assert cooling.healthy_minutes == 0
    assert cooling.outbox[-1][1]["kind"] == "AFTER_FAULT"
    e.clock_s += L.SETTLE_AFTER_S + L.EPISODE_GAP_S + 60
    score()
    assert cooling.healthy_minutes == 1 and cooling.false_alarms["D1"] == 1


def test_cooling_scores_the_faults_in_the_completed_minute():
    e = Engine()
    cooling = L.Cooling(e, 1)

    class Detector:
        def update(self, record):
            return {"t": record["t"], "model": {}, "status": "NORMAL", "check": None,
                    "detectors": {d: True if d == "D1" else None for d in M.DETECTORS}}

    cooling.monitor = Detector()
    for second in range(1, 182):
        if second in (61, 70):
            e.command("fault", {"fault": "gt_export_meter_bias", "on": second == 61})
        if second == 121:
            e.command("fault", {"fault": "cooler_fails", "on": True})
        e.step()
        cooling.watch(e)
        if second == 61:
            assert cooling.healthy_minutes == 1 and cooling.false_alarms["D1"] == 1
        elif second == 121:
            # The mixed minute is excluded even though the meter recovered at second 70.
            assert cooling.last_on["D1"] == 60
            assert cooling.open_faults["cooler_fails"]["d1_s"] is None
    assert cooling.open_faults["cooler_fails"]["d1_s"] == 180
    # This detector omits the thermal baseline. Cooling scoring must still work.
    assert cooling.thermal_outlook.view(e.clock_s)["status"] == "unavailable"


def test_low_inventory_blocks_thermal_scoring_but_keeps_cooler_feedback():
    e = Engine(seed=4)
    cooling = L.Cooling(e, 4)
    cooling.ready(cooling.prepare())
    boundary_kg = e.gt_oil.mass_kg * e.gt_oil.cfg["minimum_modelled_fill_fraction"]
    e.gt_oil.mass_kg = boundary_kg + e.gt_oil.cfg["leak_kg_s"] / 2
    for second in range(1, 302):
        if second in (60, 61):
            # Cross on the last sample, then stop the leak without replenishing the oil.
            e.command("fault", {"fault": "gt_oil_leak", "on": second == 60})
        if second in (121, 181):
            e.command("fault", {"fault": "cooler_fails", "on": second == 121})
        if second == 241:
            # Restore the fixture to exercise restart at the inclusive boundary.
            e.gt_oil.mass_kg = boundary_kg
        e.step()
        cooling.watch(e)
        if second in (61, 121, 181, 241):
            v = cooling.show(e)["view"]
            assert v["expected_top_oil_c"] is None and v["band_c"] is None
            assert v["residual_z"] is None and "Oil inventory" in v["reason"]
            assert cooling.healthy_minutes == 0
            if second == 181:
                assert v["status"] == "COOLING_WARNING" and v["detectors"]["D1"] == 180
                assert any(a["kind"] == "signal" and a["status"] == "OPEN" for a in cooling.advice)
            else:
                assert v["status"] == "INSUFFICIENT_EVIDENCE"
    v = cooling.show(e)["view"]
    assert v["reason"] is None and v["expected_top_oil_c"] == v["measured_top_oil_c"]
    assert v["residual_z"] is None
