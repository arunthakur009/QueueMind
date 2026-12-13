"""Assessment service connecting the intelligence engine to SQLAlchemy persistence."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from queuemind.audit import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import Case, CaseMessage, RiskAssessment
from queuemind.enums import ActorType, Priority
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.constants import (
    DEFAULT_THRESHOLDS,
    DEFAULT_WEIGHTS,
    PriorityThresholds,
    ScoringWeights,
    as_utc,
)
from queuemind.intelligence.decision_explainer import build_explanation
from queuemind.intelligence.intent_guard import supersede_stale_pending_approvals
from queuemind.intelligence.priority_engine import calculate_priority
from queuemind.intelligence.risk_detector import detect_risks
from queuemind.schemas.risk import CaseAssessmentResult


class CaseNotFoundError(ValueError):
    """Raised when assess_case is called with a non-existent case_id."""


def evaluate_case_messages(
    case: Case,
    *,
    weights: ScoringWeights = DEFAULT_WEIGHTS,
    thresholds: PriorityThresholds = DEFAULT_THRESHOLDS,
) -> CaseAssessmentResult:
    """Run the pure deterministic intelligence pipeline on a Case and its linked messages."""
    ordered_links = sorted(
        case.case_messages,
        key=lambda link: (as_utc(link.message.received_at), as_utc(link.linked_at)),
    )
    messages = [link.message for link in ordered_links]

    classification = classify_complaint(messages)
    risk_result = detect_risks(
        messages,
        case_order_reference=case.order_reference,
        case_customer_id=case.customer_id,
    )
    decision = calculate_priority(
        risk_result,
        classification.category,
        message_count=max(1, len(messages)),
        weights=weights,
        thresholds=thresholds,
    )
    return build_explanation(classification, risk_result, decision)


def assess_case(
    session: Session,
    case_id: UUID,
    *,
    assessed_at: datetime | None = None,
    weights: ScoringWeights = DEFAULT_WEIGHTS,
    thresholds: PriorityThresholds = DEFAULT_THRESHOLDS,
    supersede_stale_approvals: bool = True,
    auto_commit: bool = True,
) -> RiskAssessment:
    """Assess a consolidated case, persist RiskAssessment, and update case metadata.

    Preserves all historical ComplaintMessage records and avoids creating duplicate
    RiskAssessment rows when the computed assessment is identical to the latest one.
    """
    case = session.scalar(
        select(Case)
        .options(joinedload(Case.case_messages).joinedload(CaseMessage.message))
        .execution_options(populate_existing=True)
        .where(Case.id == case_id)
    )
    if case is None:
        raise CaseNotFoundError(f"Case {case_id} not found")

    result = evaluate_case_messages(case, weights=weights, thresholds=thresholds)
    risk_type_values = [rt.value for rt in result.risk_types]

    # Update case classification & priority without altering historical messages or status
    case.category = result.category
    case.priority = result.priority

    ordered_links = sorted(
        case.case_messages,
        key=lambda link: (as_utc(link.message.received_at), as_utc(link.linked_at)),
    )
    if ordered_links:
        latest_raw = (ordered_links[-1].message.raw_text or "").strip()
        if latest_raw:
            case.latest_customer_request = latest_raw
        if supersede_stale_approvals:
            post_class = classify_complaint([link.message for link in ordered_links])
            superseded_app = supersede_stale_pending_approvals(
                session,
                case=case,
                classification_category=post_class.category,
                intent_withdrawn=post_class.intent_withdrawn,
                conflicting_intent=post_class.conflicting_intent,
                actor_id="intelligence.assessment_service",
            )
            if (
                superseded_app
                or post_class.intent_withdrawn
                or post_class.conflicting_intent
                or result.priority in {Priority.P0_CRITICAL, Priority.P1_HIGH}
            ):
                from queuemind.responses.service import supersede_stale_response_drafts

                if superseded_app or post_class.intent_withdrawn or post_class.conflicting_intent:
                    supersede_stale_response_drafts(
                        session,
                        case=case,
                        reason="Customer intent shifted or conflicted during reassessment.",
                        actor_id="intelligence.assessment_service",
                    )

    # Check if latest persisted assessment is already identical
    latest_assessment = session.scalar(
        select(RiskAssessment)
        .where(RiskAssessment.case_id == case.id)
        .order_by(RiskAssessment.assessed_at.desc())
        .limit(1)
    )
    if (
        latest_assessment is not None
        and latest_assessment.priority == result.priority
        and latest_assessment.risk_score == result.risk_score
        and latest_assessment.risk_types == risk_type_values
        and latest_assessment.requires_human_review == result.requires_human_review
        and latest_assessment.explanation == result.explanation
    ):
        if auto_commit:
            session.commit()
        else:
            session.flush()
        return latest_assessment

    assessment = RiskAssessment(
        tenant_id=case.tenant_id,
        case_id=case.id,
        priority=result.priority,
        risk_score=result.risk_score,
        confidence=result.confidence,
        risk_types=risk_type_values,
        evidence=result.evidence,
        missing_information=result.missing_information,
        explanation=result.explanation,
        requires_human_review=result.requires_human_review,
        assessed_at=assessed_at or utc_now(),
    )
    session.add(assessment)

    record_audit_event(
        session,
        tenant_id=case.tenant_id,
        case_id=case.id,
        actor_type=ActorType.SYSTEM,
        actor_id="intelligence.assessment_service",
        action="CASE_ASSESSED",
        target_type="case",
        target_id=case.case_reference,
        details={
            "category": result.category.value,
            "priority": result.priority.value,
            "risk_score": result.risk_score,
            "applied_override": result.applied_override,
            "requires_human_review": result.requires_human_review,
        },
    )

    if auto_commit:
        session.commit()
    else:
        session.flush()
    session.refresh(assessment)
    return assessment


def assess_all_cases(session: Session) -> list[RiskAssessment]:
    """Assess all cases in the database in deterministic case_reference order."""
    case_ids = session.scalars(select(Case.id).order_by(Case.case_reference)).all()
    return [assess_case(session, cid) for cid in case_ids]
