"""Structured decision explainer for QueueMind assessments."""

from typing import Any

from queuemind.enums import CaseCategory, Priority, RiskType
from queuemind.intelligence.classifier import ClassificationResult
from queuemind.intelligence.priority_engine import PriorityDecision
from queuemind.intelligence.risk_detector import RiskDetectionResult
from queuemind.schemas.risk import CaseAssessmentResult


def _merge_evidence(
    classification: ClassificationResult,
    risk_result: RiskDetectionResult,
) -> list[dict[str, Any]]:
    """Combine classification and risk evidence without duplicating identical items."""
    merged: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str | None]] = set()

    for item in [*risk_result.evidence, *classification.evidence]:
        key = (
            str(item.get("text", "")),
            item.get("risk_type") or item.get("category"),
            item.get("source"),
        )
        if key not in seen:
            seen.add(key)
            merged.append(item)

    return merged


def build_explanation(
    classification: ClassificationResult,
    risk_result: RiskDetectionResult,
    decision: PriorityDecision,
) -> CaseAssessmentResult:
    """Build a structured, auditable explanation for a case assessment."""
    parts: list[str] = [
        f"Assigned category {classification.category.value} "
        f"(classification confidence {classification.confidence:.2f}) "
        f"and priority {decision.priority.value}."
    ]

    if decision.applied_override:
        parts.append(
            f"Hard override '{decision.applied_override}' was applied prior to weighted scoring."
        )
    elif decision.score_breakdown is not None:
        sb = decision.score_breakdown
        parts.append(
            f"Weighted risk score {sb.weighted_score:.2f}/100 "
            f"(severity={sb.risk_severity:.0f}, impact={sb.customer_impact:.0f}, "
            f"time={sb.time_sensitivity:.0f}, history={sb.unresolved_history:.0f}, "
            f"exposure={sb.public_exposure:.0f})."
        )

    if risk_result.risk_types:
        risk_names = ", ".join(rt.value for rt in risk_result.risk_types)
        parts.append(f"Detected risk signals: {risk_names}.")

    if decision.priority == Priority.P0_CRITICAL:
        parts.append(
            "Immediate safety escalation required; do not advise continued use "
            "or ordinary troubleshooting of the appliance."
        )
    elif risk_result.potential_safety_concern:
        parts.append(
            "Potential safety concern flagged for human investigation "
            "without applying a P0 override."
        )

    if risk_result.vulnerability_indicators:
        vuln_list = ", ".join(risk_result.vulnerability_indicators)
        parts.append(
            f"Household/vulnerability context noted ({vuln_list}); "
            "does not independently force P0."
        )

    if classification.category == CaseCategory.LEGAL:
        parts.append(
            "Legal escalation required; do not issue an unauthorised admission "
            "of liability or public reply."
        )

    if RiskType.SUSPECTED_FRAUD in risk_result.risk_types:
        parts.append(
            "Fraud-related signals represent unverified customer allegations, "
            "not independently confirmed misconduct; investigate internally "
            "without public accusation."
        )

    if risk_result.has_company_mock_record:
        parts.append(
            "Company record metadata was referenced from source-provided data "
            "and is not independently verified live payment data."
        )
    if risk_result.verification_required:
        parts.append(
            "Verification required: company refund processing differs from "
            "confirmed bank settlement."
        )

    if risk_result.conflicting_intent or classification.conflicting_intent:
        parts.append(
            "Conflicting or updated customer intent detected across history; "
            "confirm latest customer request before any refund or cancellation approval."
        )

    if risk_result.is_troubleshooting and decision.priority == Priority.P4_LOW:
        parts.append(
            "Safe troubleshooting guidance recommended; no emergency escalation required."
        )

    if risk_result.missing_information:
        parts.append(
            "Missing information: " + ", ".join(risk_result.missing_information) + "."
        )

    if decision.requires_human_review:
        parts.append("Flagged for human review.")

    merged_evidence = _merge_evidence(classification, risk_result)

    return CaseAssessmentResult(
        category=classification.category,
        priority=decision.priority,
        risk_score=decision.risk_score,
        confidence=classification.confidence,
        risk_types=list(risk_result.risk_types),
        evidence=merged_evidence,
        missing_information=list(risk_result.missing_information),
        applied_override=decision.applied_override,
        score_breakdown=decision.score_breakdown,
        explanation=" ".join(parts),
        requires_human_review=decision.requires_human_review,
    )
