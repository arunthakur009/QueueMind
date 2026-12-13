"""Mock-safe outbound response delivery adapter boundary & idempotent dispatcher."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from queuemind.audit import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import (
    CaseMessage,
    ResponseDeliveryAttempt,
    ResponseDraft,
)
from queuemind.enums import (
    ActorType,
    CaseStatus,
    Channel,
    DeliveryStatus,
    DraftStatus,
    Priority,
    RelationshipType,
    UserRole,
)
from queuemind.intelligence.constants import PUBLIC_CHANNELS
from queuemind.responses.service import (
    APPROVER_ROLES,
    DraftConflictError,
    DraftForbiddenError,
    DraftNotFoundError,
    DraftValidationError,
    _resolve_case_in_tenant,
    build_policy_result_for_draft,
)
from queuemind.schemas.responses import ResponseDeliveryAttemptRead


class OutboundDeliveryRequest(BaseModel):
    """Validated outbound dispatch request for an approved, current response draft."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    case_id: UUID
    draft_id: UUID
    channel: Channel
    recipient_identifier: str | None = None
    message_text: str = Field(min_length=1, max_length=20000)
    idempotency_key: str = Field(min_length=1, max_length=128)
    initiated_by: str = Field(min_length=1, max_length=128)
    timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)


class OutboundDeliveryResult(BaseModel):
    """Structured delivery adapter result explicitly marking mock simulations."""

    model_config = ConfigDict(extra="forbid")

    adapter_name: str
    channel: Channel
    succeeded: bool
    is_simulated: bool = True
    external_reference: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    delivered_at: datetime


class ResponseDeliveryAdapter(ABC):
    """Channel-scoped outbound delivery interface (no direct live sends in Stage 3)."""

    adapter_name: str
    channel: Channel

    @abstractmethod
    def validate_request(self, request: OutboundDeliveryRequest) -> None:
        """Validate channel constraints before simulated or live dispatch."""

    @abstractmethod
    def deliver(self, request: OutboundDeliveryRequest) -> OutboundDeliveryResult:
        """Simulate (or execute when explicitly enabled) message delivery."""


class _MockChannelDeliveryMixin:
    """Shared deterministic non-sending simulator for all four supported channels."""

    def __init__(
        self,
        *,
        fail_with: str | None = None,
        hook: Callable[[OutboundDeliveryRequest], None] | None = None,
    ) -> None:
        self.fail_with = fail_with
        self.hook = hook
        self.recorded_calls: list[OutboundDeliveryRequest] = []

    def _simulate(
        self, adapter_name: str, channel: Channel, req: OutboundDeliveryRequest
    ) -> OutboundDeliveryResult:
        if self.hook is not None:
            self.hook(req)
        if self.fail_with:
            return OutboundDeliveryResult(
                adapter_name=adapter_name,
                channel=channel,
                succeeded=False,
                is_simulated=True,
                external_reference=None,
                payload={
                    "simulated": True,
                    "real_message_sent": False,
                    "channel": channel.value,
                    "idempotency_key": req.idempotency_key,
                },
                error_message=self.fail_with,
                delivered_at=utc_now(),
            )
        self.recorded_calls.append(req)
        return OutboundDeliveryResult(
            adapter_name=adapter_name,
            channel=channel,
            succeeded=True,
            is_simulated=True,
            external_reference=f"SIM-{channel.value.upper()}-{str(req.draft_id)[:8]}",
            payload={
                "simulated": True,
                "real_message_sent": False,
                "channel": channel.value,
                "recipient_identifier": req.recipient_identifier,
                "idempotency_key": req.idempotency_key,
                "notice": "Simulated delivery only — no external customer message was transmitted.",
            },
            delivered_at=utc_now(),
        )


class MockEmailDeliveryAdapter(_MockChannelDeliveryMixin, ResponseDeliveryAdapter):
    adapter_name = "mock_email_delivery"
    channel = Channel.EMAIL

    def validate_request(self, request: OutboundDeliveryRequest) -> None:
        if not request.message_text.strip():
            raise DraftValidationError("Email draft text cannot be empty.")

    def deliver(self, request: OutboundDeliveryRequest) -> OutboundDeliveryResult:
        self.validate_request(request)
        return self._simulate(self.adapter_name, self.channel, request)


class MockWebChatDeliveryAdapter(_MockChannelDeliveryMixin, ResponseDeliveryAdapter):
    adapter_name = "mock_webchat_delivery"
    channel = Channel.WEBSITE_CHAT

    def validate_request(self, request: OutboundDeliveryRequest) -> None:
        if not request.message_text.strip():
            raise DraftValidationError("Web chat draft text cannot be empty.")

    def deliver(self, request: OutboundDeliveryRequest) -> OutboundDeliveryResult:
        self.validate_request(request)
        return self._simulate(self.adapter_name, self.channel, request)


class MockInstagramDeliveryAdapter(_MockChannelDeliveryMixin, ResponseDeliveryAdapter):
    adapter_name = "mock_instagram_delivery"
    channel = Channel.INSTAGRAM

    def validate_request(self, request: OutboundDeliveryRequest) -> None:
        if len(request.message_text.strip()) > 1000:
            raise DraftValidationError("Instagram reply exceeds 1000 characters.")

    def deliver(self, request: OutboundDeliveryRequest) -> OutboundDeliveryResult:
        self.validate_request(request)
        return self._simulate(self.adapter_name, self.channel, request)


class MockXDeliveryAdapter(_MockChannelDeliveryMixin, ResponseDeliveryAdapter):
    adapter_name = "mock_x_delivery"
    channel = Channel.X

    def validate_request(self, request: OutboundDeliveryRequest) -> None:
        if len(request.message_text.strip()) > 1000:
            raise DraftValidationError("X DM/reply exceeds 1000 characters.")

    def deliver(self, request: OutboundDeliveryRequest) -> OutboundDeliveryResult:
        self.validate_request(request)
        return self._simulate(self.adapter_name, self.channel, request)


def build_default_delivery_registry() -> dict[Channel, ResponseDeliveryAdapter]:
    """Return mock-only channel adapters ensuring no uncontrolled live sends occur."""
    return {
        Channel.EMAIL: MockEmailDeliveryAdapter(),
        Channel.WEBSITE_CHAT: MockWebChatDeliveryAdapter(),
        Channel.INSTAGRAM: MockInstagramDeliveryAdapter(),
        Channel.X: MockXDeliveryAdapter(),
    }


def _supports_row_locks(session: Session) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name != "sqlite"


def deliver_response_draft(
    session: Session,
    *,
    tenant_id: UUID,
    case_ref_or_id: str,
    draft_id: UUID,
    actor_username: str,
    actor_role: UserRole,
    idempotency_key: str,
    timeout_seconds: float = 5.0,
    delivery_registry: Mapping[Channel, ResponseDeliveryAdapter] | None = None,
) -> ResponseDeliveryAttemptRead:
    """Simulate (and persist) delivery strictly from an approved, unchanged, non-stale draft."""
    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise DraftValidationError("Idempotency-Key header must not be empty.")
    if len(cleaned_key) > 128:
        raise DraftValidationError("Idempotency-Key exceeds 128 characters.")

    case = _resolve_case_in_tenant(session, tenant_id=tenant_id, case_ref_or_id=case_ref_or_id)

    draft_stmt = select(ResponseDraft).where(ResponseDraft.id == draft_id)
    if _supports_row_locks(session):
        draft_stmt = draft_stmt.with_for_update()
    draft = session.scalar(draft_stmt)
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
            details={"reason": "cross_tenant_draft_delivery"},
        )
        session.commit()
        raise DraftNotFoundError("Response draft not found.")

    # Idempotent replay check per tenant + idempotency_key
    existing_attempt = session.scalar(
        select(ResponseDeliveryAttempt).where(
            ResponseDeliveryAttempt.tenant_id == tenant_id,
            ResponseDeliveryAttempt.idempotency_key == cleaned_key,
        )
    )
    if existing_attempt is not None:
        if existing_attempt.draft_id != draft.id:
            raise DraftConflictError(
                "Idempotency-Key was already used for a different response draft."
            )
        out = ResponseDeliveryAttemptRead.model_validate(existing_attempt)
        out.deduplicated = True
        return out

    # RBAC check for sensitive / public / P0-P1 deliveries
    sensitive_delivery = (
        draft.requires_approval
        or draft.channel in PUBLIC_CHANNELS
        or case.priority in {Priority.P0_CRITICAL, Priority.P1_HIGH}
        or case.status == CaseStatus.ESCALATED
    )
    if sensitive_delivery and actor_role not in APPROVER_ROLES:
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.HUMAN,
            actor_id=actor_username,
            action="DRAFT_DELIVERY_FORBIDDEN",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"actor_role": actor_role.value, "channel": draft.channel.value},
        )
        session.commit()
        raise DraftForbiddenError(
            "Delivering high-severity, public-social, or approval-gated drafts requires "
            "support_manager, ops_lead, or admin role."
        )

    if draft.status == DraftStatus.SENT:
        raise DraftConflictError("Response draft has already been marked SENT.")
    if draft.status == DraftStatus.SUPERSEDED or draft.stale:
        raise DraftConflictError(
            draft.stale_reason or "Cannot deliver a stale or superseded draft."
        )
    if draft.status not in {
        DraftStatus.APPROVED,
        DraftStatus.READY_FOR_DELIVERY,
        DraftStatus.DELIVERY_FAILED,
    }:
        raise DraftConflictError(
            f"Draft status '{draft.status.value}' is not approved for delivery."
        )
    if draft.approved_text is None or draft.current_text != draft.approved_text:
        raise DraftConflictError(
            "Draft text changed since last approval; revalidation and fresh approval required."
        )

    # Re-verify customer messages / policy right before dispatch
    latest_non_dup = [
        link.message
        for link in sorted(
            session.scalars(
                select(CaseMessage)
                .options(joinedload(CaseMessage.message))
                .where(CaseMessage.case_id == case.id)
            ).all(),
            key=lambda item: (item.message.received_at, item.linked_at, str(item.message.id)),
        )
        if link.relationship_type != RelationshipType.DUPLICATE
    ]
    latest_msg_id = latest_non_dup[-1].id if latest_non_dup else None
    if draft.based_on_last_message_id != latest_msg_id:
        draft.stale = True
        draft.stale_reason = "Newer customer message arrived after draft was prepared."
        draft.status = DraftStatus.SUPERSEDED
        draft.approved_text = None
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=case.id,
            actor_type=ActorType.SYSTEM,
            actor_id="responses.delivery_guard",
            action="DRAFT_SUPERSEDED",
            target_type="response_draft",
            target_id=str(draft.id),
            details={"reason": "newer_message_before_delivery"},
        )
        session.commit()
        raise DraftConflictError(draft.stale_reason)

    revalidation = build_policy_result_for_draft(session, case=case, draft=draft)
    draft.policy_validation = revalidation.model_dump(mode="json")
    if not revalidation.valid:
        draft.status = DraftStatus.NEEDS_REVIEW
        draft.approved_text = None
        session.commit()
        raise DraftConflictError(
            "Draft no longer satisfies current case policy rules: "
            + "; ".join(revalidation.violations)
        )

    registry = (
        delivery_registry if delivery_registry is not None else build_default_delivery_registry()
    )
    adapter = registry.get(draft.channel)
    if adapter is None:
        raise DraftValidationError(
            f"No delivery adapter registered for channel '{draft.channel.value}'."
        )

    recipient_identifier = latest_non_dup[-1].sender_identifier if latest_non_dup else None
    req = OutboundDeliveryRequest(
        tenant_id=tenant_id,
        case_id=case.id,
        draft_id=draft.id,
        channel=draft.channel,
        recipient_identifier=recipient_identifier,
        message_text=draft.approved_text,
        idempotency_key=cleaned_key,
        initiated_by=actor_username,
        timeout_seconds=timeout_seconds,
    )
    adapter.validate_request(req)

    attempt = ResponseDeliveryAttempt(
        tenant_id=tenant_id,
        case_id=case.id,
        draft_id=draft.id,
        channel=draft.channel,
        adapter_name=adapter.adapter_name,
        idempotency_key=cleaned_key,
        status=DeliveryStatus.DELIVERY_INITIATED,
        is_simulated=True,
        initiated_by=actor_username,
        delivered_text=draft.approved_text,
        request_payload=req.model_dump(mode="json"),
        response_payload={},
    )
    session.add(attempt)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raced = session.scalar(
            select(ResponseDeliveryAttempt).where(
                ResponseDeliveryAttempt.tenant_id == tenant_id,
                ResponseDeliveryAttempt.idempotency_key == cleaned_key,
            )
        )
        if raced is not None and raced.draft_id == draft.id:
            out = ResponseDeliveryAttemptRead.model_validate(raced)
            out.deduplicated = True
            return out
        raise DraftConflictError("Concurrent duplicate delivery detected.") from exc

    draft.status = DraftStatus.READY_FOR_DELIVERY
    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=ActorType.HUMAN,
        actor_id=actor_username,
        action="DRAFT_DELIVERY_INITIATED",
        target_type="response_delivery_attempt",
        target_id=str(attempt.id),
        details={
            "draft_id": str(draft.id),
            "channel": draft.channel.value,
            "adapter": adapter.adapter_name,
            "simulated": True,
        },
    )

    result = adapter.deliver(req)
    attempt.is_simulated = result.is_simulated
    attempt.completed_at = result.delivered_at
    attempt.response_payload = result.payload
    attempt.external_reference = result.external_reference
    attempt.error_message = result.error_message

    if result.succeeded:
        attempt.status = DeliveryStatus.DELIVERY_SUCCEEDED
        draft.status = DraftStatus.SENT
        audit_action = "DRAFT_DELIVERED_SIMULATED" if result.is_simulated else "DRAFT_DELIVERED"
    else:
        attempt.status = DeliveryStatus.DELIVERY_FAILED
        draft.status = DraftStatus.DELIVERY_FAILED
        audit_action = "DRAFT_DELIVERY_FAILED"

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=case.id,
        actor_type=ActorType.SYSTEM,
        actor_id=adapter.adapter_name,
        action=audit_action,
        target_type="response_delivery_attempt",
        target_id=str(attempt.id),
        details={
            "draft_id": str(draft.id),
            "status": attempt.status.value,
            "simulated": result.is_simulated,
            "external_reference": result.external_reference,
            "error_message": result.error_message,
        },
    )
    session.commit()
    session.refresh(attempt)
    return ResponseDeliveryAttemptRead.model_validate(attempt)
