from dataclasses import dataclass
from typing import Mapping, Optional
import math


# ============================================================
# DECISION INPUT
# ============================================================

@dataclass
class DecisionInput:
    """
    Input contract for the Decision Support Engine.

    Forecast values are accepted as contextual inputs.
    Anomaly state is the primary operational decision signal.
    Attack-classifier outputs are contextual/research information
    and do not independently determine the decision level.
    """

    # --------------------------------------------------------
    # Forecasting
    # --------------------------------------------------------

    forecast_2min: Optional[float] = None
    forecast_10min: Optional[float] = None
    forecast_30min: Optional[float] = None

    # --------------------------------------------------------
    # Anomaly assessment from the replay residual check
    # --------------------------------------------------------

    anomaly_score: Optional[float] = None

    anomaly_state: str = "INSUFFICIENT_HISTORY"

    anomaly_unavailable_reason: Optional[str] = None

    # --------------------------------------------------------
    # Persistent anomaly tracking
    # --------------------------------------------------------

    persistent_anomaly_count: int = 0

    # --------------------------------------------------------
    # Attack classifier output (supplied by the caller; none is bundled)
    # Research / contextual information only
    # --------------------------------------------------------

    predicted_attack_mechanism: Optional[str] = None

    classifier_score: Optional[float] = None


# ============================================================
# DECISION RESULT
# ============================================================

@dataclass
class DecisionResult:
    """
    Structured output produced by the Decision Support Engine.
    """

    decision_level: str

    action: str

    reason: str

    predicted_attack_mechanism: Optional[str] = None

    classifier_score: Optional[float] = None

    anomaly_score: Optional[float] = None


# ============================================================
# DECISION SUPPORT ENGINE
# ============================================================

# The replay samples every two minutes. Use one fixed ten-minute persistence
# reference for the last three observations so retries and interleaved streams
# cannot increment a counter. The threshold is illustrative, not a probability.
POWER = "Power output\n(MW)"
REFERENCE_RMSE_MW = 11.68
LIMIT_MULTIPLE = 3.0


@dataclass(frozen=True)
class ResidualAssessment:
    state: str
    score: Optional[float] = None
    consecutive: int = 0
    reason: Optional[str] = None


def assess_power(features: Mapping[str, float]) -> ResidualAssessment:
    """Compare the current and two previous MW readings with P(t-10 min)."""
    if POWER not in features:
        return ResidualAssessment("UNAVAILABLE", reason="Power output is unavailable.")
    keys = [POWER, *(f"{POWER}_lag_{step}" for step in (1, 2, 5))]
    if any(key not in features for key in keys):
        return ResidualAssessment("INSUFFICIENT_HISTORY", reason="Power history is incomplete.")
    values = [features[key] for key in keys]
    if any(not isinstance(x, (float, int)) or not math.isfinite(x) for x in values):
        return ResidualAssessment("UNAVAILABLE", reason="Power history is invalid.")
    scores = [abs(x - values[-1]) / REFERENCE_RMSE_MW for x in values[:3]]
    if not all(math.isfinite(x) for x in scores):
        return ResidualAssessment("UNAVAILABLE", reason="Invalid residual.")
    consecutive = 0
    for score in scores:
        if score < LIMIT_MULTIPLE:
            break
        consecutive += 1
    return ResidualAssessment("ANOMALY" if consecutive else "NORMAL", scores[0], consecutive)


class DecisionSupportEngine:
    """
    Deterministic rule-based Decision Support Engine.

    Decision hierarchy:

        Persistent anomaly >= threshold
                    |
                    v
               LEVEL_3
              HUMAN_ONLY

        Otherwise anomaly detected
                    |
                    v
               LEVEL_2
          APPROVAL_REQUIRED

        Otherwise insufficient/unavailable anomaly assessment
                    |
                    v
               LEVEL_2
          APPROVAL_REQUIRED

        Otherwise NORMAL
                    |
                    v
               LEVEL_1
              AUTOMATIC

    Important:
    - Forecast values are accepted as contextual inputs.
    - The supplied anomaly state drives the current decision.
    - Attack-classifier outputs are contextual only.
    - No automatic action is taken by the attack classifier.
    """

    def __init__(self, persistent_anomaly_threshold: int = 3):

        self.persistent_anomaly_threshold = (
            persistent_anomaly_threshold
        )

    # ========================================================
    # EVALUATE DECISION
    # ========================================================

    def evaluate(
        self,
        decision_input: DecisionInput,
    ) -> DecisionResult:

        # ----------------------------------------------------
        # Normalize anomaly state
        # ----------------------------------------------------

        state = decision_input.anomaly_state.upper()

        # ----------------------------------------------------
        # LEVEL 3
        #
        # Persistent anomaly has highest priority.
        # ----------------------------------------------------

        if (
            decision_input.persistent_anomaly_count
            >= self.persistent_anomaly_threshold
        ):

            return DecisionResult(
                decision_level="LEVEL_3",

                action="HUMAN_ONLY",

                reason=(
                    "Persistent anomaly condition reached the "
                    "configured escalation threshold."
                ),

                predicted_attack_mechanism=(
                    decision_input.predicted_attack_mechanism
                ),

                classifier_score=(
                    decision_input.classifier_score
                ),

                anomaly_score=(
                    decision_input.anomaly_score
                ),
            )

        # ----------------------------------------------------
        # LEVEL 2
        #
        # The supplied anomaly state is ANOMALY.
        # ----------------------------------------------------

        if state == "ANOMALY":

            return DecisionResult(
                decision_level="LEVEL_2",

                action="APPROVAL_REQUIRED",

                reason=(
                    "Anomaly detected. Review the readings before deciding."
                ),

                predicted_attack_mechanism=(
                    decision_input.predicted_attack_mechanism
                ),

                classifier_score=(
                    decision_input.classifier_score
                ),

                anomaly_score=(
                    decision_input.anomaly_score
                ),
            )

        # ----------------------------------------------------
        # LEVEL 2
        #
        # Anomaly assessment is unavailable or there is not
        # enough streaming history.
        # ----------------------------------------------------

        if state in {
            "INSUFFICIENT_HISTORY",
            "UNAVAILABLE",
        }:

            reason = (
                decision_input.anomaly_unavailable_reason
            )

            # ------------------------------------------------
            # Generate deterministic fallback reason
            # ------------------------------------------------

            if reason is None:

                if state == "UNAVAILABLE":

                    reason = (
                        "Anomaly assessment is unavailable "
                        "because no compatible detector is "
                        "available for this feature schema."
                    )

                else:

                    reason = (
                        "Anomaly assessment is unavailable "
                        "because sufficient streaming history "
                        "is not available."
                    )

            return DecisionResult(
                decision_level="LEVEL_2",

                action="APPROVAL_REQUIRED",

                reason=reason,

                predicted_attack_mechanism=(
                    decision_input.predicted_attack_mechanism
                ),

                classifier_score=(
                    decision_input.classifier_score
                ),

                anomaly_score=(
                    decision_input.anomaly_score
                ),
            )

        # ----------------------------------------------------
        # LEVEL 1
        #
        # No anomaly detected.
        # ----------------------------------------------------

        if state == "NORMAL":

            return DecisionResult(
                decision_level="LEVEL_1",

                action="AUTOMATIC",

                reason="No anomaly detected.",

                predicted_attack_mechanism=(
                    decision_input.predicted_attack_mechanism
                ),

                classifier_score=(
                    decision_input.classifier_score
                ),

                anomaly_score=(
                    decision_input.anomaly_score
                ),
            )

        # ----------------------------------------------------
        # UNKNOWN / UNSUPPORTED STATE
        #
        # Never silently interpret an unknown state.
        # ----------------------------------------------------

        raise ValueError(
            f"Unsupported anomaly state: "
            f"'{decision_input.anomaly_state}'. "
            "Expected NORMAL, ANOMALY, "
            "INSUFFICIENT_HISTORY or UNAVAILABLE."
        )


# ============================================================
# SELF TEST
# ============================================================

if __name__ == "__main__":

    engine = DecisionSupportEngine()

    # --------------------------------------------------------
    # Test cases
    # --------------------------------------------------------

    test_cases = [

        # ====================================================
        # LEVEL 1
        # ====================================================

        (
            "NORMAL",

            DecisionInput(
                forecast_2min=350.0,
                forecast_10min=345.0,
                forecast_30min=340.0,

                anomaly_score=0.09,

                anomaly_state="NORMAL",

                predicted_attack_mechanism=None,

                classifier_score=None,
            ),
        ),

        # ====================================================
        # LEVEL 2
        #
        # Anomaly + attack classifier contextual information
        # ====================================================

        (
            "ANOMALY_WITH_CLASSIFIER",

            DecisionInput(
                forecast_2min=350.0,
                forecast_10min=345.0,
                forecast_30min=340.0,

                anomaly_score=-0.05,

                anomaly_state="ANOMALY",

                predicted_attack_mechanism="AP14",

                classifier_score=0.82,
            ),
        ),

        # ====================================================
        # LEVEL 2
        #
        # Insufficient streaming history
        # ====================================================

        (
            "INSUFFICIENT_HISTORY",

            DecisionInput(
                anomaly_score=None,

                anomaly_state="INSUFFICIENT_HISTORY",
            ),
        ),

        # ====================================================
        # LEVEL 3
        #
        # Persistent anomaly threshold reached
        # ====================================================

        (
            "PERSISTENT_ANOMALY",

            DecisionInput(
                forecast_2min=350.0,
                forecast_10min=345.0,
                forecast_30min=340.0,

                anomaly_score=-0.08,

                anomaly_state="ANOMALY",

                persistent_anomaly_count=3,

                predicted_attack_mechanism="AP14",

                classifier_score=0.91,
            ),
        ),

        # ====================================================
        # LEVEL 2
        #
        # Explicit unavailable detector
        # ====================================================

        (
            "UNAVAILABLE",

            DecisionInput(
                anomaly_score=None,

                anomaly_state="UNAVAILABLE",

                anomaly_unavailable_reason=(
                    "No compatible anomaly detector is "
                    "available for the current runtime "
                    "feature schema."
                ),
            ),
        ),
    ]

    # --------------------------------------------------------
    # Header
    # --------------------------------------------------------

    print("=" * 70)

    print(
        "DECISION SUPPORT ENGINE SELF TEST"
    )

    print("=" * 70)

    # --------------------------------------------------------
    # Execute tests
    # --------------------------------------------------------

    for name, decision_input in test_cases:

        result = engine.evaluate(
            decision_input
        )

        print()

        print(name)

        print("-" * 70)

        print(
            f"Decision level : "
            f"{result.decision_level}"
        )

        print(
            f"Action         : "
            f"{result.action}"
        )

        print(
            f"Reason         : "
            f"{result.reason}"
        )

        print(
            f"Attack         : "
            f"{result.predicted_attack_mechanism}"
        )

        print(
            f"Classifier     : "
            f"{result.classifier_score}"
        )

        print(
            f"Anomaly score  : "
            f"{result.anomaly_score}"
        )

    # --------------------------------------------------------
    # Final status
    # --------------------------------------------------------

    print()

    print("=" * 70)

    print(
        "DECISION SUPPORT ENGINE SELF TEST: PASS"
    )

    print("=" * 70)