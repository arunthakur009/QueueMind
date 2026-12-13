"""Web chat intake adapter supporting authenticated users and signed anonymous conversations."""

import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from queuemind.config import Settings
from queuemind.enums import Channel
from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import InboundChannelAdapter, NormalizedInboundMessage
from queuemind.intake.errors import IntakeAuthError, IntakeUnconfiguredError, IntakeValidationError
from queuemind.intake.security import (
    WebChatSessionClaims,
    issue_unverified_identity,
    issue_verified_identity,
    issue_webchat_token,
    resolve_active_tenant_by_slug,
    verify_webchat_token,
)
from queuemind.security.dependencies import AuthenticatedPrincipal


class WebChatSessionRequest(BaseModel):
    """Request to start or resume a signed web chat conversation."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str | None = Field(default=None, min_length=4, max_length=128)


class WebChatMessageRequest(BaseModel):
    """Bounded request payload for submitting a complaint message via web chat."""

    model_config = ConfigDict(extra="forbid")

    client_message_id: str = Field(min_length=4, max_length=128)
    sender_name: str = Field(default="Web Chat Visitor", min_length=1, max_length=120)
    message_text: str = Field(min_length=1, max_length=50000)
    language: str | None = Field(default=None, max_length=32)
    claimed_contact_email: str | None = Field(default=None, max_length=255)
    claimed_contact_phone: str | None = Field(default=None, max_length=50)
    order_reference: str | None = Field(default=None, max_length=64)
    attachments: list[dict[str, Any]] = Field(default_factory=list)


def _format_validation_error(exc: ValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", ()))
    msg = first.get("msg", "Invalid web chat payload.")
    return f"{loc}: {msg}" if loc else str(msg)


class WebChatIntakeAdapter(InboundChannelAdapter):
    """Adapter for first-party authenticated or signed-anonymous website chat intake."""

    channel = Channel.WEBSITE_CHAT
    provider_name = "webchat"

    def is_live_configured(self, settings: Settings) -> bool:
        if settings.env in {"production", "demo"}:
            return bool(
                settings.webchat_signing_secret
                and len(settings.webchat_signing_secret.strip()) >= 32
            )
        return True

    def create_session_token(
        self,
        session: Session,
        *,
        settings: Settings,
        req: WebChatSessionRequest,
        operator_principal: AuthenticatedPrincipal | None = None,
    ) -> tuple[str, int, str, str, Literal["anonymous", "authenticated"]]:
        """Issue a server-signed conversation token bound to a server-resolved tenant."""
        if not self.is_live_configured(settings):
            raise IntakeUnconfiguredError(
                "Web chat signing secret is not configured for this environment."
            )

        if operator_principal is not None:
            tenant_id = operator_principal.tenant_id
            tenant_slug = operator_principal.tenant_slug
            mode: Literal["anonymous", "authenticated"] = "authenticated"
            user_id = operator_principal.user_id
            conv_id = (
                req.conversation_id.strip() if req.conversation_id else f"wc-{uuid.uuid4().hex}"
            )
        else:
            if req.conversation_id is not None:
                raise IntakeValidationError(
                    "Anonymous web chat sessions cannot specify a client-supplied conversation_id."
                )
            tenant = resolve_active_tenant_by_slug(session, settings.webchat_default_tenant_slug)
            tenant_id = tenant.id
            tenant_slug = tenant.slug
            mode = "anonymous"
            user_id = None
            conv_id = f"wc-{uuid.uuid4().hex}"

        token, ttl = issue_webchat_token(
            settings=settings,
            tenant_id=tenant_id,
            tenant_slug=tenant_slug,
            conversation_id=conv_id,
            mode=mode,
            user_id=user_id,
        )
        return token, ttl, conv_id, str(tenant_id), mode

    def normalize_message(
        self,
        session: Session,
        *,
        settings: Settings,
        raw_body: bytes,
        chat_token: str | None,
        bearer_principal: AuthenticatedPrincipal | None = None,
    ) -> NormalizedInboundMessage:
        """Verify session context, validate bounded request, and produce canonical message."""
        if not self.is_live_configured(settings) and bearer_principal is None:
            raise IntakeUnconfiguredError(
                "Web chat signing secret is not configured for this environment."
            )

        claims: WebChatSessionClaims | None = None
        if chat_token:
            claims = verify_webchat_token(chat_token, settings=settings)

        if claims is None and bearer_principal is None:
            raise IntakeAuthError("Missing web chat conversation token or authenticated session.")

        try:
            raw_json = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise IntakeValidationError("Malformed JSON payload for web chat intake.") from exc
        if not isinstance(raw_json, dict):
            raise IntakeValidationError("Web chat payload must be a JSON object.")

        try:
            payload = WebChatMessageRequest.model_validate(raw_json)
        except ValidationError as exc:
            raise IntakeValidationError(_format_validation_error(exc)) from exc

        cleaned_text = payload.message_text.strip()
        if not cleaned_text:
            raise IntakeValidationError("message_text must not be blank.")
        if len(cleaned_text) > settings.webchat_max_message_chars:
            raise IntakeValidationError(
                "message_text exceeds maximum allowed length "
                f"({settings.webchat_max_message_chars} chars)."
            )

        validated_attachments = validate_and_normalize_attachments(
            payload.attachments, settings=settings
        )

        now = datetime.now(UTC)
        if bearer_principal is not None:
            if claims is not None and claims.tenant_id != bearer_principal.tenant_id:
                raise IntakeAuthError(
                    "Web chat session tenant does not match authenticated operator."
                )
            tenant_id = bearer_principal.tenant_id
            tenant_slug = bearer_principal.tenant_slug
            conv_id = claims.conversation_id if claims else f"auth-{bearer_principal.username}"
            identity_ctx = issue_verified_identity(
                tenant_id=tenant_id,
                tenant_slug=tenant_slug,
                channel=Channel.WEBSITE_CHAT,
                verification_method="authenticated_bearer_session",
                customer_email=None,
                user_id=bearer_principal.user_id,
            )
            sender_identifier = f"webchat-auth:{bearer_principal.user_id}"
            display_name = bearer_principal.display_name
        else:
            assert claims is not None
            tenant = resolve_active_tenant_by_slug(session, claims.tenant_slug)
            if tenant.id != claims.tenant_id:
                raise IntakeAuthError("Web chat session tenant mismatch.")
            conv_id = claims.conversation_id
            identity_ctx = issue_unverified_identity(
                tenant_id=tenant.id,
                tenant_slug=tenant.slug,
                channel=Channel.WEBSITE_CHAT,
                verification_method="signed_anonymous_webchat_token",
            )
            sender_identifier = f"webchat:{conv_id}"
            display_name = payload.sender_name.strip()

        ext_msg_id = f"wc:{conv_id}:{payload.client_message_id.strip()}"
        provider_meta: dict[str, Any] = {
            "conversation_id": conv_id,
            "session_mode": "authenticated" if bearer_principal is not None else claims.mode,  # type: ignore[union-attr]
        }
        if payload.order_reference and payload.order_reference.strip():
            provider_meta["order_reference"] = payload.order_reference.strip()
        # Any unauthenticated contact string is preserved ONLY as an unverified note, never merged!
        if payload.claimed_contact_email and payload.claimed_contact_email.strip():
            provider_meta["unverified_claimed_email"] = (
                payload.claimed_contact_email.strip().lower()
            )
        if payload.claimed_contact_phone and payload.claimed_contact_phone.strip():
            provider_meta["unverified_claimed_phone"] = payload.claimed_contact_phone.strip()

        return NormalizedInboundMessage(
            identity_context=identity_ctx,
            channel=Channel.WEBSITE_CHAT,
            provider_name=self.provider_name,
            external_event_id=ext_msg_id,
            external_message_id=ext_msg_id,
            conversation_id=conv_id,
            sender_identifier=sender_identifier,
            sender_display_name=display_name,
            message_text=cleaned_text,
            language=payload.language,
            provider_timestamp=now,
            received_at=now,
            attachments=validated_attachments,
            provider_metadata=provider_meta,
        )
