"""Persistent Stage 3 response draft lifecycle, approval sync, and intent-drift guard."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from queuemind.audit import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import (
    Approval,
    Case,
    CaseMessage,
    ResponseDraft,
)
from queuemind.enums import (
    ActorType,
    ApprovalStatus,
    Channel,
    DraftStatus,
    Priority,
    RelationshipType,
    ResolutionActionType,
    ResponseType,
    UserRole,
)
from queuemind.intelligence.intent_guard import evaluate_fulfillment_action_guard
from queuemind.responses.validator import validate_response_draft_policy
from queuemind.schemas.responses import (
    DraftPolicyValidationResult,
    EvidenceReferenceItem,
    GroundedClaim,
    ResolutionProposalSchema,
    ResponseDeliveryAttemptRead,
    ResponseDraftRead,
    StructuredResponseDraftCreate,
)

APPROVER_ROLES: frozenset[UserRole] = frozenset(
    {UserRole.SUPPORT_MANAGER, UserRole.OPS_LEAD, UserRole.ADMIN}
)

_OPEN_DRAFT_STATUSES: tuple[DraftStatus, ...] = (
    DraftStatus.GENERATED,
    DraftStatus.NEEDS_REVIEW,
    DraftStatus.PENDING_APPROVAL,
    DraftStatus.EDITED,
    DraftStatus.APPROVED,
    DraftStatus.READY_FOR_DELIVERY,
)


class DraftError(RuntimeError):
    """Base error for Stage 3 draft lifecycle operations."""


class DraftNotFoundError(DraftError):
    """Raised when a case or response draft does not exist in caller's tenant."""


class DraftValidationError(DraftError):
    """Raised when draft payload or references fail structural/reference validation."""


class DraftConflictError(DraftError):
    """Raised on stale/superseded drafts, invalid transitions, or policy conflicts."""


class DraftForbiddenError(DraftError):
    """Raised when caller lacks RBAC or violates separation-of-duties rules."""


def _supports_row_locks(session: Session) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name != "sqlite"


def _resolve_case_in_tenant(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    lock_row: bool = False,
) -> Case:
    cleaned = case_ref_or_id.strip()
    parsed_uuid: UUID | None = None
    try:
        parsed_uuid = UUID(cleaned)
    except ValueError:
        parsed_uuid = None

    if lock_row:
        stmt = select(Case).options(
            selectinload(Case.customer),
            selectinload(Case.case_messages).selectinload(CaseMessage.message),
            selectinload(Case.risk_assessments),
        )
    else:
        stmt = select(Case).options(
            joinedload(Case.customer),
            joinedload(Case.case_messages).joinedload(CaseMessage.message),
            joinedload(Case.risk_assessments),
        )
    if parsed_uuid is not None:
        stmt = stmt.where((Case.id == parsed_uuid) | (Case.case_reference == cleaned))
    else:
        stmt = stmt.where(Case.case_reference == cleaned)

    if lock_row and _supports_row_locks(session):
        stmt = stmt.with_for_update()

    cases = list(session.scalars(stmt).unique().all())
    tenant_case = next((c for c in cases if c.tenant_id == tenant_id), None)
    if tenant_case is not None:
        return tenant_case
    if cases:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            actor_type=ActorType.HUMAN,
            actor_id="responses.service",
            action="CROSS_TENANT_ACCESS_BLOCKED",
            target_type="case",
            target_id=cleaned,
            details={"reason": "cross_tenant_case_draft_access"},
        )
        session.commit()
    raise DraftNotFoundError(f"Case '{case_ref_or_id}' not found.")


def _latest_non_duplicate_message(case: Case) -> Any | None:
    non_dup = [
        link.message
        for link in sorted(
            case.case_messages,
            key=lambda item: (item.message.received_at, item.linked_at, str(item.message.id)),
        )
        if link.relationship_type != RelationshipType.DUPLICATE
    ]
    return non_dup[-1] if non_dup else None


def _approval_action_type_for_draft(
    *,
    channel: Channel,
    response_type: ResponseType,
    resolution_proposal: ResolutionProposalSchema | None,
) -> str:
    if resolution_proposal is not None:
        mapping = {
            ResolutionActionType.ORDER_CANCELLATION: "ORDER_CANCELLATION",
            ResolutionActionType.REFUND: "REFUND_EXECUTION",
            ResolutionActionType.REPLACEMENT: "REPLACEMENT_PROPOSAL",
            ResolutionActionType.REPAIR: "REPAIR_PROPOSAL",
            ResolutionActionType.SERVICE_APPOINTMENT: "SERVICE_APPOINTMENT",
            ResolutionActionType.ESCALATION: "SAFETY_OR_RISK_ESCALATION",
        }
        if resolution_proposal.proposed_action in mapping:
            return mapping[resolution_proposal.proposed_action]
    if channel in {Channel.INSTAGRAM, Channel.X}:
        return "PUBLIC_SOCIAL_REPLY"
    if response_type == ResponseType.SAFETY_ESCALATION:
        return "SAFETY_ESCALATION_RESPONSE"
    if response_type == ResponseType.LEGAL_ESCALATION:
        return "LEGAL_ESCALATION_RESPONSE"
    if response_type == ResponseType.FRAUD_ESCALATION:
        return "FRAUD_ESCALATION_RESPONSE"
    return "EXTERNAL_CUSTOMER_COMMUNICATION"


def build_policy_result_for_draft(
    session: Session,
    *,
    case: Case,
    draft: ResponseDraft,
) -> DraftPolicyValidationResult:
    """Re-run deterministic policy validation against a persisted draft ORM instance."""
    evidence = [
        EvidenceReferenceItem.model_validate(item) for item in (draft.evidence_references or [])
    ]
    claims = [GroundedClaim.model_validate(item) for item in (draft.claims or [])]
    proposal = (
        ResolutionProposalSchema.model_validate(draft.resolution_proposal)
        if draft.resolution_proposal
        else None
    )
    return validate_response_draft_policy(
        session,
        case=case,
        channel=draft.channel,
        response_type=draft.response_type,
        response_text=draft.current_text,
        evidence_references=evidence,
        claims=claims,
        resolution_proposal=proposal,
        safety_escalation=draft.safety_escalation,
        language=draft.language,
        based_on_last_message_id=draft.based_on_last_message_id,
        existing_draft=draft,
    )


def to_response_draft_read(
    session: Session,
    draft: ResponseDraft,
    *,
    case_reference: str | None = None,
) -> ResponseDraftRead:
    """Serialize a ResponseDraft ORM row into the strict ResponseDraftRead contract."""
    ref = case_reference
    if ref is None:
        case_obj = session.get(Case, draft.case_id)
        ref = case_obj.case_reference if case_obj is not None else str(draft.case_id)

    approval_status: ApprovalStatus | None = None
    if draft.approval_id is not None:
        app_obj = session.get(Approval, draft.approval_id)
        if app_obj is not None:
            approval_status = app_obj.status

    evidence = [
        EvidenceReferenceItem.model_validate(item) for item in (draft.evidence_references or [])
    ]
    claims = [GroundedClaim.model_validate(item) for item in (draft.claims or [])]
    proposal = (
        ResolutionProposalSchema.model_validate(draft.resolution_proposal)
        if draft.resolution_proposal
        else None
    )
    policy = DraftPolicyValidationResult.model_validate(
        draft.policy_validation
        or {
            "valid": False,
            "violations": ["Missing policy validation record."],
            "warnings": [],
            "requires_human_review": True,
            "requires_approval": True,
            "required_role": UserRole.SUPPORT_MANAGER.value,
            "initial_status": DraftStatus.NEEDS_REVIEW.value,
            "reasons": [],
        }
    )
    deliveries = [ResponseDeliveryAttemptRead.model_validate(d) for d in (draft.deliveries or [])]

    return ResponseDraftRead(
        id=draft.id,
        draft_id=draft.id,
        tenant_id=draft.tenant_id,
        case_id=draft.case_id,
        case_reference=ref,
        version=draft.version,
        status=draft.status,
        channel=draft.channel,
        detected_language=draft.detected_language,
        language=draft.language,
        intent_summary=draft.intent_summary,
        customer_sentiment=draft.customer_sentiment,
        response_type=draft.response_type,
        original_text=draft.original_text,
        response_text=draft.current_text,
        approved_text=draft.approved_text,
        evidence_references=evidence,
        claims=claims,
        resolution_proposal=proposal,
        policy_validation=policy,
        missing_information=list(draft.missing_information or []),
        safety_escalation=draft.safety_escalation,
        requires_human_review=draft.requires_human_review,
        requires_approval=draft.requires_approval,
        confidence=draft.confidence,
        stale=draft.stale,
        stale_reason=draft.stale_reason,
        approval_id=draft.approval_id,
        approval_status=approval_status,
        model_metadata=dict(draft.model_metadata or {}),
        created_by=draft.created_by,
        reviewed_by=draft.reviewed_by,
        reviewed_at=draft.reviewed_at,
        review_comment=draft.review_comment,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        deliveries=deliveries,
    )


def validate_draft_payload_for_case(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    payload: StructuredResponseDraftCreate,
) -> DraftPolicyValidationResult:
    """Dry-run policy validation for a proposed draft payload on a tenant case."""
    case = _resolve_case_in_tenant(session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id)
    latest_msg = _latest_non_duplicate_message(case)
    target_channel = payload.channel or (
        latest_msg.channel if latest_msg is not None else Channel.EMAIL
    )
    return validate_response_draft_policy(
        session,
        case=case,
        channel=target_channel,
        response_type=payload.response_type,
        response_text=payload.response_text,
        evidence_references=payload.evidence_references,
        claims=payload.claims,
        resolution_proposal=payload.resolution_proposal,
        safety_escalation=payload.safety_escalation,
        language=payload.language,
        based_on_last_message_id=latest_msg.id if latest_msg is not None else None,
    )


def create_response_draft(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    payload: StructuredResponseDraftCreate,
    created_by_username: str,
    created_by_user_id: UUID | None = None,
    actor_type: ActorType = ActorType.AGENT,
) -> ResponseDraftRead:
    """Persist a validated response draft, rejecting fabricated references with 422."""
    case = _resolve_case_in_tenant(
        session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id, lock_row=True
    )
    latest_msg = _latest_non_duplicate_message(case)
    target_channel = payload.channel or (
        latest_msg.channel if latest_msg is not None else Channel.EMAIL
    )

    validation = validate_response_draft_policy(
        session,
        case=case,
        channel=target_channel,
        response_type=payload.response_type,
        response_text=payload.response_text,
        evidence_references=payload.evidence_references,
        claims=payload.claims,
        resolution_proposal=payload.resolution_proposal,
        safety_escalation=payload.safety_escalation,
        language=payload.language,
        based_on_last_message_id=latest_msg.id if latest_msg is not None else None,
    )

    fabricated_violations = [
        v
        for v in validation.violations
        if "Fabricated or cross-case evidence reference" in v
        or "cites nonexistent or cross-case evidence reference" in v
    ]
    if fabricated_violations:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=actor_type,
            actor_id=created_by_username,
            action="DRAFT_REJECTED_FABRICATED_EVIDENCE",
            target_type="case",
            target_id=case.case_reference,
            details={"violations": fabricated_violations},
        )
        session.commit()
        raise DraftValidationError("; ".join(fabricated_violations))

    max_ver = session.scalar(
        select(func.coalesce(func.max(ResponseDraft.version), 0)).where(
            ResponseDraft.case_id == case.id
        )
    )
    next_version = int(max_ver or 0) + 1

    # Server remains authoritative over safety escalation / review / approval flags
    effective_safety = bool(
        payload.safety_escalation
        or case.priority == Priority.P0_CRITICAL
        or "p0_safety_incident_lock" in validation.reasons
    )
    effective_human_review = bool(payload.requires_human_review or validation.requires_human_review)
    effective_requires_approval = bool(validation.requires_approval)

    initial_status = validation.initial_status
    safe_model_meta = {
        str(k): v
        for k, v in (payload.model_metadata or {}).items()
        if str(k).lower() not in {"api_key", "token", "authorization", "system_prompt"}
    }

    draft = ResponseDraft(
        tenant_id=tenant_id,
        case_id=case.id,
        version=next_version,
        status=DraftStatus.GENERATED,
        channel=target_channel,
        detected_language=payload.detected_language
        or (latest_msg.language if latest_msg else None),
        language=payload.language.strip(),
        intent_summary=payload.intent_summary.strip(),
        customer_sentiment=payload.customer_sentiment,
        response_type=payload.response_type,
        original_text=payload.response_text.strip(),
        current_text=payload.response_text.strip(),
        approved_text=None,
        evidence_references=[item.model_dump(mode="json") for item in payload.evidence_references],
        claims=[c.model_dump(mode="json") for c in payload.claims],
        resolution_proposal=(
            payload.resolution_proposal.model_dump(mode="json")
            if payload.resolution_proposal is not None
            else None
        ),
        policy_validation=validation.model_dump(mode="json"),
        missing_information=list(payload.missing_information),
        safety_escalation=effective_safety,
        requires_human_review=effective_human_review,
        requires_approval=effective_requires_approval,
        confidence=float(payload.confidence),
        stale=False,
        based_on_last_message_id=latest_msg.id if latest_msg is not None else None,
        based_on_last_received_at=(
            latest_msg.received_at if latest_msg is not None else case.last_received_at
        ),
        based_on_latest_request=case.latest_customer_request,
        model_metadata=safe_model_meta,
        created_by=created_by_username,
        created_by_user_id=created_by_user_id,
    )
    session.add(draft)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise DraftConflictError("Concurrent draft version conflict; retry drafting.") from exc

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=actor_type,
        actor_id=created_by_username,
        action="DRAFT_GENERATED",
        target_type="response_draft",
        target_id=str(draft.id),
        details={
            "version": draft.version,
            "response_type": draft.response_type.value,
            "channel": draft.channel.value,
            "language": draft.language,
            "policy_valid": validation.valid,
            "requires_approval": effective_requires_approval,
        },
    )

    draft.status = initial_status
    if validation.valid and effective_requires_approval:
        action_type = _approval_action_type_for_draft(
            channel=target_channel,
            response_type=payload.response_type,
            resolution_proposal=payload.resolution_proposal,
        )
        approval = Approval(
            tenant_id=tenant_id,
            case_id=case.id,
            action_type=action_type,
            proposed_action={
                "draft_id": str(draft.id),
                "draft_version": draft.version,
                "channel": target_channel.value,
                "response_type": payload.response_type.value,
                "resolution_proposal": draft.resolution_proposal,
                "based_on_latest_request": case.latest_customer_request,
                "based_on_last_received_at": (
                    draft.based_on_last_received_at.isoformat()
                    if draft.based_on_last_received_at
                    else None
                ),
            },
            idempotency_key=f"draft-approval-{draft.id}",
            status=ApprovalStatus.PENDING,
            requested_by=created_by_username,
        )
        session.add(approval)
        session.flush()
        draft.approval_id = approval.id

        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=actor_type,
            actor_id=created_by_username,
            action="APPROVAL_REQUESTED",
            target_type="approval",
            target_id=str(approval.id),
            details={
                "action_type": action_type,
                "draft_id": str(draft.id),
                "requested_by_username": created_by_username,
                "requested_by_user_id": str(created_by_user_id) if created_by_user_id else None,
            },
        )

    session.commit()
    session.refresh(draft)
    return to_response_draft_read(session, draft, case_reference=case.case_reference)


def list_case_drafts(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
) -> list[ResponseDraftRead]:
    """List all response drafts for a tenant-scoped case (newest version first)."""
    case = _resolve_case_in_tenant(session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id)
    drafts = list(
        session.scalars(
            select(ResponseDraft)
            .options(joinedload(ResponseDraft.deliveries))
            .where(ResponseDraft.tenant_id == tenant_id, ResponseDraft.case_id == case.id)
            .order_by(ResponseDraft.version.desc(), ResponseDraft.created_at.desc())
        )
        .unique()
        .all()
    )
    return [to_response_draft_read(session, d, case_reference=case.case_reference) for d in drafts]


def get_case_draft(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    draft_id: UUID,
) -> ResponseDraftRead:
    """Fetch a single response draft verified against tenant and case boundaries."""
    case = _resolve_case_in_tenant(session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id)
    draft = session.scalar(
        select(ResponseDraft)
        .options(joinedload(ResponseDraft.deliveries))
        .where(ResponseDraft.id == draft_id)
    )
    if draft is None or draft.case_id != case.id:
        raise DraftNotFoundError("Response draft not found.")
    if draft.tenant_id != tenant_id:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id="responses.service",
            action="CROSS_TENANT_ACCESS_BLOCKED",
            target_type="response_draft",
            target_id=str(draft_id),
            details={"reason": "cross_tenant_draft_read"},
        )
        session.commit()
        raise DraftNotFoundError("Response draft not found.")
    return to_response_draft_read(session, draft, case_reference=case.case_reference)


def edit_response_draft(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    draft_id: UUID,
    response_text: str,
    language: str | None,
    edit_note: str | None,
    editor_username: str,
) -> ResponseDraftRead:
    """Edit draft text (preserving original_text), invalidate prior approval, and revalidate."""
    case = _resolve_case_in_tenant(
        session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id, lock_row=True
    )
    stmt = (
        select(ResponseDraft)
        .options(selectinload(ResponseDraft.deliveries))
        .where(ResponseDraft.id == draft_id)
    )
    if _supports_row_locks(session):
        stmt = stmt.with_for_update()
    draft = session.scalar(stmt)
    if draft is None or draft.case_id != case.id:
        raise DraftNotFoundError("Response draft not found.")
    if draft.tenant_id != tenant_id:
        raise DraftNotFoundError("Response draft not found.")

    if draft.status in {DraftStatus.SENT, DraftStatus.SUPERSEDED, DraftStatus.REJECTED}:
        raise DraftConflictError(
            f"Cannot edit a draft in status '{draft.status.value}'."
        )
    if draft.stale:
        raise DraftConflictError(
            draft.stale_reason or "Cannot edit a stale draft; generate a new draft instead."
        )

    had_prior_approval = draft.status in {DraftStatus.APPROVED, DraftStatus.READY_FOR_DELIVERY}
    draft.current_text = response_text.strip()
    if not draft.current_text:
        raise DraftValidationError("Edited response_text must not be empty.")
    if language is not None and language.strip():
        draft.language = language.strip()

    # Invalidate prior approval so edited text cannot bypass re-approval!
    draft.approved_text = None
    draft.reviewed_by = None
    draft.reviewed_at = None
    draft.review_comment = edit_note.strip() if edit_note else None
    if draft.approval_id is not None:
        linked_app = session.get(Approval, draft.approval_id)
        if linked_app is not None and linked_app.status in {
            ApprovalStatus.PENDING,
            ApprovalStatus.APPROVED,
        }:
            linked_app.status = ApprovalStatus.CANCELLED
            linked_app.reviewed_by = editor_username
            linked_app.reviewed_at = utc_now()
            linked_app.reviewer_comment = "Superseded because associated draft was edited."
        draft.approval_id = None

    draft.status = DraftStatus.EDITED
    validation = build_policy_result_for_draft(session, case=case, draft=draft)
    draft.policy_validation = validation.model_dump(mode="json")
    draft.requires_approval = bool(validation.requires_approval)

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=ActorType.HUMAN,
        actor_id=editor_username,
        action="DRAFT_EDITED",
        target_type="response_draft",
        target_id=str(draft.id),
        details={
            "version": draft.version,
            "invalidated_prior_approval": had_prior_approval,
            "policy_valid": validation.valid,
            "edit_note": edit_note,
        },
    )
    session.commit()
    session.refresh(draft)
    return to_response_draft_read(session, draft, case_reference=case.case_reference)


def submit_draft_for_approval(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    draft_id: UUID,
    actor_username: str,
    actor_user_id: UUID | None = None,
) -> ResponseDraftRead:
    """Move an EDITED or NEEDS_REVIEW draft into PENDING_APPROVAL if policy-valid."""
    case = _resolve_case_in_tenant(
        session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id, lock_row=True
    )
    stmt = (
        select(ResponseDraft)
        .options(selectinload(ResponseDraft.deliveries))
        .where(ResponseDraft.id == draft_id)
    )
    if _supports_row_locks(session):
        stmt = stmt.with_for_update()
    draft = session.scalar(stmt)
    if draft is None or draft.case_id != case.id or draft.tenant_id != tenant_id:
        raise DraftNotFoundError("Response draft not found.")

    if draft.stale or draft.status == DraftStatus.SUPERSEDED:
        raise DraftConflictError(draft.stale_reason or "Cannot submit a stale/superseded draft.")
    if draft.status not in {DraftStatus.EDITED, DraftStatus.NEEDS_REVIEW}:
        raise DraftConflictError(
            f"Draft status '{draft.status.value}' cannot be submitted for approval."
        )

    validation = build_policy_result_for_draft(session, case=case, draft=draft)
    draft.policy_validation = validation.model_dump(mode="json")
    if not validation.valid:
        raise DraftConflictError(
            "Cannot submit draft for approval while policy violations exist: "
            + "; ".join(validation.violations)
        )

    proposal = (
        ResolutionProposalSchema.model_validate(draft.resolution_proposal)
        if draft.resolution_proposal
        else None
    )
    action_type = _approval_action_type_for_draft(
        channel=draft.channel,
        response_type=draft.response_type,
        resolution_proposal=proposal,
    )
    approval = Approval(
        tenant_id=tenant_id,
        case_id=case.id,
        action_type=action_type,
        proposed_action={
            "draft_id": str(draft.id),
            "draft_version": draft.version,
            "channel": draft.channel.value,
            "response_type": draft.response_type.value,
            "resolution_proposal": draft.resolution_proposal,
            "based_on_latest_request": case.latest_customer_request,
        },
        idempotency_key=f"draft-approval-{draft.id}-{utc_now().timestamp()}",
        status=ApprovalStatus.PENDING,
        requested_by=actor_username,
    )
    session.add(approval)
    session.flush()

    draft.approval_id = approval.id
    draft.status = DraftStatus.PENDING_APPROVAL
    draft.created_by = actor_username
    draft.created_by_user_id = actor_user_id
    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=ActorType.HUMAN,
        actor_id=actor_username,
        action="APPROVAL_REQUESTED",
        target_type="approval",
        target_id=str(approval.id),
        details={
            "action_type": action_type,
            "draft_id": str(draft.id),
            "requested_by_username": actor_username,
            "requested_by_user_id": str(actor_user_id) if actor_user_id else None,
        },
    )
    session.commit()
    session.refresh(draft)
    return to_response_draft_read(session, draft, case_reference=case.case_reference)


def decide_response_draft(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    draft_id: UUID,
    decision: str,
    comment: str | None,
    actor_username: str,
    actor_user_id: UUID,
    actor_role: UserRole,
) -> ResponseDraftRead:
    """Approve or reject a non-stale, policy-valid draft with RBAC & separation of duties."""
    case = _resolve_case_in_tenant(
        session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id, lock_row=True
    )
    stmt = (
        select(ResponseDraft)
        .options(selectinload(ResponseDraft.deliveries))
        .where(ResponseDraft.id == draft_id)
    )
    if _supports_row_locks(session):
        stmt = stmt.with_for_update()
    draft = session.scalar(stmt)
    if draft is None or draft.case_id != case.id:
        raise DraftNotFoundError("Response draft not found.")
    if draft.tenant_id != tenant_id:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action="CROSS_TENANT_ACCESS_BLOCKED",
            target_type="response_draft",
            target_id=str(draft_id),
            details={"reason": "cross_tenant_draft_decision"},
        )
        session.commit()
        raise DraftNotFoundError("Response draft not found.")

    # Stale / intent-drift check under lock
    if draft.stale or draft.status == DraftStatus.SUPERSEDED:
        raise DraftConflictError(
            draft.stale_reason or "Draft is stale or superseded and cannot be approved/rejected."
        )

    latest_msg = _latest_non_duplicate_message(case)
    latest_msg_id = latest_msg.id if latest_msg is not None else None
    if draft.based_on_last_message_id != latest_msg_id:
        draft.stale = True
        draft.stale_reason = "Newer customer message arrived after draft was generated."
        draft.status = DraftStatus.SUPERSEDED
        if draft.approval_id is not None:
            app_obj = session.get(Approval, draft.approval_id)
            if app_obj is not None and app_obj.status == ApprovalStatus.PENDING:
                app_obj.status = ApprovalStatus.CANCELLED
                app_obj.reviewed_at = utc_now()
                app_obj.reviewer_comment = draft.stale_reason
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.SYSTEM,
            actor_id="responses.intent_guard",
            action="DRAFT_SUPERSEDED",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"reason": "newer_message_before_decision"},
        )
        session.commit()
        raise DraftConflictError(draft.stale_reason)

    if draft.status not in {
        DraftStatus.NEEDS_REVIEW,
        DraftStatus.PENDING_APPROVAL,
        DraftStatus.EDITED,
    }:
        raise DraftConflictError(
            f"Draft in status '{draft.status.value}' cannot receive a decision."
        )

    revalidation = build_policy_result_for_draft(session, case=case, draft=draft)
    draft.policy_validation = revalidation.model_dump(mode="json")

    if decision == "APPROVED" and not revalidation.valid:
        raise DraftConflictError(
            "Cannot approve draft with policy violations: "
            + "; ".join(revalidation.violations)
        )

    # Also enforce Stage 1 intent guard explicitly if draft has fulfillment proposal
    if decision == "APPROVED" and draft.resolution_proposal:
        action_val = draft.resolution_proposal.get("proposed_action")
        guard_action = (
            "ORDER_CANCELLATION"
            if action_val == ResolutionActionType.ORDER_CANCELLATION.value
            else ("REFUND_EXECUTION" if action_val == ResolutionActionType.REFUND.value else None)
        )
        if guard_action is not None:
            allowed, _, block_reason = evaluate_fulfillment_action_guard(
                case, guard_action, approval_created_at=draft.created_at
            )
            if not allowed:
                draft.stale = True
                draft.stale_reason = block_reason or "Customer intent changed after drafting."
                draft.status = DraftStatus.SUPERSEDED
                record_audit_event(
                    session,
                    tenant_id=tenant_id,
                    case_id=case.id,
                    actor_type=ActorType.SYSTEM,
                    actor_id="responses.intent_guard",
                    action="DRAFT_SUPERSEDED",
                    target_type="response_draft",
                    target_id=str(draft.id),
                    details={"reason": draft.stale_reason},
                )
                session.commit()
                raise DraftConflictError(draft.stale_reason)

    # RBAC & separation-of-duties checks
    must_be_approver = bool(revalidation.requires_approval or draft.requires_approval)
    if must_be_approver and actor_role not in APPROVER_ROLES:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action="DRAFT_UNAUTHORIZED_APPROVAL",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"reason": "role_insufficient", "actor_role": actor_role.value},
        )
        session.commit()
        raise DraftForbiddenError(
            f"Role '{actor_role.value}' is not authorized to decide approval-gated drafts."
        )

    if must_be_approver and (
        (draft.created_by_user_id is not None and draft.created_by_user_id == actor_user_id)
        or actor_username == draft.created_by
    ):
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action="DRAFT_UNAUTHORIZED_APPROVAL",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"reason": "self_approval_blocked"},
        )
        session.commit()
        raise DraftForbiddenError(
            "Separation of duties: draft creator/requester cannot self-approve this draft."
        )

    now = utc_now()
    if decision == "APPROVED":
        draft.status = DraftStatus.APPROVED
        draft.approved_text = draft.current_text
        audit_action = "DRAFT_APPROVED"
        app_status = ApprovalStatus.APPROVED
    else:
        draft.status = DraftStatus.REJECTED
        draft.approved_text = None
        audit_action = "DRAFT_REJECTED"
        app_status = ApprovalStatus.REJECTED

    draft.reviewed_by = actor_username
    draft.reviewed_at = now
    draft.review_comment = comment

    if draft.approval_id is not None:
        linked_app = session.get(Approval, draft.approval_id)
        if linked_app is not None and linked_app.status == ApprovalStatus.PENDING:
            linked_app.status = app_status
            linked_app.reviewed_by = actor_username
            linked_app.reviewed_at = now
            linked_app.reviewer_comment = comment

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=ActorType.HUMAN,
        actor_id=actor_username,
        action=audit_action,
        target_type="response_draft",
        target_id=str(draft.id),
        details={
            "version": draft.version,
            "decision": decision,
            "actor_role": actor_role.value,
            "comment": comment,
        },
    )
    session.commit()
    session.refresh(draft)
    return to_response_draft_read(session, draft, case_reference=case.case_reference)


def supersede_stale_response_drafts(
    session: Session,
    *,
    case: Case,
    reason: str,
    actor_id: str = "responses.intent_guard",
) -> list[UUID]:
    """Mark all open non-sent drafts SUPERSEDED + stale when new customer messages arrive."""
    open_drafts = list(
        session.scalars(
            select(ResponseDraft).where(
                ResponseDraft.tenant_id == case.tenant_id,
                ResponseDraft.case_id == case.id,
                ResponseDraft.status.in_(_OPEN_DRAFT_STATUSES),
            )
        ).all()
    )
    superseded_ids: list[UUID] = []
    for draft in open_drafts:
        draft.status = DraftStatus.SUPERSEDED
        draft.stale = True
        draft.stale_reason = reason
        draft.approved_text = None
        if draft.approval_id is not None:
            app_obj = session.get(Approval, draft.approval_id)
            if app_obj is not None and app_obj.status == ApprovalStatus.PENDING:
                app_obj.status = ApprovalStatus.CANCELLED
                app_obj.reviewed_at = utc_now()
                app_obj.reviewer_comment = reason
        record_audit_event(
            session,
            tenant_id=case.tenant_id,
            case_id=case.id,
            actor_type=ActorType.SYSTEM,
            actor_id=actor_id,
            action="DRAFT_SUPERSEDED",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"version": draft.version, "reason": reason},
        )
        superseded_ids.append(draft.id)
    return superseded_ids


def sync_draft_from_linked_approval(
    session: Session,
    *,
    approval: Approval,
    actor_username: str,
    comment: str | None,
) -> None:
    """Keep any ResponseDraft linked to an Approval synchronized when decided via /approvals."""
    draft = session.scalar(
        select(ResponseDraft).where(
            ResponseDraft.tenant_id == approval.tenant_id,
            ResponseDraft.approval_id == approval.id,
        )
    )
    if draft is None or draft.status in {DraftStatus.SENT, DraftStatus.SUPERSEDED}:
        return
    if approval.status == ApprovalStatus.APPROVED:
        draft.status = DraftStatus.APPROVED
        draft.approved_text = draft.current_text
        draft.reviewed_by = actor_username
        draft.reviewed_at = utc_now()
        draft.review_comment = comment
        record_audit_event(
            session,
            tenant_id=draft.tenant_id,
            case_id=draft.case_id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action="DRAFT_APPROVED",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"synced_from_approval_id": str(approval.id)},
        )
    elif approval.status in {ApprovalStatus.REJECTED, ApprovalStatus.CANCELLED}:
        draft.status = (
            DraftStatus.REJECTED
            if approval.status == ApprovalStatus.REJECTED
            else DraftStatus.SUPERSEDED
        )
        draft.approved_text = None
        draft.reviewed_by = actor_username
        draft.reviewed_at = utc_now()
        draft.review_comment = comment
        if approval.status == ApprovalStatus.CANCELLED:
            draft.stale = True
            draft.stale_reason = comment or "Linked approval was cancelled."
        record_audit_event(
            session,
            tenant_id=draft.tenant_id,
            case_id=draft.case_id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action=(
                "DRAFT_REJECTED"
                if approval.status == ApprovalStatus.REJECTED
                else "DRAFT_SUPERSEDED"
            ),
            target_type="response_draft",
            target_id=str(draft.id),
            details={"synced_from_approval_id": str(approval.id)},
        )
