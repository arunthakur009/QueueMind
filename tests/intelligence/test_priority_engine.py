"""Unit tests for Priority Engine hard overrides and configurable weighted scoring."""

import pytest

from queuemind.enums import CaseCategory, Priority, RiskType
from queuemind.intelligence.constants import PriorityThresholds, ScoringWeights
from queuemind.intelligence.priority_engine import calculate_priority
from queuemind.intelligence.risk_detector import RiskDetectionResult


def test_p0_safety_override_beats_low_exposure_and_missing_order() -> None:
    risk = RiskDetectionResult(
        risk_types=[RiskType.ELECTRICAL_HAZARD],
        missing_information=["order_reference", "verified_customer_identity"],
        is_public_channel=False,
        follower_count=0,
        requires_human_review=True,
    )
    decision = calculate_priority(risk, CaseCategory.PRODUCT_SAFETY, message_count=1)
    assert decision.priority == Priority.P0_CRITICAL
    assert decision.applied_override == "P0_SAFETY_OVERRIDE"
    assert decision.risk_score is None
    assert decision.requires_human_review is True


def test_p1_legal_and_fraud_overrides() -> None:
    legal_risk = RiskDetectionResult(
        risk_types=[RiskType.LEGAL_EXPOSURE],
        formal_legal_exposure=True,
        requires_human_review=True,
    )
    legal_dec = calculate_priority(legal_risk, CaseCategory.LEGAL)
    assert legal_dec.priority == Priority.P1_HIGH
    assert legal_dec.applied_override == "P1_LEGAL_OVERRIDE"

    fraud_risk = RiskDetectionResult(
        risk_types=[RiskType.SUSPECTED_FRAUD],
        requires_human_review=True,
    )
    fraud_dec = calculate_priority(fraud_risk, CaseCategory.FRAUD)
    assert fraud_dec.priority == Priority.P1_HIGH
    assert fraud_dec.applied_override == "P1_FRAUD_OVERRIDE"


def test_weighted_scoring_is_configurable() -> None:
    risk = RiskDetectionResult(
        risk_types=[RiskType.PRODUCT_FAILURE, RiskType.PUBLIC_REPUTATION],
        is_public_channel=True,
        follower_count=15000,
    )
    default_dec = calculate_priority(risk, CaseCategory.PRODUCT_DEFECT)
    assert default_dec.priority == Priority.P2_ELEVATED
    assert default_dec.score_breakdown is not None
    assert 60.0 <= default_dec.score_breakdown.weighted_score < 80.0

    # Custom thresholds can re-bucket the same weighted score
    strict_thresholds = PriorityThresholds(p1_min=60.0, p2_min=40.0, p3_min=20.0)
    custom_dec = calculate_priority(
        risk, CaseCategory.PRODUCT_DEFECT, thresholds=strict_thresholds
    )
    assert custom_dec.priority == Priority.P1_HIGH


def test_scoring_weights_must_sum_to_one() -> None:
    with pytest.raises(ValueError, match="sum to 1.0"):
        ScoringWeights(risk_severity=0.5, customer_impact=0.5, time_sensitivity=0.5)
