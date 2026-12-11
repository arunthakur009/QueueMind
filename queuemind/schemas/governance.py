"""Pydantic v2 schemas for Approval and AuditLog."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import ActorType, ApprovalStatus


class ApprovalCreate(BaseModel):
    """Input schema for creating an Approval request."""

    case_id: UUID
    action_type: str = Field(min_length=1, max_length=128)
    proposed_action: dict[str, Any] = Field(default_factory=dict)
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_by: str = Field(min_length=1, max_length=128)
    reviewed_by: str | None = Field(default=None, max_length=128)
    reviewer_comment: str | None = None
    reviewed_at: datetime | None = None


class ApprovalRead(BaseModel):
    """Read schema for Approval."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    case_id: UUID
    action_type: str
    proposed_action: dict[str, Any]
    status: ApprovalStatus
    requested_by: str
    reviewed_by: str | None
    reviewer_comment: str | None
    created_at: datetime
    reviewed_at: datetime | None


class AuditLogCreate(BaseModel):
    """Input schema for recording an AuditLog entry."""

    case_id: UUID | None = None
    actor_type: ActorType
    actor_id: str | None = Field(default=None, max_length=128)
    action: str = Field(min_length=1, max_length=128)
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogRead(BaseModel):
    """Read schema for AuditLog."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    case_id: UUID | None
    actor_type: ActorType
    actor_id: str | None
    action: str
    details: dict[str, Any]
    created_at: datetime
