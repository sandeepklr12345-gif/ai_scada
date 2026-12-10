"""Run paired simulated transformer fault trials. Execute with python -m scripts.simulator.transformer_fault_sweep."""

import copy
import csv
import sys

from scripts.simulator.engine import Engine


ALARMS = {
    "gt_oil_leak": ("gt_oil_in_tray", "gt_access_area_spill"),
    "gt_winding_resistance": ("gt_loss_unexplained",),
    "gt_export_meter_bias": ("gt_loss_unexplained",),
    "gt_export_meter_stale": ("gt_meter_stale",),
}
WATCHED = sorted({alarm for alarms in ALARMS.values() for alarm in alarms})
WINDOW_S = 360


def first_warnings(engine):
    """Return the first active second for each watched alarm within the observation window."""
    first = {}
    for second in range(1, WINDOW_S + 1):
        engine.step()
        for alarm in WATCHED:
            if engine.alarms.get(alarm, {}).get("state") == "ACTIVE":
                first.setdefault(alarm, second)
    return first


def trials():
    for seed in (17, 23, 31):
        for load in (350, 550):
            baseline = Engine(seed=seed, power=load)
            healthy = first_warnings(copy.deepcopy(baseline))
            for fault, expected in ALARMS.items():
                engine = copy.deepcopy(baseline)
                engine.command("fault", {"fault": fault, "on": True})
                detected = first_warnings(engine)
                for alarm in expected:
                    yield (seed, load, fault, alarm, detected.get(alarm), healthy.get(alarm),
                           ",".join(sorted(detected.keys() - set(expected))))


def main():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("seed", "initial_load_mw", "fault", "expected_alarm", "first_active_s",
                     "paired_healthy_first_active_s", "unexpected_alarms"))
    writer.writerows(trials())


if __name__ == "__main__":
    main()
