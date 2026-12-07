"""Oil inventory for the live simulator. Parameters are independent of the frozen cooling study."""

import json
import math
from pathlib import Path


class OilInventory:
    def __init__(self):
        path = Path(__file__).resolve().parents[2] / "config" / "transformer_oil.json"
        self.cfg = json.loads(path.read_text(encoding="utf-8"))
        self.mass_kg = self.cfg["initial_mass_kg"]
        self.contained_kg = 0.0
        self.uncaptured_kg = 0.0

    def advance(self, dt: float, leak_share: float) -> None:
        if not math.isfinite(dt) or dt < 0 or not 0 <= leak_share <= 1:
            raise ValueError("Expected positive or zero elapsed time and a leak share between zero and one")
        lost = min(self.mass_kg, self.cfg["leak_kg_s"] * leak_share * dt)
        captured = lost * self.cfg["capture_fraction"]
        self.mass_kg -= lost
        self.contained_kg += captured
        self.uncaptured_kg += lost - captured

    @property
    def fill_fraction(self) -> float:
        return self.mass_kg / self.cfg["initial_mass_kg"]

    @property
    def thermal_model_extrapolated(self) -> bool:
        return self.fill_fraction < self.cfg["minimum_modelled_fill_fraction"]

    @property
    def thermal_capacity_ratio(self) -> float:
        fill = max(self.fill_fraction, self.cfg["minimum_modelled_fill_fraction"])
        return 1 - self.cfg["oil_share_of_thermal_capacity"] * (1 - fill)

    def level_pct(self, top_oil_c: float) -> float:
        return self._gauge(self.mass_kg, top_oil_c)

    def healthy_level_pct(self, measured_top_oil_c: float) -> float:
        return self._gauge(self.cfg["initial_mass_kg"], measured_top_oil_c)

    def _gauge(self, mass_kg: float, top_oil_c: float) -> float:
        c = self.cfg
        expansion = 1 + c["volumetric_expansion_per_k"] * (top_oil_c - c["reference_c"])
        change_m3 = (mass_kg * expansion - c["initial_mass_kg"]) / c["density_at_reference_kg_m3"]
        fill = c["reference_fill_fraction"] + change_m3 / c["gauge_span_m3"]
        return 100 * min(1.0, max(0.0, fill))

    @property
    def tray_wet(self) -> bool:
        return self.contained_kg >= self.cfg["tray_wet_kg"]
