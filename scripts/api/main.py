# ============================================================

# AI_SCADA FASTAPI APPLICATION

# ============================================================



# ============================================================

# 1. IMPORTS

# ============================================================



from typing import Dict, Optional



import json
import math
from pathlib import Path

import pandas as pd

from fastapi import FastAPI, HTTPException

from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel






from scripts.database.postgres_storage import PostgreSQLStorage
from scripts.api.decision_events import decision_event_flags, recent_decision_events

from scripts.api.lane_keys import write_key
from scripts.api import forecast_scores as forecast_scores_view
from scripts.api import plant_contract, series as series_view, system_status as system_status_view




from scripts.decision_support.decision_engine import (

    DecisionInput,

    DecisionSupportEngine,

)



from scripts.inference.forecasting_600mw import (

    Forecasting600MW,

)








# ============================================================

# 2. FASTAPI APPLICATION

# ============================================================



app = FastAPI(

    title="AI_SCADA API",

    description="AI service layer for the AI_SCADA smart power system",

    version="1.0.0",

)

# The Research passcode: every data route answers only after it is given (scripts/api/research_lock.py).
# Added before CORS, so CORS wraps it and a refusal still reaches the page as a readable 401.
from scripts.api import research_lock
research_lock.install(app)





# ============================================================

# 3. CORS CONFIGURATION

# ============================================================



app.add_middleware(

    CORSMiddleware,

    allow_origins=[

        "http://localhost:5173",

        "http://localhost:5174",

        "http://127.0.0.1:5173",

        "http://127.0.0.1:5174",

    ],

    allow_credentials=True,

    allow_methods=["*"],

    allow_headers=["*"],

)





# ============================================================

# 4. MODEL / ENGINE INITIALIZATION

# ============================================================





# ------------------------------------------------------------

# 4.1 600 MW FORECASTING MODEL

# ------------------------------------------------------------



forecasting_engine = Forecasting600MW()






# ------------------------------------------------------------

# 4.2 DECISION SUPPORT ENGINE

# ------------------------------------------------------------



decision_engine = DecisionSupportEngine()





# ------------------------------------------------------------

# 4.3 POSTGRESQL STORAGE

# ------------------------------------------------------------



postgres_storage = PostgreSQLStorage()

# Latest exact 71-field 600 MW historical replay snapshot.
# This is a dashboard bridge only; it does not participate in forecasting.
RAW_SNAPSHOT_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "integration"
    / "runtime_simulation"
    / "600mw_latest_raw_features.json"
)


def read_latest_600mw_raw_snapshot():
    """Return the latest validated 71-field replay snapshot."""
    empty = {
        "available": False,
        "source": None,
        "timestamp": None,
        "step": None,
        "feature_count": 0,
        "features": {},
    }

    if not RAW_SNAPSHOT_PATH.exists():
        return empty

    try:
        with RAW_SNAPSHOT_PATH.open("r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return empty

    features = snapshot.get("features")
    if not isinstance(features, dict) or len(features) != 71:
        return empty

    validated = {}
    for name, value in features.items():
        if isinstance(value, bool):
            return empty
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            return empty
        if not math.isfinite(numeric_value):
            return empty
        validated[name] = numeric_value

    return {
        "available": True,
        "source": snapshot.get("source"),
        "timestamp": snapshot.get("timestamp"),
        "step": snapshot.get("step"),
        "feature_count": len(validated),
        "features": validated,
    }

# ------------------------------------------------------------

# 4.4 DSS DECISION EVENT PERSISTENCE

# ------------------------------------------------------------



def persist_dss_decision_event(

    timestamp,

    decision,

    model_domain,

):

    """

    Persist non-normal DSS decisions into alarms_events.



    LEVEL_1 / AUTOMATIC:

        No event is persisted.



    LEVEL_2 / APPROVAL_REQUIRED:

        Persist as WARNING / PENDING_REVIEW.



    LEVEL_3 / HUMAN_ONLY:

        Persist as CRITICAL / PENDING_REVIEW.

    """



    if decision.decision_level == "LEVEL_1":

        return None



    if decision.decision_level == "LEVEL_2":

        alarm_code = "DSS_LEVEL_2"

        severity = "WARNING"



    elif decision.decision_level == "LEVEL_3":

        alarm_code = "DSS_LEVEL_3"

        severity = "CRITICAL"



    else:

        raise ValueError(

            f"Unsupported DSS decision level: "

            f"{decision.decision_level}"

        )



    description = (

        f"DSS decision: {decision.decision_level}; "

        f"action={decision.action}; "

        f"reason={decision.reason}; "

        f"anomaly_score={decision.anomaly_score}"

    )



    key = write_key(model_domain)

    if key is None:

        # this model domain has no equipment id yet (config/lane_keys.json): store nothing

        # rather than store it under another lane's key

        return None


    return postgres_storage.save_alarm(

        timestamp=timestamp,

        source_id=key.source_id,

        equipment_id=key.equipment_id,

        event_type="DSS_DECISION",

        alarm_code=alarm_code,

        severity=severity,

        status="PENDING_REVIEW",

        description=description,

    )



# ============================================================

# 5. REQUEST MODELS

# ============================================================





class ForecastRequest(BaseModel):

    features: Dict[str, float]





class DecisionRequest(BaseModel):

    features: Dict[str, float]

    persistent_anomaly_count: int = 0





# ============================================================

# 6. HEALTH & SYSTEM INFORMATION

# ============================================================





# ------------------------------------------------------------

# 6.1 HEALTH CHECK

# ------------------------------------------------------------



@app.get("/health")

def health():



    return {

        "status": "ok",

        "service": "AI_SCADA",

    }


feed_watch = system_status_view.FeedWatch()


@app.get("/system/status")
def system_status():
    """Whether the database answers and whether new rows are being stored (``scripts/api/system_status.py``). Read only."""
    result = system_status_view.read(postgres_storage, feed_watch)
    return {
        "status": "success",
        "checked_utc": result.checked_utc,
        "database": result.database,
        "feed": result.feed,
        "contract": system_status_view.status_stamp(result.database["state"]),
    }





# ------------------------------------------------------------

# 6.2 MODEL INFORMATION

# ------------------------------------------------------------



@app.get("/models")

def models():



    return {

        "forecasting": {

            "model_family": "600 MW Power Output Forecasting",

            "horizons": [

                "2 minutes",

                "10 minutes",

                "30 minutes",

            ],

        },



        "anomaly_detection": {

            "available": False,

            "model": None,

            "supports_600mw": False,

        },



        "decision_support": {

            "supported_domains": [

                "600 MW",

            ],

            "600mw_anomaly_state": "UNAVAILABLE",

            "levels": [

                "LEVEL_1",

                "LEVEL_2",

                "LEVEL_3",

            ],

        },

    }





# ============================================================

# 7. AI INFERENCE ENDPOINTS

# ============================================================





# ------------------------------------------------------------

# 7.1 600 MW FORECAST

# ------------------------------------------------------------



@app.post("/forecast")

def forecast(request: ForecastRequest):



    data = pd.DataFrame(

        [request.features]

    )



    predictions = forecasting_engine.predict_dict(

        data

    )



    return {

        "status": "success",

        "forecast": predictions,
        "contract": plant_contract.forecast_stamp(),
    }





# ------------------------------------------------------------

# 7.2 DECISION SUPPORT

# ------------------------------------------------------------



@app.post("/decision")

def decision(request: DecisionRequest):



    data = pd.DataFrame(

        [request.features]

    )



    feature_names = set(

        request.features

    )



    # --------------------------------------------------------

    # DETERMINE MODEL DOMAIN

    # --------------------------------------------------------



    missing_600mw_features = [

        feature

        for feature in forecasting_engine.features

        if feature not in feature_names

    ]



    if not missing_600mw_features:

        model_domain = "600MW"

    else:

        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "The feature schema is not supported by the "
                    "600 MW forecasting component. Supply the required "
                    "feature set."
                ),
                "received_feature_count": len(feature_names),
                "supported_schemas": {
                    "600MW": {
                        "required_feature_count": len(
                            forecasting_engine.features
                        ),
                    },
                },
            },
        )



    # --------------------------------------------------------

    # INITIALIZE RESULTS

    # --------------------------------------------------------



    forecast_result = None

    anomaly_score = None

    classifier_result = None

    anomaly_unavailable_reason = None





    # --------------------------------------------------------

    # RUN DOMAIN-SPECIFIC MODELS

    # --------------------------------------------------------



    if model_domain == "600MW":



        forecast_result = (

            forecasting_engine.predict_dict(

                data

            )

        )



        anomaly_state = "UNAVAILABLE"



        anomaly_unavailable_reason = (

            "The 600 MW stream has forecasting support, "

            "but no compatible anomaly detector is available."

        )

    # Built before anything is stored: with no recorded run behind the forecasts the reply is refused (500) and no
    # decision record is written.
    contract_block = plant_contract.decision_stamp(anomaly_state=anomaly_state)




    # --------------------------------------------------------

    # BUILD DECISION INPUT

    # --------------------------------------------------------



    decision_input = DecisionInput(



        forecast_2min=(

            None

            if forecast_result is None

            else forecast_result[

                "power_2min"

            ]

        ),



        forecast_10min=(

            None

            if forecast_result is None

            else forecast_result[

                "power_10min"

            ]

        ),



        forecast_30min=(

            None

            if forecast_result is None

            else forecast_result[

                "power_30min"

            ]

        ),



        anomaly_score=anomaly_score,



        anomaly_state=anomaly_state,



        anomaly_unavailable_reason=(

            anomaly_unavailable_reason

        ),



        persistent_anomaly_count=(

            request.persistent_anomaly_count

        ),



        predicted_attack_mechanism=(

            None

            if classifier_result is None

            else classifier_result[

                "predicted_attack_mechanism"

            ]

        ),



        classifier_score=(

            None

            if classifier_result is None

            else classifier_result[

                "classifier_score"

            ]

        ),

    )





    # --------------------------------------------------------

    # EVALUATE DECISION

    # --------------------------------------------------------



    decision_result = (

        decision_engine.evaluate(

            decision_input

        )

    )

    # --------------------------------------------------------

    # PERSIST DSS DECISION EVENT

    # --------------------------------------------------------



    decision_event_id = persist_dss_decision_event(

        timestamp=pd.Timestamp.now().to_pydatetime(),

        decision=decision_result,

        model_domain=model_domain,

    )



    # --------------------------------------------------------

    # RESPONSE

    # --------------------------------------------------------



    return {

        "status": "success",



        "model_domain": model_domain,



        "forecast": forecast_result,



        "decision": {

            "decision_level": (

                decision_result.decision_level

            ),



            "action": (

                decision_result.action

            ),



            "reason": (

                decision_result.reason

            ),



            "predicted_attack_mechanism": (

                decision_result.predicted_attack_mechanism

            ),



            "classifier_score": (

                decision_result.classifier_score

            ),



            "anomaly_score": (

                decision_result.anomaly_score

            ),



            "anomaly_state": anomaly_state,

            "decision_event_id": decision_event_id,

        },

        "contract": contract_block,

    }





# ============================================================

# 8. RUNTIME / DATABASE ENDPOINTS

# ============================================================





# ------------------------------------------------------------

# 8.1 LATEST RUNTIME MEASUREMENT

# ------------------------------------------------------------



@app.get("/runtime/latest")

def runtime_latest():



    measurement = (

        postgres_storage.get_latest_measurement(

            source_id=1,

            equipment_id=3,

            parameter_id=1,

        )

    )



    return {

        "status": "success",

        "measurement": measurement,

        "contract": plant_contract.measured_stamp(
            available=measurement is not None,
            quality_status=(measurement or {}).get("quality_status"),
        ),

    }





# ------------------------------------------------------------

# 8.2 LATEST 600 MW RAW REPLAY FEATURES

# ------------------------------------------------------------


@app.get("/runtime/raw")

def runtime_raw():
    """Expose the latest exact 71-field replay row to React."""
    snapshot = read_latest_600mw_raw_snapshot()
    return {
        "status": "success",
        **snapshot,
        "contract": plant_contract.measured_stamp(available=snapshot["available"]),
    }


# ------------------------------------------------------------

# 8.2b MEASURED POWER WITH THE FORECASTS MADE FOR THE SAME MOMENTS

# ------------------------------------------------------------


@app.get("/runtime/series")
def runtime_series(tag: str = "power", last: int = series_view.DEFAULT_LAST):
    """Newest replay only: measured value, the forecast issued one horizon earlier, and measured minus forecast."""
    try:
        result = series_view.read(postgres_storage, tag, last)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return {
        "status": "success",
        "tag": result.tag,
        "unit": result.unit,
        "horizons_minutes": list(series_view.HORIZONS_MINUTES),
        "points": result.points,
        "window": result.window,
        "contract": plant_contract.series_stamp(
            has_measurements=bool(result.points),
            has_forecasts=result.has_forecasts,
            source_quality=result.source_quality,
            flags=result.flags,
        ),
    }


# ------------------------------------------------------------

# 8.2c STORED FORECASTS SCORED AGAINST THE POWER MEASURED LATER

# ------------------------------------------------------------


@app.get("/runtime/forecast-scores")
def runtime_forecast_scores(last: int = forecast_scores_view.DEFAULT_LAST):
    """Newest replay only: per horizon, the stored forecasts and persistence scored on the same measured moments."""
    try:
        window, scores = forecast_scores_view.read(postgres_storage, last)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return {
        "status": "success",
        "tag": window.tag,
        "unit": window.unit,
        "min_pairs": forecast_scores_view.MIN_PAIRS,
        "scores": scores,
        "window": window.window,
        "reading": forecast_scores_view.READING,
        "contract": plant_contract.series_stamp(
            has_measurements=bool(window.points),
            has_forecasts=window.has_forecasts,
            source_quality=window.source_quality,
            flags=window.flags + forecast_scores_view.flags(scores),
        ),
    }


# ------------------------------------------------------------

# 8.3 LATEST FORECAST PREDICTIONS

# ------------------------------------------------------------


@app.get("/predictions/latest")

def predictions_latest():



    predictions = (

        postgres_storage.get_latest_predictions(

            source_id=1,

            equipment_id=3,

            prediction_type="power_forecast",

        )

    )



    return {

        "status": "success",

        "predictions": predictions,

        "contract": plant_contract.forecast_stamp(has_values=bool(predictions)),

    }



# ------------------------------------------------------------

# 8.4 RECENT DSS DECISION HISTORY

# ------------------------------------------------------------



@app.get("/decision/history")

def decision_history(model_domain: Optional[str] = None):

    """Recent stored decision-support events, newest first, each labelled with its model domain.

    Without model_domain every configured domain is returned; each domain is read under its own lane key

    (config/lane_keys.json), one query per key."""

    try:

        events = recent_decision_events(postgres_storage, model_domain)

    except KeyError:

        raise HTTPException(status_code=422, detail="Unknown model_domain.") from None

    return {

        "status": "success",

        "events": events,

        "contract": plant_contract.decision_stamp(has_values=bool(events), flags=decision_event_flags(events)),

    }


# Operator answers to stored decisions: a review log in a local SQLite file, signed-in operators only, no control path
from scripts.api import reviews as decision_reviews
decision_reviews.configure(lambda event_id: next(
    (e for e in recent_decision_events(postgres_storage, None, limit=200) if e["event_id"] == event_id), None))
app.include_router(decision_reviews.router)


# Elia forced-outage risk (read-only research endpoints)
from scripts.api.outage_risk import router as outage_risk_router
app.include_router(outage_risk_router)


# Data contract: origin and lane headers, read-only write guard, lineage and sensor routes
from scripts.api.contract import install_contract
install_contract(app)
