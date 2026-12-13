"""Regression tests for Priority 1: /auth/token HTTP 503 root cause and readiness gating."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.models import Tenant
from queuemind.db.session import get_session_factory, reset_engine_cache
from queuemind.enums import UserRole
from queuemind.security.tokens import decode_access_token
from queuemind.security.users import create_user


def _alembic_upgrade(db_url: str, revision: str) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, revision)


def test_unmigrated_phase1_db_reproduces_503_then_recovers_after_alembic_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduce /health=200 + /auth/token=503 on Phase 1 schema, then verify fix after upgrade."""
    db_file = tmp_path / "phase1_stale.db"
    db_url = f"sqlite:///{db_file}"
    _alembic_upgrade(db_url, "d8c4f10ab7a3")

    monkeypatch.setenv("QUEUEMIND_ENV", "test")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", "stage6-test-secret-minimum-32-chars-ok!!")
    get_settings.cache_clear()
    reset_engine_cache()

    try:
        app = create_app()
        with TestClient(app) as client:
            # Original symptom: liveness /health returns 200, while /auth/token raises 503
            assert client.get("/health").status_code == 200
            # New readiness guard must also report 503 on incomplete schema
            ready_unmigrated = client.get("/ready")
            assert ready_unmigrated.status_code == 503
            assert "alembic upgrade head" in ready_unmigrated.json()["detail"]

            token_503 = client.post(
                "/auth/token",
                json={"username": "ops_lead", "password": "StrongPassword123!"},
            )
            assert token_503.status_code == 503

        # Apply remaining Alembic migrations to head + provision operator
        reset_engine_cache()
        _alembic_upgrade(db_url, "head")
        factory = get_session_factory()
        with factory() as session:
            create_user(
                session,
                username="ops_lead",
                display_name="Ops Lead",
                password="StrongPassword123!",
                role=UserRole.OPS_LEAD,
            )

        app_upgraded = create_app()
        with TestClient(app_upgraded) as client:
            ready_ok = client.get("/ready")
            assert ready_ok.status_code == 200
            assert ready_ok.json()["checks"]["schema"] == "ok"

            ok_resp = client.post(
                "/auth/token",
                json={"username": "ops_lead", "password": "StrongPassword123!"},
            )
            assert ok_resp.status_code == 200
            body = ok_resp.json()
            claims = decode_access_token(body["access_token"], require_issuer_audience=True)
            assert claims.username == "ops_lead"
            assert claims.role == UserRole.OPS_LEAD

            # Wrong password -> generic 401
            bad_pw = client.post(
                "/auth/token",
                json={"username": "ops_lead", "password": "WrongPassword!"},
            )
            assert bad_pw.status_code == 401
            assert bad_pw.json()["detail"] == "Invalid username or password."

            # Unknown user -> identical generic 401
            unknown = client.post(
                "/auth/token",
                json={"username": "nonexistent_user", "password": "StrongPassword123!"},
            )
            assert unknown.status_code == 401
            assert unknown.json()["detail"] == "Invalid username or password."
    finally:
        reset_engine_cache()
        get_settings.cache_clear()


def test_missing_production_signing_secret_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing QUEUEMIND_AUTH_SECRET in production must fail closed without falling back."""
    db_file = tmp_path / "prod_missing_secret.db"
    db_url = f"sqlite:///{db_file}"
    _alembic_upgrade(db_url, "head")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QUEUEMIND_ENV", "test")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.delenv("QUEUEMIND_AUTH_SECRET", raising=False)
    get_settings.cache_clear()
    reset_engine_cache()

    try:
        factory = get_session_factory()
        with factory() as session:
            create_user(
                session,
                username="admin_op",
                display_name="Admin Op",
                password="StrongPassword123!",
                role=UserRole.ADMIN,
            )

        # Switch runtime settings into production without secret
        # (allow_sqlite override isolates secret check cleanly)
        monkeypatch.setenv("QUEUEMIND_ENV", "production")
        monkeypatch.setenv("QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION", "true")
        get_settings.cache_clear()

        app = create_app()
        # Startup lifespan must fail fast in production without QUEUEMIND_AUTH_SECRET
        with pytest.raises(ValueError, match="QUEUEMIND_AUTH_SECRET"):
            with TestClient(app):
                pass

        # Bypassing lifespan still fails closed at /ready and /auth/token with 503
        # (never 500 or fallback secret)
        client = TestClient(app, raise_server_exceptions=False)
        assert client.get("/ready").status_code == 503
        token_resp = client.post(
            "/auth/token",
            json={"username": "admin_op", "password": "StrongPassword123!"},
        )
        assert token_resp.status_code == 503
        assert "QUEUEMIND_AUTH_SECRET" not in token_resp.text
    finally:
        reset_engine_cache()
        get_settings.cache_clear()


def test_cross_tenant_login_scope_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Users in Tenant A cannot log into Tenant B or query Tenant B resources."""
    db_file = tmp_path / "tenant_scope.db"
    db_url = f"sqlite:///{db_file}"
    _alembic_upgrade(db_url, "head")

    monkeypatch.setenv("QUEUEMIND_ENV", "test")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", "stage6-tenant-secret-at-least-32-chars!!")
    get_settings.cache_clear()
    reset_engine_cache()

    try:
        factory = get_session_factory()
        with factory() as session:
            tenant_b = Tenant(id=uuid4(), slug="tenant-b", name="Tenant B")
            session.add(tenant_b)
            session.commit()
            create_user(
                session,
                username="alice_default",
                display_name="Alice Default",
                password="StrongPassword123!",
                role=UserRole.SUPPORT_AGENT,
            )
            create_user(
                session,
                username="bob_b",
                display_name="Bob B",
                password="StrongPassword123!",
                role=UserRole.OPS_LEAD,
                tenant_id=tenant_b.id,
            )

        with TestClient(create_app()) as client:
            # Alice cannot request a token under tenant-b
            wrong_tenant = client.post(
                "/auth/token",
                json={
                    "username": "alice_default",
                    "password": "StrongPassword123!",
                    "tenant_slug": "tenant-b",
                },
            )
            assert wrong_tenant.status_code == 401

            bob_login = client.post(
                "/auth/token",
                json={
                    "username": "bob_b",
                    "password": "StrongPassword123!",
                    "tenant_slug": "tenant-b",
                },
            )
            assert bob_login.status_code == 200
            me_resp = client.get(
                "/auth/me",
                headers={"Authorization": f"Bearer {bob_login.json()['access_token']}"},
            )
            assert me_resp.status_code == 200
            assert me_resp.json()["tenant_slug"] == "tenant-b"

            # Blank or whitespace optional tenant_slug falls back cleanly to default
            blank_tenant = client.post(
                "/auth/token",
                json={
                    "username": "alice_default",
                    "password": "StrongPassword123!",
                    "tenant_slug": "   ",
                },
            )
            assert blank_tenant.status_code == 200
    finally:
        reset_engine_cache()
        get_settings.cache_clear()


def test_auth_token_never_logs_plaintext_passwords(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither successful nor failed /auth/token attempts log plaintext passwords."""
    db_file = tmp_path / "no_pw_log.db"
    db_url = f"sqlite:///{db_file}"
    _alembic_upgrade(db_url, "head")

    monkeypatch.setenv("QUEUEMIND_ENV", "test")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", "stage6-test-secret-minimum-32-chars-ok!!")
    get_settings.cache_clear()
    reset_engine_cache()

    sentinel_password = "SuperSecretLoginPass!98765"
    try:
        factory = get_session_factory()
        with factory() as session:
            create_user(
                session,
                username="logcheck_user",
                display_name="Log Check",
                password=sentinel_password,
                role=UserRole.SUPPORT_AGENT,
            )

        with caplog.at_level("DEBUG"):
            with TestClient(create_app()) as client:
                ok_resp = client.post(
                    "/auth/token",
                    json={"username": "logcheck_user", "password": sentinel_password},
                )
                assert ok_resp.status_code == 200

                bad_resp = client.post(
                    "/auth/token",
                    json={"username": "logcheck_user", "password": "WrongSecretPass!98765"},
                )
                assert bad_resp.status_code == 401

        combined_logs = "\n".join(rec.getMessage() for rec in caplog.records)
        assert sentinel_password not in combined_logs
        assert "WrongSecretPass!98765" not in combined_logs
    finally:
        reset_engine_cache()
        get_settings.cache_clear()
