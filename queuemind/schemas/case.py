"""Pydantic v2 schemas for Case and CaseMessage."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import CaseCategory, CaseStatus, Priority, RelationshipType


class CaseMessageLink(BaseModel):
    """Schema for linking a complaint message to a case."""

    model_config = ConfigDict(from_attributes=True)

    case_id: UUID
    message_id: UUID
    linked_at: datetime
    relationship_type: RelationshipType = RelationshipType.PRIMARY


class CaseCreate(BaseModel):
    """Input schema for creating a consolidated Case."""

    case_reference: str = Field(min_length=1, max_length=64)
    customer_id: UUID | None = None
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1)
    category: CaseCategory
    status: CaseStatus = CaseStatus.NEW
    priority: Priority = Priority.UNCLASSIFIED
    assigned_team: str | None = Field(default=None, max_length=128)
    assigned_agent: str | None = Field(default=None, max_length=128)
    product_name: str | None = Field(default=None, max_length=255)
    order_reference: str | None = Field(default=None, max_length=128)
    latest_customer_request: str | None = None
    first_received_at: datetime
    last_received_at: datetime
    resolved_at: datetime | None = None


class CaseRead(BaseModel):
    """Read schema for Case."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    case_reference: str
    customer_id: UUID | None
    title: str
    description: str
    category: CaseCategory
    status: CaseStatus
    priority: Priority
    assigned_team: str | None
    assigned_agent: str | None
    product_name: str | None
    order_reference: str | None
    latest_customer_request: str | None
    first_received_at: datetime
    last_received_at: datetime
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    case_messages: list[CaseMessageLink] = Field(default_factory=list)
