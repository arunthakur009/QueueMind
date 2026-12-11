"""SQLAlchemy 2.x ORM models for QueueMind."""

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
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from queuemind.db.base import Base, UTCDateTime, utc_now
from queuemind.enums import (
    ActorType,
    ApprovalStatus,
    CaseCategory,
    CaseStatus,
    Channel,
    Priority,
    RelationshipType,
)


def _enum_col(enum_cls: type) -> Enum:
    """Create a portable non-native Enum column compatible with SQLite and PostgreSQL."""
    return Enum(enum_cls, native_enum=False, length=50)


class Customer(Base):
    """A person or organisation submitting complaints."""

    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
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
            "channel", "external_identifier", name="uq_customer_identity_channel_ext"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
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
            "channel", "external_message_id", name="uq_complaint_channel_external_id"
        ),
        Index("ix_complaint_messages_channel_received_at", "channel", "received_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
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

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_reference: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True, index=True
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[CaseCategory] = mapped_column(_enum_col(CaseCategory), nullable=False)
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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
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

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(128), nullable=False)
    proposed_action: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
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
    """Immutable audit trail for important system and human actions."""

    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("cases.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    actor_type: Mapped[ActorType] = mapped_column(_enum_col(ActorType), nullable=False)
    actor_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    case: Mapped["Case | None"] = relationship(back_populates="audit_logs")
