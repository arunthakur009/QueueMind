"""Guards preventing stale, withdrawn, or contradicted fulfillment approvals."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.audit import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import Approval, Case
from queuemind.enums import ActorType, ApprovalStatus, CaseCategory, RelationshipType
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.constants import as_utc

FULFILLMENT_ACTION_TYPES = frozenset({"ORDER_CANCELLATION", "REFUND_EXECUTION"})
FULFILLMENT_CATEGORIES = frozenset({CaseCategory.CANCELLATION, CaseCategory.REFUND})
SHIFTED_INTENT_CATEGORIES = frozenset(
    {CaseCategory.DELIVERY, CaseCategory.INSTALLATION, CaseCategory.PRODUCT_DEFECT}
)


def _normalize_text(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def evaluate_fulfillment_action_guard(
    case: Case,
    action_type: str,
    *,
    approval_created_at: datetime | None = None,
) -> tuple[bool, str | None, str | None]:
    """Verify that customer intent still supports a cancellation or refund execution.

    Returns ``(allowed, block_code, reason)``.
    """
    if action_type not in FULFILLMENT_ACTION_TYPES:
        return True, None, None

    ordered_links = sorted(
        case.case_messages,
        key=lambda link: (as_utc(link.message.received_at), as_utc(link.linked_at)),
    )
    if not ordered_links:
        return True, None, None

    ordered_msgs = [link.message for link in ordered_links]
    classification = classify_complaint(ordered_msgs)

    if classification.intent_withdrawn:
        return (
            False,
            "intent_withdrawn",
            (
                "Customer withdrew cancellation or refund intent in a newer message; "
                f"{action_type} is blocked until re-confirmed."
            ),
        )

    if classification.conflicting_intent:
        return (
            False,
            "conflicting_intent",
            (
                "Customer messages express conflicting fulfillment instructions; "
                f"human clarification is required before {action_type}."
            ),
        )

    latest_single = classify_complaint([ordered_msgs[-1]])
    if (
        len(ordered_msgs) > 1
        and latest_single.category in {CaseCategory.DELIVERY, CaseCategory.INSTALLATION}
        and any(
            classify_complaint([m]).category in FULFILLMENT_CATEGORIES
            for m in ordered_msgs[:-1]
        )
    ):
        return (
            False,
            "intent_shifted",
            (
                "Customer's latest message shifted from cancellation/refund to "
                f"{latest_single.category.value}; re-confirm before {action_type}."
            ),
        )

    if approval_created_at is not None:
        cutoff = as_utc(approval_created_at)
        prior_texts = {
            _normalize_text(link.message.raw_text)
            for link in ordered_links
            if max(as_utc(link.message.received_at), as_utc(link.linked_at)) <= cutoff
        }
        newer_distinct = [
            link
            for link in ordered_links
            if max(as_utc(link.message.received_at), as_utc(link.linked_at)) > cutoff
            and link.relationship_type != RelationshipType.DUPLICATE
            and _normalize_text(link.message.raw_text) not in prior_texts
        ]
        if newer_distinct:
            latest_class = classify_complaint([newer_distinct[-1].message])
            shifted_from_cancel = (
                action_type == "ORDER_CANCELLATION"
                and latest_class.category == CaseCategory.REFUND
                and "cancel" not in _normalize_text(newer_distinct[-1].message.raw_text)
            )
            if (
                latest_class.intent_withdrawn
                or latest_class.conflicting_intent
                or latest_class.category in SHIFTED_INTENT_CATEGORIES
                or shifted_from_cancel
            ):
                return (
                    False,
                    "intent_superseded",
                    (
                        "A newer customer message arrived after approval creation and shifted "
                        f"intent ({latest_class.category.value}); re-confirm before {action_type}."
                    ),
                )

    return True, None, None


def supersede_stale_pending_approvals(
    session: Session,
    *,
    case: Case,
    classification_category: CaseCategory,
    intent_withdrawn: bool,
    conflicting_intent: bool,
    actor_id: str = "intelligence.intent_guard",
) -> list[UUID]:
    """Cancel PENDING refund/cancellation approvals when customer intent changed/withdrew."""
    if not (
        intent_withdrawn
        or conflicting_intent
        or classification_category not in FULFILLMENT_CATEGORIES
    ):
        return []

    pending = list(
        session.scalars(
            select(Approval).where(
                Approval.tenant_id == case.tenant_id,
                Approval.case_id == case.id,
                Approval.status == ApprovalStatus.PENDING,
            )
        ).all()
    )
    superseded_ids: list[UUID] = []
    for appr in pending:
        if appr.action_type not in FULFILLMENT_ACTION_TYPES:
            continue
        if (
            not intent_withdrawn
            and not conflicting_intent
            and appr.action_type == "REFUND_EXECUTION"
            and classification_category == CaseCategory.REFUND
        ):
            continue
        appr.status = ApprovalStatus.CANCELLED
        appr.reviewed_at = utc_now()
        appr.reviewer_comment = (
            "Automatically superseded because customer's latest request changed or withdrew intent."
        )
        superseded_ids.append(appr.id)
        record_audit_event(
            session,
            tenant_id=case.tenant_id,
            case_id=case.id,
            actor_type=ActorType.SYSTEM,
            actor_id=actor_id,
            action="APPROVAL_SUPERSEDED_BY_CUSTOMER_INTENT",
            target_type="approval",
            target_id=str(appr.id),
            details={
                "approval_id": str(appr.id),
                "action_type": appr.action_type,
                "latest_customer_request": case.latest_customer_request,
                "intent_withdrawn": intent_withdrawn,
                "conflicting_intent": conflicting_intent,
            },
        )
    if superseded_ids:
        session.flush()
    return superseded_ids
