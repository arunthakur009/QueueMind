"""Cryptographic webhook verification, chat session signing, and unforgeable identity contexts."""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.config import Settings
from queuemind.db.models import Tenant
from queuemind.enums import Channel
from queuemind.intake.errors import IntakeAuthError, IntakeUnconfiguredError, IntakeValidationError
from queuemind.intelligence.constants import PUBLIC_CHANNELS

_TRUST_SEAL = object()
_WEBCHAT_TYP = "QM-CHAT"
_WEBCHAT_ISS = "queuemind-webchat"
_WEBCHAT_AUD = "queuemind-webchat"


@dataclass(frozen=True)
class TrustedIdentityContext:
    """Server-side verified identity boundary that cannot be forged from JSON payloads."""

    tenant_id: UUID
    tenant_slug: str
    channel: Channel
    identity_verified: bool
    verification_method: str
    authenticated_customer_email: str | None = None
    authenticated_customer_phone: str | None = None
    authenticated_user_id: UUID | None = None
    _seal: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _TRUST_SEAL:
            raise PermissionError(
                "TrustedIdentityContext can only be constructed by trusted intake verifiers."
            )
        if self.identity_verified and self.channel in PUBLIC_CHANNELS:
            raise PermissionError(
                f"Public channel '{self.channel.value}' cannot establish verified identity."
            )


def issue_unverified_identity(
    *,
    tenant_id: UUID,
    tenant_slug: str,
    channel: Channel,
    verification_method: str,
) -> TrustedIdentityContext:
    """Issue a TrustedIdentityContext explicitly marking sender identity as unverified."""
    return TrustedIdentityContext(
        tenant_id=tenant_id,
        tenant_slug=tenant_slug,
        channel=channel,
        identity_verified=False,
        verification_method=verification_method,
        _seal=_TRUST_SEAL,
    )


def issue_verified_identity(
    *,
    tenant_id: UUID,
    tenant_slug: str,
    channel: Channel,
    verification_method: str,
    customer_email: str | None = None,
    customer_phone: str | None = None,
    user_id: UUID | None = None,
) -> TrustedIdentityContext:
    """Issue TrustedIdentityContext with verified=True strictly for private channels."""
    if channel in PUBLIC_CHANNELS:
        raise PermissionError(
            f"Public social channel '{channel.value}' cannot be promoted to verified identity."
        )
    cleaned_email = (
        customer_email.strip().lower() if customer_email and customer_email.strip() else None
    )
    cleaned_phone = customer_phone.strip() if customer_phone and customer_phone.strip() else None
    return TrustedIdentityContext(
        tenant_id=tenant_id,
        tenant_slug=tenant_slug,
        channel=channel,
        identity_verified=True,
        verification_method=verification_method,
        authenticated_customer_email=cleaned_email,
        authenticated_customer_phone=cleaned_phone,
        authenticated_user_id=user_id,
        _seal=_TRUST_SEAL,
    )


def verify_hmac_sha256_hex_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    secret: str | None,
    provider_label: str,
    prefix: str = "sha256=",
) -> None:
    """Verify ``prefix + hex(HMAC-SHA256)`` using constant-time comparison."""
    if not secret or not secret.strip():
        raise IntakeUnconfiguredError(
            f"{provider_label} webhook secret is not configured; live webhook intake disabled."
        )
    if not signature_header or not signature_header.strip():
        raise IntakeAuthError(f"Missing {provider_label} webhook signature.")
    provided = signature_header.strip()
    if prefix:
        if not provided.lower().startswith(prefix.lower()):
            raise IntakeAuthError(f"Malformed {provider_label} webhook signature format.")
        provided_digest = provided[len(prefix) :].strip().lower()
    else:
        provided_digest = provided.lower()

    expected_digest = hmac.new(secret.strip().encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not provided_digest or not hmac.compare_digest(
        provided_digest.encode("utf-8"),
        expected_digest.encode("utf-8"),
    ):
        raise IntakeAuthError(f"Invalid {provider_label} webhook signature.")


def compute_x_crc_response(*, crc_token: str, consumer_secret: str | None) -> str:
    """Compute X Account Activity CRC challenge ``sha256=<base64>`` token."""
    if not consumer_secret or not consumer_secret.strip():
        raise IntakeUnconfiguredError(
            "X consumer secret is not configured; webhook challenge unavailable."
        )
    cleaned = crc_token.strip()
    if not cleaned:
        raise IntakeValidationError("crc_token must not be empty.")
    digest = hmac.new(
        consumer_secret.strip().encode("utf-8"),
        cleaned.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return f"sha256={base64.b64encode(digest).decode('ascii')}"


def verify_x_webhooks_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    consumer_secret: str | None,
) -> None:
    """Verify X ``X-Twitter-Webhooks-Signature`` base64 HMAC-SHA256 in constant time."""
    if not consumer_secret or not consumer_secret.strip():
        raise IntakeUnconfiguredError(
            "X consumer secret is not configured; live webhook intake disabled."
        )
    if not signature_header or not signature_header.strip():
        raise IntakeAuthError("Missing X webhook signature.")
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        raise IntakeAuthError("Malformed X webhook signature header.")
    provided_b64 = provided[len("sha256=") :].strip()
    digest = hmac.new(consumer_secret.strip().encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected_b64 = base64.b64encode(digest).decode("ascii")
    if not provided_b64 or not hmac.compare_digest(
        provided_b64.encode("utf-8"),
        expected_b64.encode("utf-8"),
    ):
        raise IntakeAuthError("Invalid X webhook signature.")


_FORBIDDEN_WEBHOOK_TRUST_KEYS = frozenset(
    {
        "tenant_id",
        "tenant_slug",
        "identity_verified",
        "customer_id",
        "verification_method",
    }
)


def assert_no_forbidden_trust_keys(node: Any, *, provider_label: str) -> None:
    """Recursively reject untrusted privilege/identity keys inside webhook payloads."""
    if isinstance(node, dict):
        for key, value in node.items():
            lowered = str(key).strip().lower()
            if lowered in _FORBIDDEN_WEBHOOK_TRUST_KEYS:
                raise IntakeValidationError(
                    f"Untrusted field '{key}' is not permitted in {provider_label} payloads."
                )
            assert_no_forbidden_trust_keys(value, provider_label=provider_label)
    elif isinstance(node, list):
        for item in node:
            assert_no_forbidden_trust_keys(item, provider_label=provider_label)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


@dataclass(frozen=True)
class WebChatSessionClaims:
    """Verified server-signed claims for a web chat conversation token."""

    tenant_id: UUID
    tenant_slug: str
    conversation_id: str
    mode: Literal["anonymous", "authenticated"]
    user_id: UUID | None
    expires_at: datetime


def issue_webchat_token(
    *,
    settings: Settings,
    tenant_id: UUID,
    tenant_slug: str,
    conversation_id: str,
    mode: Literal["anonymous", "authenticated"] = "anonymous",
    user_id: UUID | None = None,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Sign a domain-separated conversation token exclusively for web chat intake."""
    try:
        signing_secret = settings.resolved_webchat_signing_secret()
    except ValueError as exc:
        raise IntakeUnconfiguredError(str(exc)) from exc

    issued = (now or datetime.now(UTC)).astimezone(UTC)
    ttl = settings.webchat_token_ttl_seconds
    expires = issued + timedelta(seconds=ttl)

    header = {"alg": "HS256", "typ": _WEBCHAT_TYP}
    payload: dict[str, Any] = {
        "iss": _WEBCHAT_ISS,
        "aud": _WEBCHAT_AUD,
        "tenant_id": str(tenant_id),
        "tenant_slug": tenant_slug,
        "conv_id": conversation_id,
        "mode": mode,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_hex(12),
    }
    if user_id is not None:
        payload["user_id"] = str(user_id)

    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}", ttl


def verify_webchat_token(
    token: str,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> WebChatSessionClaims:
    """Validate signature, issuer, audience, and expiry of a web chat conversation token."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise IntakeAuthError("Malformed web chat session token.")
    h_b64, p_b64, sig_b64 = parts
    try:
        header: dict[str, Any] = json.loads(_b64url_decode(h_b64))
        payload: dict[str, Any] = json.loads(_b64url_decode(p_b64))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise IntakeAuthError("Invalid web chat session token encoding.") from exc

    if header.get("alg") != "HS256" or header.get("typ") != _WEBCHAT_TYP:
        raise IntakeAuthError("Unsupported web chat token type or algorithm.")

    try:
        signing_secret = settings.resolved_webchat_signing_secret()
    except ValueError as exc:
        raise IntakeUnconfiguredError(str(exc)) from exc

    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(signing_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise IntakeAuthError("Invalid web chat session signature.")

    if payload.get("iss") != _WEBCHAT_ISS or payload.get("aud") != _WEBCHAT_AUD:
        raise IntakeAuthError("Invalid web chat token issuer or audience.")

    exp = payload.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool):
        raise IntakeAuthError("Missing web chat token expiration.")
    current_ts = int((now or datetime.now(UTC)).astimezone(UTC).timestamp())
    if current_ts >= exp:
        raise IntakeAuthError("Web chat session token has expired.")

    try:
        tenant_id = UUID(str(payload["tenant_id"]))
        tenant_slug = str(payload["tenant_slug"]).strip()
        conv_id = str(payload["conv_id"]).strip()
        mode = payload.get("mode")
        raw_uid = payload.get("user_id")
        user_id = UUID(str(raw_uid)) if raw_uid is not None else None
    except Exception as exc:
        raise IntakeAuthError("Invalid claims inside web chat session token.") from exc

    if not tenant_slug or not conv_id or mode not in {"anonymous", "authenticated"}:
        raise IntakeAuthError("Incomplete claims inside web chat session token.")

    return WebChatSessionClaims(
        tenant_id=tenant_id,
        tenant_slug=tenant_slug,
        conversation_id=conv_id,
        mode=mode,
        user_id=user_id,
        expires_at=datetime.fromtimestamp(exp, tz=UTC),
    )


def resolve_active_tenant_by_slug(session: Session, tenant_slug: str) -> Tenant:
    """Resolve an active Tenant strictly from server-side slug configuration."""
    cleaned = tenant_slug.strip()
    if not cleaned:
        raise IntakeValidationError("Resolved tenant slug must not be empty.")
    tenant = session.scalar(
        select(Tenant).where(Tenant.slug == cleaned, Tenant.is_active.is_(True))
    )
    if tenant is None:
        raise IntakeValidationError(
            f"Mapped tenant '{cleaned}' does not exist or is inactive."
        )
    return tenant


def resolve_tenant_from_account_map(
    session: Session,
    *,
    account_key: str | None,
    account_tenant_map: dict[str, str],
    channel_label: str,
) -> Tenant:
    """Resolve tenant ownership exclusively from server-side account mapping."""
    if not account_tenant_map:
        raise IntakeUnconfiguredError(
            f"{channel_label} account-to-tenant mapping is not configured on the server."
        )
    normalized_key = account_key.strip().lower() if account_key else ""
    if not normalized_key:
        raise IntakeValidationError(f"{channel_label} event is missing target account identifier.")

    lowered_map = {k.strip().lower(): v.strip() for k, v in account_tenant_map.items() if k.strip()}
    mapped_slug = lowered_map.get(normalized_key)
    if not mapped_slug:
        raise IntakeValidationError(
            f"{channel_label} destination account is not mapped to any active tenant."
        )
    return resolve_active_tenant_by_slug(session, mapped_slug)
