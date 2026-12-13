"""Provider-neutral inbound email webhook adapter with strict DMARC/domain-alignment policy."""

import json
import re
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from queuemind.config import Settings
from queuemind.enums import Channel
from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import InboundChannelAdapter, NormalizedInboundMessage
from queuemind.intake.errors import IntakeValidationError
from queuemind.intake.security import (
    issue_unverified_identity,
    issue_verified_identity,
    resolve_tenant_from_account_map,
    verify_hmac_sha256_hex_signature,
)

_BASIC_EMAIL_RE = re.compile(r"^[^@\s,;<>()]+@[^@\s,;<>()]+\.[^@\s,;<>()]+$")
_EMAIL_IN_DISPLAY_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


class EmailAuthResults(BaseModel):
    """Email authentication checks reported by a signed trusted mail relay."""

    model_config = ConfigDict(extra="forbid")

    spf: Literal["pass", "fail", "softfail", "neutral", "none"] = "none"
    dkim: Literal["pass", "fail", "none"] = "none"
    dmarc: Literal["pass", "fail", "none"] = "none"
    dkim_domain: str | None = Field(default=None, max_length=255)
    spf_domain: str | None = Field(default=None, max_length=255)


class InboundEmailWebhookPayload(BaseModel):
    """Provider-neutral normalized inbound email payload contract."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=255)
    message_id: str = Field(min_length=1, max_length=255)
    in_reply_to: str | None = Field(default=None, max_length=255)
    references: list[str] = Field(default_factory=list, max_length=50)
    from_email: str = Field(min_length=3, max_length=255)
    from_addresses: list[str] | None = Field(default=None, max_length=10)
    from_name: str | None = Field(default=None, max_length=255)
    to_email: str = Field(min_length=3, max_length=255)
    subject: str | None = Field(default=None, max_length=500)
    body_text: str = Field(default="", max_length=100000)
    language: str | None = Field(default=None, max_length=32)
    received_at: str = Field(min_length=4, max_length=64)
    is_forwarded: bool = False
    resent_from: str | None = Field(default=None, max_length=255)
    auth_results: EmailAuthResults = Field(default_factory=EmailAuthResults)
    attachments: list[dict[str, Any]] = Field(default_factory=list)


def _clean_message_id_token(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip()
    return cleaned[:255] if len(cleaned) > 255 else cleaned


def _parse_iso_timestamp(raw: str) -> datetime:
    cleaned = raw.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise IntakeValidationError("Malformed email received_at timestamp.") from exc
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _format_validation_error(exc: ValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(p) for p in first.get("loc", ()))
    msg = first.get("msg", "Invalid inbound email payload.")
    return f"{loc}: {msg}" if loc else str(msg)


def _domains_align(sender_domain: str, auth_domain: str | None) -> bool:
    if not auth_domain or not auth_domain.strip():
        return False
    s_dom = sender_domain.strip().lower().rstrip(".")
    a_dom = auth_domain.strip().lower().rstrip(".")
    if not s_dom or not a_dom:
        return False
    return s_dom == a_dom or s_dom.endswith("." + a_dom)


def _has_display_name_impersonation(from_name: str | None, sender_email: str) -> bool:
    if not from_name:
        return False
    for match in _EMAIL_IN_DISPLAY_RE.findall(from_name):
        if match.strip().lower() != sender_email:
            return True
    return False


class InboundEmailAdapter(InboundChannelAdapter):
    """Provider-neutral signed inbound email intake adapter."""

    channel = Channel.EMAIL
    provider_name = "inbound_email"

    def is_live_configured(self, settings: Settings) -> bool:
        return bool(
            settings.email_webhook_secret
            and settings.email_webhook_secret.strip()
            and settings.email_tenant_recipient_map
        )

    def authenticate_and_parse(
        self,
        session: Session,
        *,
        settings: Settings,
        raw_body: bytes,
        signature_header: str | None,
    ) -> list[NormalizedInboundMessage]:
        """Verify HMAC signature, map recipient tenant, enforce DMARC/alignment, & normalize."""
        verify_hmac_sha256_hex_signature(
            raw_body=raw_body,
            signature_header=signature_header,
            secret=settings.email_webhook_secret,
            provider_label="Inbound Email",
        )

        try:
            raw_json = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise IntakeValidationError(
                "Malformed JSON payload for inbound email webhook."
            ) from exc
        if not isinstance(raw_json, dict):
            raise IntakeValidationError("Inbound email payload must be a JSON object.")

        try:
            payload = InboundEmailWebhookPayload.model_validate(raw_json)
        except ValidationError as exc:
            raise IntakeValidationError(_format_validation_error(exc)) from exc

        if payload.from_addresses is not None:
            cleaned_list = [a.strip().lower() for a in payload.from_addresses if a and a.strip()]
            if len(cleaned_list) > 1:
                raise IntakeValidationError(
                    "Emails with multiple From addresses are ambiguous and rejected."
                )

        sender_email = payload.from_email.strip().lower()
        recipient_email = payload.to_email.strip().lower()
        if not _BASIC_EMAIL_RE.fullmatch(sender_email):
            raise IntakeValidationError("Invalid sender email address.")
        if not _BASIC_EMAIL_RE.fullmatch(recipient_email):
            raise IntakeValidationError("Invalid recipient email address.")

        tenant = resolve_tenant_from_account_map(
            session,
            account_key=recipient_email,
            account_tenant_map=settings.email_tenant_recipient_map,
            channel_label="Inbound Email",
        )

        provider_ts = _parse_iso_timestamp(payload.received_at)
        subject_clean = (payload.subject or "").strip()
        body_clean = payload.body_text.strip()
        if not subject_clean and not body_clean:
            raise IntakeValidationError("Inbound email must contain subject or body_text.")

        combined_text = (
            f"Subject: {subject_clean}\n\n{body_clean}"
            if subject_clean and body_clean
            else (body_clean or subject_clean)
        )

        validated_attachments = validate_and_normalize_attachments(
            payload.attachments, settings=settings
        )

        msg_id = _clean_message_id_token(payload.message_id)
        in_reply_to = _clean_message_id_token(payload.in_reply_to)
        refs = [r for r in (_clean_message_id_token(item) for item in payload.references) if r]
        if not msg_id:
            raise IntakeValidationError("Inbound email message_id must not be empty.")
        thread_id = refs[0] if refs else (in_reply_to or msg_id)

        # Explicit Identity-Binding Policy:
        # SPF + DKIM alone is NOT sufficient. Verification requires ALL of:
        #   1) Valid signed webhook transport (checked above)
        #   2) Not forwarded / resent
        #   3) No display-name impersonation of a different mailbox
        #   4) SPF=pass, DKIM=pass, DMARC=pass
        #   5) Strict domain alignment between From domain and dkim_domain (and spf_domain if set)
        sender_domain = sender_email.split("@", 1)[1]
        impersonated_display = _has_display_name_impersonation(payload.from_name, sender_email)
        forwarded = bool(
            payload.is_forwarded or (payload.resent_from and payload.resent_from.strip())
        )
        spf_aligned = (
            _domains_align(sender_domain, payload.auth_results.spf_domain)
            if payload.auth_results.spf_domain
            else True
        )
        dkim_aligned = _domains_align(sender_domain, payload.auth_results.dkim_domain)
        full_auth_aligned = (
            payload.auth_results.spf == "pass"
            and payload.auth_results.dkim == "pass"
            and payload.auth_results.dmarc == "pass"
            and dkim_aligned
            and spf_aligned
        )

        if full_auth_aligned and not forwarded and not impersonated_display:
            identity_ctx = issue_verified_identity(
                tenant_id=tenant.id,
                tenant_slug=tenant.slug,
                channel=Channel.EMAIL,
                verification_method="signed_webhook+spf_dkim_dmarc_aligned",
                customer_email=sender_email,
            )
            sender_identifier = sender_email
        else:
            if impersonated_display:
                reason = "display_name_impersonation_detected"
            elif forwarded:
                reason = "forwarded_or_resent_email_unverified"
            elif payload.auth_results.dmarc != "pass" or not dkim_aligned or not spf_aligned:
                reason = "email_dmarc_or_domain_alignment_failed"
            else:
                reason = "email_auth_failed_or_missing"

            identity_ctx = issue_unverified_identity(
                tenant_id=tenant.id,
                tenant_slug=tenant.slug,
                channel=Channel.EMAIL,
                verification_method=reason,
            )
            sender_identifier = f"unverified-email:{payload.event_id.strip()}"

        display_name = (
            payload.from_name.strip()
            if payload.from_name and payload.from_name.strip()
            else sender_email.split("@", 1)[0]
        )

        provider_meta: dict[str, Any] = {
            "recipient": recipient_email,
            "claimed_from_email": sender_email,
            "auth_results": payload.auth_results.model_dump(),
            "is_forwarded": forwarded,
            "display_name_impersonation": impersonated_display,
            "email_threading": {
                "message_id": msg_id,
                "in_reply_to": in_reply_to,
                "references": refs,
                "thread_id": thread_id,
            },
        }
        if subject_clean:
            provider_meta["subject"] = subject_clean

        return [
            NormalizedInboundMessage(
                identity_context=identity_ctx,
                channel=Channel.EMAIL,
                provider_name=self.provider_name,
                external_event_id=payload.event_id.strip(),
                external_message_id=msg_id,
                conversation_id=thread_id,
                sender_identifier=sender_identifier,
                sender_display_name=display_name,
                message_text=combined_text,
                language=payload.language,
                provider_timestamp=provider_ts,
                received_at=datetime.now(UTC),
                attachments=validated_attachments,
                provider_metadata=provider_meta,
            )
        ]
