"""Pydantic v2 schemas for Customer and CustomerIdentity."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import Channel


class CustomerIdentityCreate(BaseModel):
    """Input schema for linking a channel identity to a customer."""

    customer_id: UUID
    channel: Channel
    external_identifier: str = Field(min_length=1, max_length=255)
    verified: bool = False


class CustomerIdentityRead(BaseModel):
    """Read schema for CustomerIdentity."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    channel: Channel
    external_identifier: str
    verified: bool
    created_at: datetime


class CustomerCreate(BaseModel):
    """Input schema for creating a Customer."""

    display_name: str = Field(min_length=1, max_length=255)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=50)


class CustomerRead(BaseModel):
    """Read schema for Customer."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    email: str | None
    phone: str | None
    created_at: datetime
    updated_at: datetime
    identities: list[CustomerIdentityRead] = Field(default_factory=list)
