"""Winding resistance and meter faults for the live transformer; the cooling study uses its original model."""

from dataclasses import replace
from math import sqrt

from scripts.simulator import transformer as X

# Illustrative fault magnitude, in ohms per phase referred to an equivalent
# star winding on the 21 kV side. Line and equivalent phase currents coincide.
EXTRA_OHMS = 0.006
EXPORT_METER_BIAS_MW = -8.0


class LiveTransformer(X.Transformer):
    resistance_share = 0.0
    meter_bias_share = 0.0

    def _heat(self, dt, live, effects):
        if not live or not self.resistance_share or not self.elec.loading:
            return super()._heat(dt, live, effects)
        cfg, electrical = self.cfg, self.elec
        rated_amp = cfg["rating_mva"] * 1000 / (sqrt(3) * cfg["lv_kv"])
        extra_at_rating_mw = 3 * rated_amp**2 * EXTRA_OHMS * self.resistance_share / 1e6
        extra_mw = extra_at_rating_mw * electrical.loading**2
        # In the thermal equations only, this equivalent load gives the
        # combined normal and incremental I²R heating at the original rating.
        heat_factor = sqrt(1 + extra_at_rating_mw / (cfg["load_loss_kw"] / 1000))
        self.elec = replace(electrical, loading=electrical.loading * heat_factor)
        try:
            super()._heat(dt, live, effects)
        finally:
            self.elec = replace(electrical, loss_mw=electrical.loss_mw + extra_mw,
                                export_mw=electrical.export_mw - extra_mw)

    def instruments(self, effects=X.HEALTHY):
        readings = super().instruments(effects)
        readings["gt_export_mw"] += EXPORT_METER_BIAS_MW * self.meter_bias_share
        return readings
