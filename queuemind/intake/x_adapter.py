"""X (Twitter) Account Activity webhook adapter (CRC, signature verification, normalization)."""

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from queuemind.config import Settings
from queuemind.enums import Channel
from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import InboundChannelAdapter, NormalizedInboundMessage
from queuemind.intake.errors import IntakeValidationError
from queuemind.intake.security import (
    assert_no_forbidden_trust_keys,
    compute_x_crc_response,
    issue_unverified_identity,
    resolve_tenant_from_account_map,
    verify_x_webhooks_signature,
)


def _parse_x_timestamp(raw: Any) -> datetime:
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        ts = float(raw)
        if ts > 1e12:
            ts = ts / 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OSError, OverflowError, ValueError) as exc:
            raise IntakeValidationError("Malformed X event timestamp.") from exc
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip()
        if cleaned.isdigit():
            ts = float(cleaned)
            if ts > 1e12:
                ts = ts / 1000.0
            return datetime.fromtimestamp(ts, tz=UTC)
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            # RFC-2822 Twitter created_at e.g. "Wed Oct 10 20:19:24 +0000 2018"
            try:
                return datetime.strptime(cleaned, "%a %b %d %H:%M:%S %z %Y").astimezone(UTC)
            except ValueError as exc:
                raise IntakeValidationError("Malformed X timestamp format.") from exc
    raise IntakeValidationError("X event timestamp is required.")


class XWebhookAdapter(InboundChannelAdapter):
    """X Account Activity webhook adapter preserving strict unverified public identity."""

    channel = Channel.X
    provider_name = "x"

    def is_live_configured(self, settings: Settings) -> bool:
        return bool(
            settings.x_consumer_secret
            and settings.x_consumer_secret.strip()
            and settings.x_account_tenant_map
        )

    def compute_crc_challenge(self, *, settings: Settings, crc_token: str) -> dict[str, str]:
        """Return X Account Activity CRC verification response."""
        return {
            "response_token": compute_x_crc_response(
                crc_token=crc_token,
                consumer_secret=settings.x_consumer_secret,
            )
        }

    def authenticate_and_parse(
        self,
        session: Session,
        *,
        settings: Settings,
        raw_body: bytes,
        signature_header: str | None,
    ) -> list[NormalizedInboundMessage]:
        """Verify X HMAC-SHA256 base64 signature and normalize DM/tweet events."""
        verify_x_webhooks_signature(
            raw_body=raw_body,
            signature_header=signature_header,
            consumer_secret=settings.x_consumer_secret,
        )

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            raise IntakeValidationError("Malformed JSON payload for X webhook.") from exc
        if not isinstance(body, dict):
            raise IntakeValidationError("X webhook payload must be a JSON object.")

        assert_no_forbidden_trust_keys(body, provider_label="X webhook")

        for_user_id = str(body.get("for_user_id") or "").strip()
        tenant = resolve_tenant_from_account_map(
            session,
            account_key=for_user_id,
            account_tenant_map=settings.x_account_tenant_map,
            channel_label="X",
        )

        normalized: list[NormalizedInboundMessage] = []
        now = datetime.now(UTC)

        users_map = body.get("users") if isinstance(body.get("users"), dict) else {}

        dm_events = body.get("direct_message_events")
        if dm_events is not None:
            if not isinstance(dm_events, list):
                raise IntakeValidationError("direct_message_events must be a list.")
            for dm in dm_events:
                if not isinstance(dm, dict):
                    raise IntakeValidationError("Direct message event must be an object.")
                event_id = str(dm.get("id") or "").strip()
                if not event_id:
                    raise IntakeValidationError("X DM event id is required.")
                msg_create = dm.get("message_create")
                if not isinstance(msg_create, dict):
                    raise IntakeValidationError("X DM event missing message_create.")
                sender_id = str(msg_create.get("sender_id") or "").strip()
                if not sender_id or sender_id == for_user_id:
                    continue
                msg_data = msg_create.get("message_data")
                if not isinstance(msg_data, dict):
                    raise IntakeValidationError("X DM event missing message_data.")
                text = str(msg_data.get("text") or "").strip()
                if not text:
                    raise IntakeValidationError("X DM message text must not be empty.")
                provider_ts = _parse_x_timestamp(dm.get("created_timestamp"))
                attachments = validate_and_normalize_attachments(
                    msg_data.get("attachments"), settings=settings
                )
                user_info = (
                    users_map.get(sender_id)
                    if isinstance(users_map.get(sender_id), dict)
                    else {}
                )
                handle = str(user_info.get("screen_name") or "").strip()
                follower_count = user_info.get("followers_count")

                identity_ctx = issue_unverified_identity(
                    tenant_id=tenant.id,
                    tenant_slug=tenant.slug,
                    channel=Channel.X,
                    verification_method="x_webhook_unverified_sender",
                )
                pmeta: dict[str, Any] = {
                    "for_user_id": for_user_id,
                    "x_sender_id": sender_id,
                    "event_kind": "direct_message",
                }
                if handle:
                    pmeta["x_handle"] = f"@{handle.lstrip('@')}"
                if isinstance(follower_count, int) and follower_count >= 0:
                    pmeta["follower_count"] = follower_count

                normalized.append(
                    NormalizedInboundMessage(
                        identity_context=identity_ctx,
                        channel=Channel.X,
                        provider_name=self.provider_name,
                        external_event_id=event_id,
                        external_message_id=event_id,
                        conversation_id=f"x-dm:{for_user_id}:{sender_id}",
                        sender_identifier=f"@{handle.lstrip('@')}" if handle else sender_id,
                        sender_display_name=(
                            str(user_info.get("name") or "").strip()
                            or (f"@{handle.lstrip('@')}" if handle else f"X User {sender_id}")
                        ),
                        message_text=text,
                        provider_timestamp=provider_ts,
                        received_at=now,
                        attachments=attachments,
                        provider_metadata=pmeta,
                    )
                )

        tweet_events = body.get("tweet_create_events")
        if tweet_events is not None:
            if not isinstance(tweet_events, list):
                raise IntakeValidationError("tweet_create_events must be a list.")
            for tweet in tweet_events:
                if not isinstance(tweet, dict):
                    raise IntakeValidationError("Tweet event must be an object.")
                tweet_id = str(tweet.get("id_str") or tweet.get("id") or "").strip()
                if not tweet_id:
                    raise IntakeValidationError("Tweet event id_str is required.")
                user_obj = tweet.get("user")
                if not isinstance(user_obj, dict):
                    raise IntakeValidationError("Tweet event missing user object.")
                sender_id = str(user_obj.get("id_str") or user_obj.get("id") or "").strip()
                if not sender_id or sender_id == for_user_id:
                    continue
                handle = str(user_obj.get("screen_name") or "").strip()
                text = str(tweet.get("text") or tweet.get("full_text") or "").strip()
                if not text:
                    raise IntakeValidationError("Tweet event text must not be empty.")
                provider_ts = _parse_x_timestamp(
                    tweet.get("created_at") or tweet.get("timestamp_ms")
                )
                attachments = validate_and_normalize_attachments(
                    tweet.get("attachments"), settings=settings
                )
                follower_count = user_obj.get("followers_count")
                thread_ref = str(
                    tweet.get("conversation_id")
                    or tweet.get("in_reply_to_status_id_str")
                    or tweet_id
                ).strip()

                identity_ctx = issue_unverified_identity(
                    tenant_id=tenant.id,
                    tenant_slug=tenant.slug,
                    channel=Channel.X,
                    verification_method="x_webhook_unverified_handle",
                )
                pmeta = {
                    "for_user_id": for_user_id,
                    "x_sender_id": sender_id,
                    "event_kind": "tweet_mention",
                }
                if handle:
                    pmeta["x_handle"] = f"@{handle.lstrip('@')}"
                if isinstance(follower_count, int) and follower_count >= 0:
                    pmeta["follower_count"] = follower_count

                normalized.append(
                    NormalizedInboundMessage(
                        identity_context=identity_ctx,
                        channel=Channel.X,
                        provider_name=self.provider_name,
                        external_event_id=tweet_id,
                        external_message_id=tweet_id,
                        conversation_id=f"x-thread:{thread_ref}",
                        sender_identifier=f"@{handle.lstrip('@')}" if handle else sender_id,
                        sender_display_name=(
                            str(user_obj.get("name") or "").strip()
                            or (f"@{handle.lstrip('@')}" if handle else f"X User {sender_id}")
                        ),
                        message_text=text,
                        provider_timestamp=provider_ts,
                        received_at=now,
                        attachments=attachments,
                        provider_metadata=pmeta,
                    )
                )

        if not normalized:
            raise IntakeValidationError("No processable inbound X events in payload.")
        return normalized
