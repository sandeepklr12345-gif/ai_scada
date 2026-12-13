"""Balanced, one-way network equivalent downstream of the simulated generator.

Power is in MW and voltages are line-to-line kV. All values are teaching
assumptions. The wider grid takes surplus export at the sending bus.
"""

from dataclasses import dataclass
from math import sqrt

LINE_KV = 400.0
FEEDER_KV = 11.0
POWER_FACTOR = 0.95
LINE_OHM = 3.6  # per phase, per parallel circuit
LINE_AMPS = 450.0
BANK_EFFICIENCY = 0.99  # per stage, 400/33 and 33/11 kV
OVERLOAD_SECONDS = 30
LINE_CAPACITY_MW = sqrt(3) * LINE_KV * LINE_AMPS * POWER_FACTOR / 1000
CIRCUITS = ("grid_line_a", "grid_line_b")


def receiving_kv(kv, amps, resistance, reactance):
    """Balanced series drop at lagging sending-end power factor, without line shunts."""
    if amps == 0:
        return None  # no transfer, no voltage estimate
    scale = sqrt(3) * amps / 1000
    sine = sqrt(1 - POWER_FACTOR ** 2)
    real = kv - scale * (resistance * POWER_FACTOR + reactance * sine)
    imaginary = scale * (reactance * POWER_FACTOR - resistance * sine)
    return sqrt(real ** 2 + imaginary ** 2)


def required_input(delivery_mw: float, coefficient: float) -> float:
    """Small-current solution of delivery = input - coefficient * input²."""
    return 2 * delivery_mw / (1 + sqrt(1 - 4 * coefficient * delivery_mw))


@dataclass(frozen=True)
class Zone:
    name: str
    demand_mw: float
    feeders: int
    resistance_ohm: float

    @property
    def fault(self):
        return "grid_" + self.name.lower()

    @property
    def coefficient(self):
        return self.resistance_ohm / (self.feeders * (FEEDER_KV * POWER_FACTOR) ** 2)

    @property
    def required_mw(self):
        return required_input(self.demand_mw, self.coefficient)


ZONES = (Zone("Industrial", 150, 30, 0.35), Zone("Residential", 120, 30, 0.48),
         Zone("Commercial", 90, 20, 0.40))
DEMAND_MW = sum(zone.demand_mw for zone in ZONES)
FAULTS = {
    "grid_line_a": "400 kV circuit A outage",
    "grid_line_b": "400 kV circuit B outage",
    "grid_station": "Receiving substation outage",
    **{zone.fault: f"{zone.name} feeder group outage" for zone in ZONES},
}


class Grid:
    """The secondary outage is latched until the two-circuit path is restored."""

    def __init__(self):
        self.overload_s = 0
        self.tripped = False
        self.unserved_mwh = 0.0
        self.view = {}

    def update(self, export_mw, faults, elapsed_s=1):
        available = [fault not in faults for fault in CIRCUITS]
        count = sum(available)
        if count == 2:
            self.tripped = False
        station = "grid_station" not in faults
        requests = [zone.required_mw if zone.fault not in faults else 0.0 for zone in ZONES]
        requested = sum(requests)
        coefficient = LINE_OHM / (max(1, count) * (LINE_KV * POWER_FACTOR) ** 2)
        supply = max(0.0, export_mw)
        target = required_input(requested / BANK_EFFICIENCY ** 2, coefficient)
        sent = min(target, supply) if count and station and not self.tripped else 0.0
        overloaded = sent > count * LINE_CAPACITY_MW
        before_trip = OVERLOAD_SECONDS - self.overload_s
        self.overload_s = self.overload_s + elapsed_s if overloaded else 0
        if self.overload_s >= OVERLOAD_SECONDS:
            # Integrate the loaded interval before applying the outage at its end.
            self._balance(supply, sent, count, available, station, requests, coefficient, before_trip)
            self.tripped = True
            self.overload_s = 0
            sent = 0.0
            elapsed_s -= before_trip
        self._balance(supply, sent, count, available, station, requests, coefficient, elapsed_s)

    def _balance(self, supply, sent, count, available, station, requests, coefficient, elapsed_s):
        requested = sum(requests)

        line_loss = coefficient * sent ** 2
        received = sent - line_loss
        distributed = received * BANK_EFFICIENCY ** 2
        ratio = min(1.0, distributed / requested) if requested else 0.0
        zones = []
        for zone, request in zip(ZONES, requests):
            power = request * ratio
            loss = zone.coefficient * power ** 2
            current = 1000 * power / (sqrt(3) * zone.feeders * FEEDER_KV * POWER_FACTOR)
            zones.append({"name": zone.name, "connected": request > 0,
                          "feeders": zone.feeders, "demand_mw": zone.demand_mw,
                          "delivered_mw": power - loss, "loss_mw": loss,
                          "amps": current, "end_kv": receiving_kv(FEEDER_KV, current, zone.resistance_ohm, 0.3)})
        delivered = sum(zone["delivered_mw"] for zone in zones)
        deficit = max(0.0, DEMAND_MW - delivered)
        self.unserved_mwh += deficit * elapsed_s / 3600
        amps = 1000 * sent / (sqrt(3) * LINE_KV * POWER_FACTOR * max(1, count))
        self.view = {
            "export_mw": supply, "other_grid_mw": supply - sent, "sent_mw": sent,
            "receiving_kv": receiving_kv(LINE_KV, amps, LINE_OHM, 30.0),
            "circuits": available, "amps": amps, "loading_pct": amps / LINE_AMPS * 100,
            "trip_in_s": OVERLOAD_SECONDS - self.overload_s if self.overload_s else None,
            "tripped": self.tripped, "station_available": station, "zones": zones,
            "line_loss_mw": line_loss, "station_loss_mw": received - distributed,
            "feeder_loss_mw": sum(zone["loss_mw"] for zone in zones),
            "delivered_mw": delivered, "unserved_mw": deficit, "unserved_mwh": self.unserved_mwh,
        }
