"""SQLAlchemy 2.x ORM models for QueueMind (multi-tenant & production hardened)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from queuemind.db.base import DEFAULT_TENANT_ID, Base, UTCDateTime, utc_now
from queuemind.enums import (
    ActorType,
    ApprovalStatus,
    CaseCategory,
    CaseStatus,
    Channel,
    CustomerSentiment,
    DeliveryStatus,
    DraftStatus,
    ExternalActionStatus,
    InboundEventStatus,
    Priority,
    RelationshipType,
    ResponseType,
    UserRole,
)


def _enum_col(enum_cls: type) -> Enum:
    """Create a portable non-native Enum column compatible with SQLite and PostgreSQL."""
    return Enum(enum_cls, native_enum=False, length=50)


class Tenant(Base):
    """An organization/tenant boundary owning isolated complaint data."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class User(Base):
    """An authenticated operator or service account scoped to a Tenant."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "username", name="uq_users_tenant_username"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    username: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(_enum_col(UserRole), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class Customer(Base):
    """A person or organisation submitting complaints."""

    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    identities: Mapped[list["CustomerIdentity"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )
    messages: Mapped[list["ComplaintMessage"]] = relationship(back_populates="customer")
    cases: Mapped[list["Case"]] = relationship(back_populates="customer")


class CustomerIdentity(Base):
    """A channel-specific identity handle linked to a Customer."""

    __tablename__ = "customer_identities"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "channel",
            "external_identifier",
            name="uq_customer_identity_channel_ext",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel: Mapped[Channel] = mapped_column(_enum_col(Channel), nullable=False)
    external_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    customer: Mapped["Customer"] = relationship(back_populates="identities")


class ComplaintMessage(Base):
    """An individual inbound complaint message preserved verbatim."""

    __tablename__ = "complaint_messages"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "channel",
            "external_message_id",
            name="uq_complaint_channel_external_id",
        ),
        Index("ix_complaint_messages_channel_received_at", "channel", "received_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    channel: Mapped[Channel] = mapped_column(_enum_col(Channel), nullable=False, index=True)
    external_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    sender_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sender_identifier: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSON, nullable=False, default=dict
    )
    attachments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    customer: Mapped["Customer | None"] = relationship(back_populates="messages")
    case_links: Mapped[list["CaseMessage"]] = relationship(
        back_populates="message", cascade="all, delete-orphan"
    )


class Case(Base):
    """A consolidated support issue that can contain multiple complaint messages."""

    __tablename__ = "cases"
    __table_args__ = (
        UniqueConstraint("tenant_id", "case_reference", name="uq_cases_tenant_case_reference"),
        Index("ix_cases_tenant_priority_status", "tenant_id", "priority", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_reference: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[CaseCategory] = mapped_column(
        _enum_col(CaseCategory), nullable=False, index=True
    )
    status: Mapped[CaseStatus] = mapped_column(
        _enum_col(CaseStatus), nullable=False, default=CaseStatus.NEW, index=True
    )
    priority: Mapped[Priority] = mapped_column(
        _enum_col(Priority), nullable=False, default=Priority.UNCLASSIFIED, index=True
    )
    assigned_team: Mapped[str | None] = mapped_column(String(128), nullable=True)
    assigned_agent: Mapped[str | None] = mapped_column(String(128), nullable=True)
    product_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    order_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latest_customer_request: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    last_received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    customer: Mapped["Customer | None"] = relationship(back_populates="cases")
    case_messages: Mapped[list["CaseMessage"]] = relationship(
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="CaseMessage.linked_at",
    )
    risk_assessments: Mapped[list["RiskAssessment"]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )
    approvals: Mapped[list["Approval"]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="case")
    response_drafts: Mapped[list["ResponseDraft"]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )


class CaseMessage(Base):
    """Association table linking consolidated cases to complaint messages."""

    __tablename__ = "case_messages"

    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        primary_key=True,
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("complaint_messages.id", ondelete="CASCADE"),
        primary_key=True,
    )
    linked_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    relationship_type: Mapped[RelationshipType] = mapped_column(
        _enum_col(RelationshipType), nullable=False, default=RelationshipType.PRIMARY
    )

    case: Mapped["Case"] = relationship(back_populates="case_messages")
    message: Mapped["ComplaintMessage"] = relationship(back_populates="case_links")


class RiskAssessment(Base):
    """Structured risk assessment storage contract for a case."""

    __tablename__ = "risk_assessments"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    priority: Mapped[Priority] = mapped_column(_enum_col(Priority), nullable=False, index=True)
    risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    missing_information: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    assessed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    case: Mapped["Case"] = relationship(back_populates="risk_assessments")


class Approval(Base):
    """Human-in-the-loop approval record for a proposed case action."""

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_approvals_tenant_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(128), nullable=False)
    proposed_action: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[ApprovalStatus] = mapped_column(
        _enum_col(ApprovalStatus), nullable=False, default=ApprovalStatus.PENDING, index=True
    )
    requested_by: Mapped[str] = mapped_column(String(128), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewer_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    case: Mapped["Case"] = relationship(back_populates="approvals")


class AuditLog(Base):
    """Tamper-evident, append-only audit trail for system and human actions."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_seq", "tenant_id", "sequence_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    actor_type: Mapped[ActorType] = mapped_column(_enum_col(ActorType), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    sequence_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    record_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, index=True
    )

    case: Mapped["Case | None"] = relationship(back_populates="audit_logs")


class ExternalActionExecution(Base):
    """Tracks external side-effect executions strictly gated behind an APPROVED Approval."""

    __tablename__ = "external_action_executions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_external_exec_tenant_idempotency"
        ),
        UniqueConstraint("approval_id", name="uq_external_exec_one_per_approval"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approvals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    adapter_name: Mapped[str] = mapped_column(String(64), nullable=False)
    action_type: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[ExternalActionStatus] = mapped_column(
        _enum_col(ExternalActionStatus), nullable=False, index=True
    )
    initiated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class InboundWebhookEvent(Base):
    """Durable database inbox ledger tracking multi-channel webhook/intake receipts."""

    __tablename__ = "inbound_webhook_events"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "channel",
            "external_event_id",
            name="uq_inbound_webhook_tenant_channel_event",
        ),
        Index(
            "ix_inbound_webhook_tenant_status_created",
            "tenant_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    channel: Mapped[Channel] = mapped_column(_enum_col(Channel), nullable=False, index=True)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    external_event_id: Mapped[str] = mapped_column(String(255), nullable=False)
    conversation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[InboundEventStatus] = mapped_column(
        _enum_col(InboundEventStatus),
        nullable=False,
        default=InboundEventStatus.RECEIVED,
        index=True,
    )
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    signature_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    complaint_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("complaint_messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)


class ResponseDraft(Base):
    """Persistent, policy-validated, approval-controlled customer response draft."""

    __tablename__ = "response_drafts"
    __table_args__ = (
        UniqueConstraint("case_id", "version", name="uq_response_drafts_case_version"),
        Index(
            "ix_response_drafts_tenant_case_status",
            "tenant_id",
            "case_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[DraftStatus] = mapped_column(
        _enum_col(DraftStatus),
        nullable=False,
        default=DraftStatus.GENERATED,
        index=True,
    )
    channel: Mapped[Channel] = mapped_column(_enum_col(Channel), nullable=False)
    detected_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language: Mapped[str] = mapped_column(String(32), nullable=False, default="en")
    intent_summary: Mapped[str] = mapped_column(Text, nullable=False)
    customer_sentiment: Mapped[CustomerSentiment] = mapped_column(
        _enum_col(CustomerSentiment),
        nullable=False,
        default=CustomerSentiment.CONCERNED,
    )
    response_type: Mapped[ResponseType] = mapped_column(
        _enum_col(ResponseType),
        nullable=False,
        index=True,
    )
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    current_text: Mapped[str] = mapped_column(Text, nullable=False)
    approved_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_references: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    claims: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    resolution_proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    policy_validation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    missing_information: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    safety_escalation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stale: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    based_on_last_message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    based_on_last_received_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    based_on_latest_request: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    model_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reviewed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    case: Mapped["Case"] = relationship(back_populates="response_drafts")
    deliveries: Mapped[list["ResponseDeliveryAttempt"]] = relationship(
        back_populates="draft",
        cascade="all, delete-orphan",
        order_by="ResponseDeliveryAttempt.created_at",
    )


class ResponseDeliveryAttempt(Base):
    """Idempotent delivery attempt log for approved response drafts."""

    __tablename__ = "response_delivery_attempts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_response_delivery_tenant_idempotency",
        ),
        Index(
            "ix_response_delivery_draft_created",
            "draft_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        default=DEFAULT_TENANT_ID,
        index=True,
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    draft_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("response_drafts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    channel: Mapped[Channel] = mapped_column(_enum_col(Channel), nullable=False)
    adapter_name: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[DeliveryStatus] = mapped_column(
        _enum_col(DeliveryStatus),
        nullable=False,
        index=True,
    )
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    initiated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    delivered_text: Mapped[str] = mapped_column(Text, nullable=False)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    response_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    external_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    draft: Mapped["ResponseDraft"] = relationship(back_populates="deliveries")
