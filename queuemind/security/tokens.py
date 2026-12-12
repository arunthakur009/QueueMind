"""Signed HMAC-SHA256 bearer tokens (JWT format) with expiration validation."""

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from queuemind.config import get_settings
from queuemind.enums import UserRole


class TokenValidationError(ValueError):
    """Raised when a bearer token is malformed, expired, or fails signature verification."""


@dataclass(frozen=True)
class TokenClaims:
    """Verified claims extracted from a signed bearer token."""

    user_id: UUID
    tenant_id: UUID
    username: str
    role: UserRole
    issued_at: datetime
    expires_at: datetime
    jti: str


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def create_access_token(
    *,
    user_id: UUID,
    tenant_id: UUID,
    username: str,
    role: UserRole,
    ttl_seconds: int | None = None,
    secret: str | None = None,
    now: datetime | None = None,
) -> str:
    """Issue a signed HS256 JWT token scoped to a user, role, and tenant."""
    settings = get_settings()
    signing_key = (secret or settings.resolved_auth_secret()).encode("utf-8")
    issued = (now or datetime.now(UTC)).astimezone(UTC)
    ttl = ttl_seconds if ttl_seconds is not None else settings.token_ttl_seconds
    expires = issued + timedelta(seconds=ttl)

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": str(user_id),
        "tenant_id": str(tenant_id),
        "username": username,
        "role": role.value,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": secrets.token_hex(12),
    }

    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(signing_key, signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def decode_access_token(
    token: str,
    *,
    secret: str | None = None,
    now: datetime | None = None,
) -> TokenClaims:
    """Validate signature and expiration of an HS256 JWT token."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise TokenValidationError("Malformed bearer token.")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header: dict[str, Any] = json.loads(_b64url_decode(header_b64))
        payload: dict[str, Any] = json.loads(_b64url_decode(payload_b64))
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise TokenValidationError("Invalid bearer token encoding.") from exc

    if header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise TokenValidationError("Unsupported token algorithm or type.")

    settings = get_settings()
    signing_key = (secret or settings.resolved_auth_secret()).encode("utf-8")
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(signing_key, signing_input, hashlib.sha256).digest()

    if not hmac.compare_digest(provided_sig, expected_sig):
        raise TokenValidationError("Invalid token signature.")

    current_ts = int((now or datetime.now(UTC)).astimezone(UTC).timestamp())
    exp = payload.get("exp")
    iat = payload.get("iat")
    if not isinstance(exp, int) or not isinstance(iat, int):
        raise TokenValidationError("Token is missing valid timestamps.")
    if current_ts >= exp:
        raise TokenValidationError("Bearer token has expired.")

    try:
        return TokenClaims(
            user_id=UUID(str(payload["sub"])),
            tenant_id=UUID(str(payload["tenant_id"])),
            username=str(payload["username"]),
            role=UserRole(str(payload["role"])),
            issued_at=datetime.fromtimestamp(iat, tz=UTC),
            expires_at=datetime.fromtimestamp(exp, tz=UTC),
            jti=str(payload.get("jti", "")),
        )
    except (KeyError, ValueError) as exc:
        raise TokenValidationError("Token claims are invalid.") from exc
