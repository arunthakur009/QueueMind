"""Pydantic v2 schemas for ComplaintMessage."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from queuemind.enums import Channel


class ComplaintMessageCreate(BaseModel):
    """Input schema for storing an inbound complaint message."""

    channel: Channel
    external_message_id: str | None = Field(default=None, max_length=255)
    customer_id: UUID | None = None
    sender_name: str = Field(min_length=1, max_length=255)
    sender_identifier: str | None = Field(default=None, max_length=255)
    raw_text: str = Field(min_length=1)
    language: str | None = Field(default=None, max_length=32)
    received_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)
    attachments: list[dict[str, Any]] = Field(default_factory=list)


class ComplaintMessageRead(BaseModel):
    """Read schema for ComplaintMessage."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: UUID
    channel: Channel
    external_message_id: str | None
    customer_id: UUID | None
    sender_name: str
    sender_identifier: str | None
    raw_text: str
    language: str | None
    received_at: datetime
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("metadata_", "metadata"),
    )
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
