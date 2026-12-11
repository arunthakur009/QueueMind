"""Unit tests for the structured Decision Explainer."""

from queuemind.enums import CaseCategory, EvidenceSource, Priority, RiskType
from queuemind.intelligence.classifier import ClassificationResult
from queuemind.intelligence.decision_explainer import build_explanation
from queuemind.intelligence.priority_engine import PriorityDecision
from queuemind.intelligence.risk_detector import RiskDetectionResult


def test_explanation_includes_override_evidence_and_disclaimer() -> None:
    classification = ClassificationResult(
        category=CaseCategory.FRAUD,
        confidence=0.89,
        evidence=[
            {
                "text": "extra cash requested",
                "category": "FRAUD",
                "source": EvidenceSource.CUSTOMER_MESSAGE.value,
            }
        ],
    )
    risk_result = RiskDetectionResult(
        risk_types=[RiskType.SUSPECTED_FRAUD, RiskType.PUBLIC_REPUTATION],
        evidence=[
            {
                "text": "extra cash requested",
                "risk_type": "SUSPECTED_FRAUD",
                "source": EvidenceSource.CUSTOMER_MESSAGE.value,
            }
        ],
        missing_information=["order_reference", "verified_customer_identity"],
        requires_human_review=True,
    )
    decision = PriorityDecision(
        priority=Priority.P1_HIGH,
        risk_score=None,
        applied_override="P1_FRAUD_OVERRIDE",
        score_breakdown=None,
        requires_human_review=True,
    )

    result = build_explanation(classification, risk_result, decision)
    assert result.category == CaseCategory.FRAUD
    assert result.priority == Priority.P1_HIGH
    assert result.requires_human_review is True
    assert "P1_FRAUD_OVERRIDE" in result.explanation
    assert "unverified customer allegations" in result.explanation
    assert "order_reference" in result.explanation
    assert len(result.evidence) >= 1
