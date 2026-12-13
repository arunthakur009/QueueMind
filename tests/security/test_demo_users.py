"""Security, idempotency, RBAC, and environment-gating tests for public demo users."""

import os
import subprocess
import sys
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.audit import verify_audit_chain
from queuemind.config import get_settings
from queuemind.db.models import (
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    Tenant,
    User,
)
from queuemind.db.session import DEFAULT_TENANT_ID, get_db, reset_engine_cache
from queuemind.enums import (
    CaseCategory,
    CaseStatus,
    Channel,
    Priority,
    RelationshipType,
    UserRole,
)
from queuemind.security.passwords import verify_password
from queuemind.security.users import create_user
from scripts.seed import seed_database
from scripts.seed_demo_users import (
    DEMO_USER_SPECS,
    PUBLIC_DEMO_USER_PASSWORD,
    DemoUsersDisabledError,
    DemoUsersForbiddenInProductionError,
    seed_demo_users,
)
from scripts.seed_demo_users import main as seed_demo_main

DEMO_TEST_SECRET = "demo-users-test-secret-minimum-32-chars-ok!!"


@dataclass
class DemoTestContext:
    client: TestClient
    factory: sessionmaker[Session]
    tenant_b_case_id: str


@pytest.fixture()
def demo_ctx(
    db_url: str,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[DemoTestContext, None, None]:
    """Provide FastAPI TestClient wired to seeded default tenant plus an isolated Tenant B."""
    monkeypatch.setenv("QUEUEMIND_ENV", "demo")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", DEMO_TEST_SECRET)
    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "true")
    monkeypatch.setenv("QUEUEMIND_RATE_LIMIT_REQUESTS", "2000")
    monkeypatch.setenv("QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS", "200")
    get_settings.cache_clear()
    reset_engine_cache()

    tenant_b_id = uuid4()
    with db_session_factory() as session:
        seed_database(session)
        tenant_b = Tenant(id=tenant_b_id, slug="tenant-b", name="Isolated Tenant B", is_active=True)
        session.add(tenant_b)
        session.flush()
        cust_b = Customer(tenant_id=tenant_b_id, display_name="Tenant B Customer")
        session.add(cust_b)
        session.flush()
        now = datetime.now(UTC)
        msg_b = ComplaintMessage(
            tenant_id=tenant_b_id,
            channel=Channel.EMAIL,
            customer_id=cust_b.id,
            sender_name="Tenant B Customer",
            raw_text="Confidential Tenant B sparking complaint.",
            received_at=now,
        )
        session.add(msg_b)
        session.flush()
        case_b = Case(
            tenant_id=tenant_b_id,
            case_reference="CASE-B-DEMO-01",
            customer_id=cust_b.id,
            title="Tenant B Confidential Issue",
            description="Confidential Tenant B complaint.",
            category=CaseCategory.PRODUCT_SAFETY,
            status=CaseStatus.NEW,
            priority=Priority.P0_CRITICAL,
            latest_customer_request=msg_b.raw_text,
            first_received_at=now,
            last_received_at=now,
        )
        session.add(case_b)
        session.flush()
        session.add(
            CaseMessage(
                case_id=case_b.id,
                message_id=msg_b.id,
                relationship_type=RelationshipType.PRIMARY,
            )
        )
        session.commit()
        tenant_b_case_id = str(case_b.id)

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as client:
            yield DemoTestContext(
                client=client,
                factory=db_session_factory,
                tenant_b_case_id=tenant_b_case_id,
            )
    finally:
        reset_engine_cache()
        get_settings.cache_clear()


def _login(client: TestClient, username: str, password: str = PUBLIC_DEMO_USER_PASSWORD) -> str:
    resp = client.post("/auth/token", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["access_token"])


def test_demo_provisioning_disabled_by_default_and_never_implicit_on_startup(
    db_url: str,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provisioning fails closed by default and FastAPI startup never seeds demo users."""
    with db_session_factory() as session:
        seed_database(session)

    monkeypatch.delenv("QUEUEMIND_ENABLE_DEMO_USERS", raising=False)
    monkeypatch.setenv("QUEUEMIND_ENV", "development")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", DEMO_TEST_SECRET)
    get_settings.cache_clear()
    reset_engine_cache()

    with db_session_factory() as session:
        with pytest.raises(DemoUsersDisabledError):
            seed_demo_users(session)

    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "false")
    get_settings.cache_clear()
    assert seed_demo_main(["--tenant-slug", "default"]) == 1

    # Even when enabled in env, application startup must NEVER implicitly create demo accounts
    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "true")
    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200

    with db_session_factory() as session:
        users = session.scalars(select(User)).all()
        assert users == []

    reset_engine_cache()
    get_settings.cache_clear()


def test_demo_provisioning_rejected_in_production(
    db_url: str,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provisioning is explicitly rejected whenever QUEUEMIND_ENV=production."""
    with db_session_factory() as session:
        seed_database(session)

    monkeypatch.setenv("QUEUEMIND_ENV", "production")
    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "true")
    monkeypatch.setenv("QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION", "true")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", DEMO_TEST_SECRET)
    get_settings.cache_clear()
    reset_engine_cache()

    with db_session_factory() as session:
        with pytest.raises(DemoUsersForbiddenInProductionError):
            seed_demo_users(session)
        assert session.scalars(select(User)).all() == []

    assert seed_demo_main([]) == 1
    reset_engine_cache()
    get_settings.cache_clear()


def test_seed_demo_users_creates_all_five_idempotently_and_preserves_existing(
    demo_ctx: DemoTestContext,
) -> None:
    """Create all 5 accounts idempotently, hash passwords, and never overwrite existing users."""
    expected_roles = {spec.username: spec.role for spec in DEMO_USER_SPECS}
    assert expected_roles == {
        "demo-admin": UserRole.ADMIN,
        "demo-ops": UserRole.OPS_LEAD,
        "demo-manager": UserRole.SUPPORT_MANAGER,
        "demo-agent": UserRole.SUPPORT_AGENT,
        "demo-agent-2": UserRole.SUPPORT_AGENT,
    }

    with demo_ctx.factory() as session:
        first = seed_demo_users(session)
        assert first.tenant_slug == "default"
        assert first.tenant_id == DEFAULT_TENANT_ID
        assert first.created_count == 5
        assert first.existing_count == 0
        assert all(item.status == "created" for item in first.results)

        users = session.scalars(select(User).order_by(User.username.asc())).all()
        assert len(users) == 5
        for user in users:
            assert user.tenant_id == DEFAULT_TENANT_ID
            assert user.role == expected_roles[user.username]
            assert user.password_hash != PUBLIC_DEMO_USER_PASSWORD
            assert user.password_hash.startswith("pbkdf2_sha256$")
            assert verify_password(PUBLIC_DEMO_USER_PASSWORD, user.password_hash) is True

        # Idempotent rerun must report existing and preserve identical user IDs and hashes
        original_hashes = {user.username: user.password_hash for user in users}
        second = seed_demo_users(session)
        assert second.created_count == 0
        assert second.existing_count == 5
        assert all(item.status == "existing" for item in second.results)

        users_after = session.scalars(select(User).order_by(User.username.asc())).all()
        assert len(users_after) == 5
        assert {u.username: u.password_hash for u in users_after} == original_hashes
        assert verify_audit_chain(session, tenant_id=DEFAULT_TENANT_ID).valid is True

    # Every account can authenticate through POST /auth/token
    for username, role in expected_roles.items():
        token = _login(demo_ctx.client, username)
        me = demo_ctx.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["username"] == username
        assert me.json()["role"] == role.value
        assert me.json()["tenant_slug"] == "default"


def test_existing_custom_password_and_role_not_overwritten(
    db_url: str,
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-existing user matching a demo username keeps its custom password and role."""
    monkeypatch.setenv("QUEUEMIND_ENV", "demo")
    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "true")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    get_settings.cache_clear()

    custom_pass = "CustomOperatorSecret!999"
    with db_session_factory() as session:
        seed_database(session)
        existing = create_user(
            session,
            username="demo-admin",
            display_name="Custom Admin",
            password=custom_pass,
            role=UserRole.SUPPORT_MANAGER,
        )
        original_hash = existing.password_hash

        summary = seed_demo_users(session)
        assert summary.created_count == 4
        assert summary.existing_count == 1
        statuses = {r.username: r for r in summary.results}
        assert statuses["demo-admin"].status == "existing"
        assert statuses["demo-admin"].role == UserRole.SUPPORT_MANAGER

        reloaded = session.scalar(select(User).where(User.username == "demo-admin"))
        assert reloaded is not None
        assert reloaded.password_hash == original_hash
        assert reloaded.role == UserRole.SUPPORT_MANAGER
        assert verify_password(custom_pass, reloaded.password_hash) is True
        assert verify_password(PUBLIC_DEMO_USER_PASSWORD, reloaded.password_hash) is False

    get_settings.cache_clear()


def test_demo_users_enforce_rbac_and_tenant_isolation(demo_ctx: DemoTestContext) -> None:
    """Verify agent restrictions, admin permissions, secret omission, and cross-tenant isolation."""
    with demo_ctx.factory() as session:
        seed_demo_users(session)

    admin_token = _login(demo_ctx.client, "demo-admin")
    ops_token = _login(demo_ctx.client, "demo-ops")
    mgr_token = _login(demo_ctx.client, "demo-manager")
    agent1_token = _login(demo_ctx.client, "demo-agent")
    agent2_token = _login(demo_ctx.client, "demo-agent-2")

    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    ops_headers = {"Authorization": f"Bearer {ops_token}"}
    mgr_headers = {"Authorization": f"Bearer {mgr_token}"}
    agent1_headers = {"Authorization": f"Bearer {agent1_token}"}
    agent2_headers = {"Authorization": f"Bearer {agent2_token}"}

    # 1. Support agent restrictions
    assert demo_ctx.client.get("/queue", headers=agent1_headers).status_code == 200
    assert demo_ctx.client.get("/users", headers=agent2_headers).status_code == 403
    assert (
        demo_ctx.client.post(
            "/users",
            headers=agent1_headers,
            json={
                "username": "rogue-user",
                "display_name": "Rogue",
                "password": "StrongPassword!123",
                "role": "admin",
            },
        ).status_code
        == 403
    )
    assert demo_ctx.client.get("/audit/logs", headers=agent1_headers).status_code == 403
    assert demo_ctx.client.get("/audit/verify", headers=agent2_headers).status_code == 403

    # Agent can assess and propose approval, cannot approve or assign
    assess = demo_ctx.client.post("/cases/CASE-0003/assess", headers=agent1_headers)
    assert assess.status_code == 200
    assert (
        demo_ctx.client.post(
            "/cases/CASE-0003/assign",
            headers=agent1_headers,
            json={"assigned_team": "safety_escalation"},
        ).status_code
        == 403
    )
    proposal = demo_ctx.client.post(
        "/cases/CASE-0001/approvals",
        headers=agent1_headers,
        json={
            "action_type": "order_cancellation",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "demo-agent",
        },
    )
    assert proposal.status_code == 201
    approval_id = proposal.json()["id"]
    assert (
        demo_ctx.client.post(
            f"/approvals/{approval_id}/decision",
            headers=agent2_headers,
            json={"decision": "APPROVED"},
        ).status_code
        == 403
    )

    # 2. Manager / Ops / Admin permissions + mock-mode execution + no hash exposure
    directory = demo_ctx.client.get("/users", headers=admin_headers)
    assert directory.status_code == 200
    assert len(directory.json()) == 5
    assert "password_hash" not in directory.text
    assert "pbkdf2_sha256" not in directory.text
    assert PUBLIC_DEMO_USER_PASSWORD not in directory.text

    created_user = demo_ctx.client.post(
        "/users",
        headers=admin_headers,
        json={
            "username": "judge-custom-op",
            "display_name": "Judge Operator",
            "password": "JudgeCustomPassword!123",
            "role": "support_agent",
        },
    )
    assert created_user.status_code == 201
    assert demo_ctx.client.get("/audit/verify", headers=ops_headers).status_code == 200

    approved = demo_ctx.client.post(
        f"/approvals/{approval_id}/decision",
        headers=mgr_headers,
        json={"decision": "APPROVED", "reviewer_comment": "Approved by demo-manager"},
    )
    assert approved.status_code == 200
    executed = demo_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**admin_headers, "Idempotency-Key": "demo-exec-1"},
    )
    assert executed.status_code == 200
    assert executed.json()["response_payload"]["real_side_effect"] is False
    assert executed.json()["response_payload"]["mock_mode"] is True

    # 3. Cross-tenant isolation (default demo users cannot access Tenant B case)
    assert (
        demo_ctx.client.get(
            f"/cases/{demo_ctx.tenant_b_case_id}",
            headers=admin_headers,
        ).status_code
        == 404
    )
    assert (
        demo_ctx.client.get(
            f"/cases/{demo_ctx.tenant_b_case_id}",
            headers=agent1_headers,
        ).status_code
        == 404
    )


def test_cli_subprocess_uses_configured_database_url(tmp_path: Path) -> None:
    """CLI entrypoint obeys DATABASE_URL/QUEUEMIND_ENABLE_DEMO_USERS without SQLite hardcoding."""
    db_file = tmp_path / "cli_demo.db"
    db_url = f"sqlite:///{db_file}"
    env = {
        **os.environ,
        "QUEUEMIND_DATABASE_URL": db_url,
        "QUEUEMIND_ENV": "demo",
        "QUEUEMIND_ENABLE_DEMO_USERS": "true",
    }

    subprocess.run([sys.executable, "-m", "scripts.init_db"], check=True, env=env)
    subprocess.run([sys.executable, "-m", "scripts.seed"], check=True, env=env)

    first = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_users"],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    assert "created=5, existing=0" in first.stdout
    assert PUBLIC_DEMO_USER_PASSWORD not in first.stdout

    second = subprocess.run(
        [sys.executable, "-m", "scripts.seed_demo_users"],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    assert "created=0, existing=5" in second.stdout


def test_demo_env_preserves_strong_secret_and_prod_rejects_flag(
    db_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public demo mode still requires >=32-char JWT secret; prod fails closed if flag set."""
    monkeypatch.setenv("QUEUEMIND_ENV", "demo")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", db_url)
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", "short-secret")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="QUEUEMIND_AUTH_SECRET"):
        get_settings().validate_production_settings()

    monkeypatch.setenv("QUEUEMIND_ENV", "production")
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", DEMO_TEST_SECRET)
    monkeypatch.setenv("QUEUEMIND_ENABLE_DEMO_USERS", "true")
    monkeypatch.setenv("QUEUEMIND_ALLOW_SQLITE_IN_PRODUCTION", "true")
    get_settings.cache_clear()
    with pytest.raises(ValueError, match="QUEUEMIND_ENABLE_DEMO_USERS=true is forbidden"):
        get_settings().validate_production_settings()

    get_settings.cache_clear()
