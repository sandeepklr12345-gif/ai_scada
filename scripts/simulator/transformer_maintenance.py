"""Short-horizon maintenance advice from simulated access-area oil readings."""

import math
from collections import deque
from typing import Optional


class SpillForecast:
    """Fit a line to one minute of consecutive one-second readings."""

    WINDOW_S = 60

    def __init__(self, limit_kg: float):
        self.limit_kg = limit_kg
        self.samples = deque(maxlen=self.WINDOW_S + 1)
        self.last_s = None

    def update(self, clock_s: float, mass_kg: Optional[float]) -> None:
        if self.last_s is None or clock_s != self.last_s + 1:
            self.samples.clear()
        self.last_s = clock_s
        if mass_kg is None or not math.isfinite(mass_kg) or mass_kg < 0:
            self.samples.clear()
            return
        if self.samples and mass_kg < self.samples[-1]:
            self.samples.clear()
        self.samples.append(mass_kg)

    def view(self) -> dict:
        result = {"status": "collecting", "limit_kg": self.limit_kg,
                  "seconds_to_limit": None, "rate_kg_h": None}
        if not self.samples:
            return {**result, "status": "missing"}
        latest = self.samples[-1]
        if latest >= self.limit_kg:
            return {**result, "status": "reached"}
        if len(self.samples) < self.samples.maxlen:
            return result
        if latest == self.samples[-2]:
            return {**result, "status": "steady", "rate_kg_h": 0.0}

        # Withhold the countdown during onset and rate changes.
        mid = self.WINDOW_S // 2
        # Least-squares slope with time centred at the middle sample.
        numerator = sum((i - mid) * (mass - latest) for i, mass in enumerate(self.samples))
        slope = numerator / sum(i * i for i in range(-mid, mid + 1))
        increments = (b - a for a, b in zip(self.samples, list(self.samples)[1:]))
        if slope <= 0 or any(not math.isclose(delta, slope, rel_tol=0.05) for delta in increments):
            return result
        return {**result, "status": "rising", "rate_kg_h": round(slope * 3600, 4),
                "seconds_to_limit": max(1, round((self.limit_kg - latest) / slope))}
