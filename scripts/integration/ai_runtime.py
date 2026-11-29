from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(PROJECT_ROOT / "scripts" / "integration"))

from ai_model_integration import AIModelIntegration


class AIRuntime:
    """600 MW forecasting runtime. The HAI anomaly interface was removed on 2026-11-22."""

    def __init__(self):
        self.integration = AIModelIntegration()

    def forecast(self, data):
        """
        Generate 600 MW power-output forecasts.

        Returns a dict with power_2min, power_10min and power_30min.
        """

        result = self.integration.predict_forecast(data)

        return {
            "power_2min": float(result["power_2min"].iloc[0]),
            "power_10min": float(result["power_10min"].iloc[0]),
            "power_30min": float(result["power_30min"].iloc[0]),
        }

    def predict(self, forecast_data):
        return {"forecast": self.forecast(forecast_data)}

    def predict_single(self, forecast_data):
        return self.predict(forecast_data)


if __name__ == "__main__":
    runtime = AIRuntime()
    print("AI runtime loaded successfully.")
    print("Available interfaces: runtime.forecast(), runtime.predict(), runtime.predict_single()")
