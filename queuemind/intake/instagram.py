"""Meta Instagram Graph webhook adapter (signature verification, challenge, normalization)."""

import hmac
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from queuemind.config import Settings
from queuemind.enums import Channel
from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import InboundChannelAdapter, NormalizedInboundMessage
from queuemind.intake.errors import IntakeAuthError, IntakeUnconfiguredError, IntakeValidationError
from queuemind.intake.security import (
    assert_no_forbidden_trust_keys,
    issue_unverified_identity,
    resolve_tenant_from_account_map,
    verify_hmac_sha256_hex_signature,
)


def _parse_epoch_or_iso(raw: Any) -> datetime:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        ts = float(raw)
        if ts > 1e12:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OSError, OverflowError, ValueError) as exc:
            raise IntakeValidationError("Malformed Instagram event timestamp.") from exc
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError as exc:
            raise IntakeValidationError("Malformed Instagram ISO timestamp.") from exc
    raise IntakeValidationError("Instagram event timestamp is required.")


class InstagramWebhookAdapter(InboundChannelAdapter):
    """Meta Instagram Graph webhook adapter with strict unverified public-identity boundary."""

    channel = Channel.INSTAGRAM
    provider_name = "instagram"

    def is_live_configured(self, settings: Settings) -> bool:
        return bool(
            settings.instagram_app_secret
            and settings.instagram_app_secret.strip()
            and settings.instagram_verify_token
            and settings.instagram_verify_token.strip()
            and settings.instagram_account_tenant_map
        )

    def verify_challenge(
        self,
        *,
        settings: Settings,
        mode: str | None,
        verify_token: str | None,
        challenge: str | None,
    ) -> str:
        """Validate Meta GET hub verification handshake."""
        if not settings.instagram_verify_token or not settings.instagram_verify_token.strip():
            raise IntakeUnconfiguredError(
                "Instagram webhook verify token is not configured; challenge disabled."
            )
        if mode != "subscribe":
            raise IntakeValidationError("Invalid Meta webhook hub.mode (expected 'subscribe').")
        if not verify_token or not hmac.compare_digest(
            verify_token.strip().encode("utf-8"),
            settings.instagram_verify_token.strip().encode("utf-8"),
        ):
            raise IntakeAuthError("Invalid Instagram webhook verify token.")
        if not challenge or not challenge.strip():
            raise IntakeValidationError("Missing hub.challenge parameter.")
        return challenge

    def authenticate_and_parse(
        self,
        session: Session,
        *,
        settings: Settings,
        raw_body: bytes,
        signature_header: str | None,
    ) -> list[NormalizedInboundMessage]:
        """Verify X-Hub-Signature-256 and normalize Meta Instagram messaging/comment events."""
        verify_hmac_sha256_hex_signature(
            raw_body=raw_body,
            signature_header=signature_header,
            secret=settings.instagram_app_secret,
            provider_label="Instagram",
        )

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise IntakeValidationError("Malformed JSON payload for Instagram webhook.") from exc
        if not isinstance(body, dict) or body.get("object") != "instagram":
            raise IntakeValidationError("Invalid Instagram webhook object (expected 'instagram').")

        entries = body.get("entry")
        if not isinstance(entries, list) or not entries:
            raise IntakeValidationError("Instagram webhook payload is missing 'entry' items.")

        # Reject forbidden trust injection attempts anywhere inside the webhook JSON payload
        assert_no_forbidden_trust_keys(body, provider_label="Instagram webhook")

        normalized: list[NormalizedInboundMessage] = []
        now = datetime.now(UTC)

        for entry in entries:
            if not isinstance(entry, dict):
                raise IntakeValidationError("Instagram entry must be an object.")
            account_id = str(entry.get("id") or "").strip()
            tenant = resolve_tenant_from_account_map(
                session,
                account_key=account_id,
                account_tenant_map=settings.instagram_account_tenant_map,
                channel_label="Instagram",
            )

            messaging_events = entry.get("messaging")
            if not isinstance(messaging_events, list) or not messaging_events:
                raise IntakeValidationError("Instagram entry must contain 'messaging' events.")

            for event in messaging_events:
                if not isinstance(event, dict):
                    raise IntakeValidationError("Instagram messaging item must be an object.")
                sender = event.get("sender")
                msg_obj = event.get("message")
                if not isinstance(sender, dict) or not isinstance(msg_obj, dict):
                    raise IntakeValidationError(
                        "Instagram messaging item requires sender and message."
                    )
                if msg_obj.get("is_echo") is True:
                    continue

                sender_id = str(sender.get("id") or "").strip()
                if not sender_id:
                    raise IntakeValidationError("Instagram messaging sender.id is required.")
                sender_username = (
                    str(sender.get("username")).strip()
                    if isinstance(sender.get("username"), str) and sender.get("username").strip()
                    else None
                )
                mid = str(msg_obj.get("mid") or "").strip()
                if not mid:
                    raise IntakeValidationError("Instagram message.mid is required.")
                text = str(msg_obj.get("text") or "").strip()
                if not text:
                    raise IntakeValidationError("Instagram message.text must not be empty.")

                provider_ts = _parse_epoch_or_iso(event.get("timestamp") or entry.get("time"))
                attachments = validate_and_normalize_attachments(
                    msg_obj.get("attachments"), settings=settings
                )

                # Instagram public/social identity is ALWAYS unverified
                identity_ctx = issue_unverified_identity(
                    tenant_id=tenant.id,
                    tenant_slug=tenant.slug,
                    channel=Channel.INSTAGRAM,
                    verification_method="instagram_webhook_unverified_handle",
                )
                normalized.append(
                    NormalizedInboundMessage(
                        identity_context=identity_ctx,
                        channel=Channel.INSTAGRAM,
                        provider_name=self.provider_name,
                        external_event_id=mid,
                        external_message_id=mid,
                        conversation_id=f"ig:{account_id}:{sender_id}",
                        sender_identifier=sender_username or sender_id,
                        sender_display_name=sender_username or f"Instagram User {sender_id}",
                        message_text=text,
                        provider_timestamp=provider_ts,
                        received_at=now,
                        attachments=attachments,
                        provider_metadata={
                            "ig_account_id": account_id,
                            "ig_sender_id": sender_id,
                            "ig_username": sender_username,
                        },
                    )
                )

        if not normalized:
            raise IntakeValidationError("No processable inbound Instagram messages in payload.")
        return normalized
