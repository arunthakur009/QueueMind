"""Tests for JWT issuer/audience validation and Phase 4 legacy token compatibility."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.session import DEFAULT_TENANT_ID, get_db
from queuemind.enums import UserRole
from queuemind.security.tokens import (
    JWT_AUDIENCE,
    JWT_ISSUER,
    TokenValidationError,
    create_access_token,
    decode_access_token,
)
from queuemind.security.users import create_user
from scripts.seed import seed_database


def test_new_token_contains_expected_issuer_and_audience() -> None:
    secret = "test-jwt-secret-key-at-least-32-chars!"
    uid = uuid4()
    token = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
    )
    claims = decode_access_token(token, secret=secret)
    assert claims.user_id == uid
    assert claims.tenant_id == DEFAULT_TENANT_ID
    assert claims.issuer == JWT_ISSUER
    assert claims.audience == JWT_AUDIENCE
    assert claims.is_legacy is False


def test_rejects_expired_and_invalid_signature_tokens() -> None:
    secret = "test-jwt-secret-key-at-least-32-chars!"
    uid = uuid4()

    expired = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        ttl_seconds=-30,
        now=datetime.now(UTC) - timedelta(minutes=5),
        secret=secret,
    )
    with pytest.raises(TokenValidationError, match="expired"):
        decode_access_token(expired, secret=secret)

    valid = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
    )
    with pytest.raises(TokenValidationError, match="signature"):
        decode_access_token(valid[:-4] + "ABCD", secret=secret)


def test_rejects_wrong_issuer_wrong_audience_and_partial_claims() -> None:
    secret = "test-jwt-secret-key-at-least-32-chars!"
    uid = uuid4()

    bad_iss = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
        issuer="evil-issuer",
        audience=JWT_AUDIENCE,
    )
    with pytest.raises(TokenValidationError, match="issuer"):
        decode_access_token(bad_iss, secret=secret)

    bad_aud = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
        issuer=JWT_ISSUER,
        audience="wrong-audience",
    )
    with pytest.raises(TokenValidationError, match="audience"):
        decode_access_token(bad_aud, secret=secret)

    iss_only = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
        issuer=JWT_ISSUER,
        audience=None,
    )
    with pytest.raises(TokenValidationError, match="incomplete"):
        decode_access_token(iss_only, secret=secret)

    aud_only = create_access_token(
        user_id=uid,
        tenant_id=DEFAULT_TENANT_ID,
        username="jwt-user",
        role=UserRole.SUPPORT_AGENT,
        secret=secret,
        issuer=None,
        audience=JWT_AUDIENCE,
    )
    with pytest.raises(TokenValidationError, match="incomplete"):
        decode_access_token(aud_only, secret=secret)


def test_legacy_token_compatibility_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "test-jwt-secret-key-at-least-32-chars!"
    legacy = create_access_token(
        user_id=uuid4(),
        tenant_id=DEFAULT_TENANT_ID,
        username="legacy-user",
        role=UserRole.OPS_LEAD,
        secret=secret,
        issuer=None,
        audience=None,
    )

    # Transitional mode accepts legacy token missing both iss and aud
    claims = decode_access_token(legacy, secret=secret, require_issuer_audience=False)
    assert claims.is_legacy is True
    assert claims.issuer is None
    assert claims.audience is None

    # Strict mode rejects legacy token lacking iss/aud
    with pytest.raises(TokenValidationError, match="missing required issuer or audience"):
        decode_access_token(legacy, secret=secret, require_issuer_audience=True)

    # Config-driven enforcement check
    monkeypatch.setenv("QUEUEMIND_AUTH_REQUIRE_ISSUER_AUDIENCE", "true")
    get_settings.cache_clear()
    try:
        with pytest.raises(TokenValidationError, match="missing required issuer or audience"):
            decode_access_token(legacy, secret=secret)
    finally:
        get_settings.cache_clear()


def test_api_rejects_mismatched_issuer_or_audience_without_leaking_secret(
    db_session_factory: sessionmaker[Session],
) -> None:
    with db_session_factory() as s:
        seed_database(s)
        user = create_user(
            s,
            username="jwt-api-user",
            display_name="JWT User",
            password="PasswordJwt123",
            role=UserRole.SUPPORT_AGENT,
        )

    app = create_app()

    def _db() -> Generator[Session, None, None]:
        s = db_session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    bad_iss_token = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        username=user.username,
        role=user.role,
        issuer="spoofed-issuer",
    )
    with TestClient(app) as client:
        resp = client.get("/queue", headers={"Authorization": f"Bearer {bad_iss_token}"})
        assert resp.status_code == 401
        assert "Invalid token issuer" in resp.json()["detail"]
        assert get_settings().resolved_auth_secret() not in resp.text
