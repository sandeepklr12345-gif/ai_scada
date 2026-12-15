"""Record deterministic lessons from private in-memory engines. No service, database or network."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from scripts.simulator import grid
from scripts.simulator.engine import Engine

OUTPUT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "learn" / "recordings.json"
SEED = 7
# Seconds of plant time between snapshots, first affected frame, first restored frame, input.
PLANS = {
    "demand": (5, 6, None, "zone_ramp"),
    "heat": (20, 6, None, "gt_winding_resistance"),
    "meter": (5, 11, 24, "gt_export_meter_stale"),
    "line": (2, 6, 26, "grid_line_a"),
    "stop": (5, 6, None, "emergency_stop"),
}


def capture(e, name):
    snap = e.snapshot()
    t, g = snap["tags"], snap["grid"]
    frame = {
        "t": int(e.clock_s), "state": e.state, "power": round(t["power"], 1),
        "first": e.first_out["text"] if e.first_out else None,
        "alarms": [a["text"] for a in snap["alarms"] if a["state"] == "ACTIVE"],
    }
    if name in ("demand", "line", "meter", "stop"):
        frame.update(demand=round(sum(z["demand_mw"] for z in g["zones"]), 1),
                     delivered=round(g["delivered_mw"], 1), unmet=round(g["unserved_mw"], 1))
    if name in ("meter", "demand"):
        age = int(t["gt_export_age_s"])
        frame.update(target=t["load_target"], exportMW=None if age else round(t["gt_export_mw"], 1))
    if name == "meter":
        frame.update(age=age, residual=None if age else t["gt_loss_residual_mw"],
                     gridLoss=round(g["line_loss_mw"] + g["station_loss_mw"] + g["feeder_loss_mw"], 1),
                     tags={key: t[key] for key in ("steam_pressure", "steam_temperature", "steam_flow",
                           "turbine_speed", "feedwater_flow", "coal_flow", "condenser_pressure", "cw_out",
                           "gt_top_oil_c", "gt_oil_level_pct", "gt_winding_c")},
                     cooling=snap["valves"]["cooling"], fans=[c["running"] for c in snap["transformer"]["groups"]])
    if name == "heat":
        frame.update(oil=round(t["gt_top_oil_c"], 1), winding=round(t["gt_winding_c"], 1),
                     coolers=int(t["gt_coolers_running"]))
    if name == "line":
        frame.update(circuits=g["circuits"], loading=round(g["loading_pct"], 1), gridTrip=g["tripped"])
    if name == "stop":
        frame.update(breaker=snap["breaker_closed"], speed=round(t["turbine_speed"]))
    return frame


def record(engine, name):
    interval, start, restore, fault = PLANS[name]
    frames = [capture(engine, name)]
    for index in range(1, 31):
        if fault == "zone_ramp":
            # Override demand only inside this offline exercise. Keep the normal network equations.
            share = 1 + min(10, max(0, index - start + 1)) * 0.03
            zones = tuple(replace(z, demand_mw=z.demand_mw * share) for z in grid.ZONES)
            with patch.object(grid, "ZONES", zones), patch.object(grid, "DEMAND_MW", sum(z.demand_mw for z in zones)):
                engine.step(interval)
        else:
            if fault == "emergency_stop":
                if index == start:
                    engine.command("emergency_stop", {})
            elif index in (start, restore):
                engine.command("fault", {"fault": fault, "on": index == start})
            engine.step(interval)
        frames.append(capture(engine, name))
    digest = sha256(json.dumps(frames, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return dict(run=f"{name}-{digest[:12]}", seed=SEED, interval=interval, start=start, restore=restore, frames=frames)


def build():
    base = Engine(seed=SEED, power=440)
    return {name: record(Engine(seed=SEED, power=580) if name == "heat" else deepcopy(base), name)
            for name in PLANS}


if __name__ == "__main__":
    runs = build()
    for name, run in runs.items():
        frames = run["frames"]
        print(run["run"], frames[0]["state"], frames[-1]["state"], sorted({a for f in frames for a in f["alarms"]}))
    OUTPUT.write_bytes((json.dumps(runs, allow_nan=False, separators=(",", ":")).replace('},{', '},\n{') + "\n").encode())
