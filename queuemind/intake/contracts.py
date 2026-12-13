"""Canonical normalization contract and abstract multi-channel adapter interface."""

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from queuemind.config import Settings
from queuemind.enums import Channel
from queuemind.intake.security import _TRUST_SEAL, TrustedIdentityContext
from queuemind.schemas.complaint import ComplaintMessageCreate

_FORBIDDEN_METADATA_KEYS = frozenset(
    {
        "identity_verified",
        "tenant_id",
        "tenant_slug",
        "customer_id",
        "customer_email",
        "customer_phone",
        "mock_company_record",
        "prior_closed_case_reference",
        "match_confidence",
        "verification_method",
    }
)


def _strip_forbidden_metadata(raw: Any) -> Any:
    if isinstance(raw, dict):
        cleaned: dict[str, Any] = {}
        for k, v in raw.items():
            if str(k).strip().lower() in _FORBIDDEN_METADATA_KEYS:
                continue
            cleaned[k] = _strip_forbidden_metadata(v)
        return cleaned
    if isinstance(raw, list):
        return [_strip_forbidden_metadata(item) for item in raw]
    return raw


class NormalizedInboundMessage(BaseModel):
    """Canonical multi-channel message handed from verified adapters to ingest_complaint_message."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    identity_context: TrustedIdentityContext
    channel: Channel
    provider_name: str = Field(min_length=1, max_length=64)
    external_event_id: str = Field(min_length=1, max_length=255)
    external_message_id: str = Field(min_length=1, max_length=255)
    conversation_id: str | None = Field(default=None, max_length=255)
    sender_identifier: str | None = Field(default=None, max_length=255)
    sender_display_name: str = Field(min_length=1, max_length=255)
    message_text: str = Field(min_length=1)
    language: str | None = Field(default=None, max_length=32)
    provider_timestamp: datetime
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    provider_metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("identity_context", mode="before")
    @classmethod
    def _validate_trusted_context(cls, value: Any) -> TrustedIdentityContext:
        if not isinstance(value, TrustedIdentityContext) or value._seal is not _TRUST_SEAL:
            raise ValueError(
                "identity_context must be a server-issued TrustedIdentityContext instance."
            )
        return value

    def to_complaint_create(
        self, *, expected_tenant_id: UUID | None = None
    ) -> ComplaintMessageCreate:
        """Convert safely into ComplaintMessageCreate without leaking untrusted trust flags."""
        if self.identity_context.channel != self.channel:
            raise ValueError("Identity context channel does not match normalized message channel.")
        if (
            expected_tenant_id is not None
            and self.identity_context.tenant_id != expected_tenant_id
        ):
            raise PermissionError(
                "TrustedIdentityContext tenant_id does not match target ingestion tenant."
            )

        namespaced_provider_meta = _strip_forbidden_metadata(self.provider_metadata)
        metadata: dict[str, Any] = {
            f"provider_{self.provider_name}": namespaced_provider_meta,
            "external_event_id": self.external_event_id,
            "provider_timestamp": self.provider_timestamp.astimezone(UTC).isoformat(),
            "identity_verified": self.identity_context.identity_verified,
            "verification_method": self.identity_context.verification_method,
        }
        if self.conversation_id:
            metadata["conversation_id"] = self.conversation_id

        # Populate verified contact matching keys ONLY from server-verified identity_context
        if self.identity_context.identity_verified:
            if self.identity_context.authenticated_customer_email:
                metadata["customer_email"] = self.identity_context.authenticated_customer_email
            if self.identity_context.authenticated_customer_phone:
                metadata["customer_phone"] = self.identity_context.authenticated_customer_phone

        return ComplaintMessageCreate(
            channel=self.channel,
            external_message_id=self.external_message_id,
            customer_id=None,
            sender_name=self.sender_display_name.strip()[:255] or "Customer",
            sender_identifier=(
                self.sender_identifier.strip()[:255] if self.sender_identifier else None
            ),
            raw_text=self.message_text,
            language=self.language,
            received_at=self.received_at,
            metadata=metadata,
            attachments=list(self.attachments),
        )


class InboundChannelAdapter(ABC):
    """Abstract contract for authenticating and normalizing provider webhook payloads."""

    channel: Channel
    provider_name: str

    @abstractmethod
    def is_live_configured(self, settings: Settings) -> bool:
        """Return True only when required live cryptographic secrets/mappings are configured."""

    def status_summary(self, settings: Settings) -> dict[str, Any]:
        """Return safe configuration status summary without exposing secrets."""
        configured = self.is_live_configured(settings)
        return {
            "channel": self.channel.value,
            "provider_name": self.provider_name,
            "configured": configured,
            "status": "operational" if configured else "unconfigured",
        }
