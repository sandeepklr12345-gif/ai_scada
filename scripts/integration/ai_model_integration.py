"""
AI MODEL INTEGRATION LAYER

Wraps the one frozen AI component that remains:

    600 MW power-output forecasting
    - 119 leakage-safe features
    - Linear Regression
    - 2 / 10 / 30 minute horizons

The HAI anomaly component this layer used to combine with it was removed on 2026-11-22.

This layer does NOT:
- connect MQTT
- connect ESP32
- connect PostgreSQL
- expose FastAPI
- control SCADA
- modify datasets
"""

from pathlib import Path
import json
import importlib.util

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]

FORECASTING_ENGINE_PATH = ROOT / "scripts" / "inference" / "forecasting_600mw.py"
FORECASTING_MODEL_DIR = ROOT / "models" / "forecasting" / "600mw"
FORECASTING_SOURCE = ROOT / "data" / "features" / "600mw" / "candidates" / "feature_set_D_full_candidate_pool.csv"


def load_module(module_name, module_path):
    module_path = Path(module_path)

    if not module_path.exists():
        raise FileNotFoundError(f"{module_name} module not found:\n{module_path}")

    spec = importlib.util.spec_from_file_location(module_name, module_path)

    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load module:\n{module_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AIModelIntegration:

    def __init__(self):
        forecasting_module = load_module("forecasting_600mw", FORECASTING_ENGINE_PATH)
        self.forecaster = forecasting_module.Forecasting600MW(FORECASTING_MODEL_DIR)

        print("600 MW forecasting engine : LOADED")
        print(f"600 MW features           : {len(self.forecaster.features)}")
        print(f"600 MW models             : {len(self.forecaster.models)}")

    def predict_forecast(self, data):
        return self.forecaster.predict(data)

    def predict(self, forecasting_data):
        return {"forecast": self.predict_forecast(forecasting_data)}

    def predict_single(self, forecasting_data):
        if len(forecasting_data) != 1:
            raise ValueError("forecasting_data must contain exactly one row.")

        return {"forecast": self.forecaster.predict_dict(forecasting_data)}


def run_self_test():
    system = AIModelIntegration()

    manifest_path = FORECASTING_MODEL_DIR / "600mw_forecasting_feature_manifest.json"

    if not manifest_path.exists():
        raise FileNotFoundError(f"600 MW feature manifest not found:\n{manifest_path}")

    with open(manifest_path, "r", encoding="utf-8") as file:
        forecast_features = json.load(file)["features"]

    if not FORECASTING_SOURCE.exists():
        raise FileNotFoundError(f"600 MW Feature Set D not found:\n{FORECASTING_SOURCE}")

    row = (
        pd.read_csv(FORECASTING_SOURCE, usecols=forecast_features)
        .replace([np.inf, -np.inf], np.nan)
        .dropna()
        .head(1)
    )

    if row.empty:
        raise RuntimeError("Could not obtain a valid 600 MW self-test row.")

    result = system.predict_single(row)

    print("")
    print("FORECAST RESULT")
    for key, value in result["forecast"].items():
        print(f"  {key}: {value}")

    expected = {"power_2min", "power_10min", "power_30min"}
    if not expected.issubset(result["forecast"]):
        raise RuntimeError("The forecast result is missing a horizon.")

    print("")
    print("AI MODEL INTEGRATION SELF-TEST: PASS")


if __name__ == "__main__":
    run_self_test()
