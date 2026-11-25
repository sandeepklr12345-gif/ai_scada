"""Control loops of the simulated plant: PI with feedforward, limits, rate limits and no jump between modes.

Outputs are valve positions in percent (0 to 100).
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

AUTO, MANUAL = "AUTO", "MANUAL"


class Loop:
    __slots__ = ("id", "cfg", "mode", "setpoint", "output", "follow", "_integral", "_action", "_p")

    def __init__(self, loop_id: str, cfg: Mapping[str, Any], setpoint: float, output: float, follow: bool, action: int) -> None:
        self.id, self.cfg, self.mode = loop_id, cfg, AUTO
        self.setpoint, self.output, self.follow = setpoint, output, follow
        self._integral, self._action, self._p = 0.0, action, 0.0

    def set_mode(self, mode: str, feedforward: float) -> None:
        if mode not in (AUTO, MANUAL):
            raise ValueError(f"mode must be {AUTO} or {MANUAL}")
        if mode == AUTO and self.mode == MANUAL:
            self._integral = self.output - feedforward - self._p  # start from where the valve is
        self.mode = mode

    def rebase(self, feedforward: float, error: float) -> None:
        """Make the next AUTO output equal to the present valve position."""
        self._p = self._action * self.cfg["kp"] * error
        self._integral = self.output - feedforward - self._p

    def step(self, measured: float, feedforward: float, dt: float) -> None:
        error = self.setpoint - measured
        self._p = self._action * self.cfg["kp"] * error
        if self.mode == MANUAL:
            return
        move = self._action * self.cfg["ki"] * error * dt
        wanted = feedforward + self._p + self._integral + move
        if 0.0 <= wanted <= 100.0 or (wanted > 100.0) != (move > 0.0):  # do not wind up against a limit
            self._integral += move
        wanted = min(100.0, max(0.0, feedforward + self._p + self._integral))
        limit = self.cfg["rate"] * dt
        self.output += min(limit, max(-limit, wanted - self.output))

    def move_by_sequence(self, target: float, dt: float) -> None:
        limit = self.cfg["rate"] * dt
        self.output += min(limit, max(-limit, target - self.output))

    def view(self, measured: float) -> Dict[str, Any]:
        return {"id": self.id, "title": self.cfg["title"], "unit": self.cfg["unit"], "mode": self.mode,
                "setpoint": round(self.setpoint, 3), "measured": round(measured, 3), "output": round(self.output, 2),
                "output_name": self.cfg["output"], "setpoint_min": self.cfg["setpoint_min"],
                "setpoint_max": self.cfg["setpoint_max"], "setpoint_source": "CURVE" if self.follow else "OPERATOR"}
