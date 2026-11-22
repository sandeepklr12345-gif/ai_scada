from pathlib import Path
import sys
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]

SCRIPTS_DIR = PROJECT_ROOT / "scripts"
INTEGRATION_DIR = SCRIPTS_DIR / "integration"

sys.path.insert(0, str(INTEGRATION_DIR))

from ai_runtime import AIRuntime


class SCADAAIService:
    """SCADA-compatible rows in, 600 MW forecasts out."""

    def __init__(self):
        self.runtime = AIRuntime()

    def process_forecast(self, scada_data):
        """Process one SCADA-compatible row for power forecasting."""

        return {"forecast": self.runtime.forecast(scada_data)}

    def process(self, forecast_data):
        return {"forecast": self.runtime.forecast(forecast_data)}


if __name__ == "__main__":
    service = SCADAAIService()
    print("AI runtime loaded successfully.")

    forecast_path = (
        PROJECT_ROOT / "data" / "features" / "600mw" / "candidates" / "feature_set_D_full_candidate_pool.csv"
    )
    forecast_df = pd.read_csv(forecast_path)
    print(f"600 MW rows loaded : {len(forecast_df)}")

    print("FORECAST RESULT")
    print(service.process_forecast(forecast_df.iloc[[100]].copy()))
