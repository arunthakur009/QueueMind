"""Deterministic Priority Engine with hard overrides and configurable weighted scoring."""

from dataclasses import dataclass

from queuemind.enums import CaseCategory, Priority, RiskType
from queuemind.intelligence.constants import (
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
    HIGH_EXPOSURE_FOLLOWER_THRESHOLD,
    PriorityThresholds,
    ScoringWeights,
)
from queuemind.intelligence.risk_detector import RiskDetectionResult
from queuemind.schemas.risk import ScoreBreakdown

SAFETY_RISK_TYPES: frozenset[RiskType] = frozenset(
    {
        RiskType.ELECTRICAL_HAZARD,
        RiskType.FIRE_HAZARD,
        RiskType.PHYSICAL_INJURY,
        RiskType.PRODUCT_SAFETY,
    }
)


@dataclass
class PriorityDecision:
    """Output of the deterministic Priority Engine."""

    priority: Priority
    risk_score: float | None
    applied_override: str | None
    score_breakdown: ScoreBreakdown | None
    requires_human_review: bool


def _compute_factors(
    risk_result: RiskDetectionResult,
    category: CaseCategory,
    message_count: int,
) -> tuple[float, float, float, float, float]:
    """Compute normalized 0-100 factor scores without using emotional sentiment."""
    risks = set(risk_result.risk_types)

    # 1. Risk Severity (0-100)
    if risk_result.potential_safety_concern:
        risk_severity = 75.0
    elif RiskType.PRODUCT_FAILURE in risks:
        risk_severity = 75.0
    elif RiskType.FINANCIAL_DISPUTE in risks or RiskType.DELIVERY_DELAY in risks:
        risk_severity = 45.0
    elif category in (CaseCategory.CANCELLATION, CaseCategory.REFUND, CaseCategory.DELIVERY):
        risk_severity = 45.0
    elif category == CaseCategory.INSTALLATION:
        risk_severity = 40.0
    else:
        risk_severity = 15.0

    # 2. Customer Impact (0-100)
    if risk_result.potential_safety_concern:
        customer_impact = 70.0
    elif RiskType.PRODUCT_FAILURE in risks:
        customer_impact = 70.0
    elif RiskType.FINANCIAL_DISPUTE in risks or category in (
        CaseCategory.REFUND,
        CaseCategory.CANCELLATION,
        CaseCategory.DELIVERY,
    ):
        customer_impact = 50.0
    else:
        customer_impact = 20.0

    # Household vulnerability adjusts impact moderately without manufacturing P0
    if risk_result.vulnerability_indicators:
        customer_impact = min(100.0, customer_impact + 10.0)

    # 3. Time Sensitivity (0-100)
    if category in (CaseCategory.CANCELLATION, CaseCategory.DELIVERY, CaseCategory.REFUND):
        time_sensitivity = 55.0
    elif risk_result.potential_safety_concern or RiskType.PRODUCT_FAILURE in risks:
        time_sensitivity = 50.0
    else:
        time_sensitivity = 15.0

    # 4. Unresolved History (0-100)
    if RiskType.REPEATED_UNRESOLVED_COMPLAINT in risks or message_count > 1:
        unresolved_history = min(100.0, 50.0 + 15.0 * (message_count - 1))
    elif RiskType.FINANCIAL_DISPUTE in risks:
        unresolved_history = 30.0
    elif RiskType.PRODUCT_FAILURE in risks:
        unresolved_history = 20.0
    else:
        unresolved_history = 10.0

    # 5. Public Exposure (0-100) — contextual only
    if risk_result.is_public_channel:
        if (risk_result.follower_count or 0) >= HIGH_EXPOSURE_FOLLOWER_THRESHOLD:
            public_exposure = 85.0
        else:
            public_exposure = 65.0
    else:
        public_exposure = 0.0

    return (
        risk_severity,
        customer_impact,
        time_sensitivity,
        unresolved_history,
        public_exposure,
    )


def calculate_priority(
    risk_result: RiskDetectionResult,
    category: CaseCategory,
    *,
    message_count: int = 1,
    weights: ScoringWeights = DEFAULT_WEIGHTS,
    thresholds: PriorityThresholds = DEFAULT_THRESHOLDS,
) -> PriorityDecision:
    """Assign Priority via hard overrides first, then configurable weighted scoring."""
    # ------------------------------------------------------------------
    # 1. Non-negotiable P0 safety override
    # ------------------------------------------------------------------
    if any(rt in SAFETY_RISK_TYPES for rt in risk_result.risk_types):
        return PriorityDecision(
            priority=Priority.P0_CRITICAL,
            risk_score=None,
            applied_override="P0_SAFETY_OVERRIDE",
            score_breakdown=None,
            requires_human_review=True,
        )

    # ------------------------------------------------------------------
    # 2. Non-negotiable P1 legal / suspected-fraud overrides
    # ------------------------------------------------------------------
    if risk_result.formal_legal_exposure:
        return PriorityDecision(
            priority=Priority.P1_HIGH,
            risk_score=None,
            applied_override="P1_LEGAL_OVERRIDE",
            score_breakdown=None,
            requires_human_review=True,
        )

    if RiskType.SUSPECTED_FRAUD in risk_result.risk_types:
        return PriorityDecision(
            priority=Priority.P1_HIGH,
            risk_score=None,
            applied_override="P1_FRAUD_OVERRIDE",
            score_breakdown=None,
            requires_human_review=True,
        )

    # ------------------------------------------------------------------
    # 3. Configurable weighted scoring (0-100)
    # ------------------------------------------------------------------
    r_sev, c_imp, t_sen, u_hist, p_exp = _compute_factors(
        risk_result, category, message_count
    )
    weighted = round(
        weights.risk_severity * r_sev
        + weights.customer_impact * c_imp
        + weights.time_sensitivity * t_sen
        + weights.unresolved_history * u_hist
        + weights.public_exposure * p_exp,
        2,
    )

    breakdown = ScoreBreakdown(
        risk_severity=r_sev,
        customer_impact=c_imp,
        time_sensitivity=t_sen,
        unresolved_history=u_hist,
        public_exposure=p_exp,
        weighted_score=weighted,
    )

    if weighted >= thresholds.p1_min:
        priority = Priority.P1_HIGH
    elif weighted >= thresholds.p2_min:
        priority = Priority.P2_ELEVATED
    elif weighted >= thresholds.p3_min:
        priority = Priority.P3_NORMAL
    else:
        priority = Priority.P4_LOW

    return PriorityDecision(
        priority=priority,
        risk_score=weighted,
        applied_override=None,
        score_breakdown=breakdown,
        requires_human_review=risk_result.requires_human_review,
    )
