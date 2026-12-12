"""Security, RBAC, rate-limiting, secret-redaction, and multi-tenant isolation tests."""

from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.models import AuditLog, Case, CaseMessage, ComplaintMessage, Customer, Tenant
from queuemind.db.session import DEFAULT_TENANT_ID, get_db
from queuemind.enums import CaseCategory, CaseStatus, Channel, Priority, RelationshipType, UserRole
from queuemind.observability.logging import sanitize_log_text
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@dataclass
class MultiTenantContext:
    client: TestClient
    factory: sessionmaker[Session]
    tenant_b_id: str
    tenant_b_case_id: str
    agent_a_token: str
    manager_a_token: str
    admin_a_token: str
    admin_b_token: str


@pytest.fixture()
def sec_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[MultiTenantContext, None, None]:
    tenant_b_uuid = uuid4()
    with db_session_factory() as session:
        seed_database(session)
        tenant_b = Tenant(id=tenant_b_uuid, slug="tenant-b", name="Tenant B Org", is_active=True)
        session.add(tenant_b)
        session.flush()

        cust_b = Customer(tenant_id=tenant_b_uuid, display_name="Tenant B Customer")
        session.add(cust_b)
        session.flush()

        now = datetime.now(UTC)
        msg_b = ComplaintMessage(
            tenant_id=tenant_b_uuid,
            channel=Channel.EMAIL,
            customer_id=cust_b.id,
            sender_name="Tenant B Customer",
            raw_text="Tenant B confidential sparking appliance report",
            received_at=now,
        )
        session.add(msg_b)
        session.flush()

        case_b = Case(
            tenant_id=tenant_b_uuid,
            case_reference="CASE-B-0001",
            customer_id=cust_b.id,
            title="Tenant B Confidential Case",
            description="Must never leak to Default Tenant",
            category=CaseCategory.PRODUCT_SAFETY,
            status=CaseStatus.NEW,
            priority=Priority.P0_CRITICAL,
            first_received_at=now,
            last_received_at=now,
        )
        session.add(case_b)
        session.flush()
        session.add(
            CaseMessage(
                case_id=case_b.id,
                message_id=msg_b.id,
                linked_at=now,
                relationship_type=RelationshipType.PRIMARY,
            )
        )
        session.commit()
        case_b_id = str(case_b.id)

        agent_a = create_user(
            session,
            username="sec-agent-a",
            display_name="Agent A",
            password="PasswordA!123",
            role=UserRole.SUPPORT_AGENT,
            tenant_id=DEFAULT_TENANT_ID,
        )
        manager_a = create_user(
            session,
            username="sec-mgr-a",
            display_name="Manager A",
            password="PasswordM!123",
            role=UserRole.SUPPORT_MANAGER,
            tenant_id=DEFAULT_TENANT_ID,
        )
        admin_a = create_user(
            session,
            username="sec-admin-a",
            display_name="Admin A",
            password="PasswordAd!123",
            role=UserRole.ADMIN,
            tenant_id=DEFAULT_TENANT_ID,
        )
        admin_b = create_user(
            session,
            username="sec-admin-b",
            display_name="Admin B",
            password="PasswordAdB!123",
            role=UserRole.ADMIN,
            tenant_id=tenant_b_uuid,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        s = db_session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield MultiTenantContext(
            client=client,
            factory=db_session_factory,
            tenant_b_id=str(tenant_b_uuid),
            tenant_b_case_id=case_b_id,
            agent_a_token=create_access_token(
                user_id=agent_a.id,
                tenant_id=agent_a.tenant_id,
                username=agent_a.username,
                role=agent_a.role,
            ),
            manager_a_token=create_access_token(
                user_id=manager_a.id,
                tenant_id=manager_a.tenant_id,
                username=manager_a.username,
                role=manager_a.role,
            ),
            admin_a_token=create_access_token(
                user_id=admin_a.id,
                tenant_id=admin_a.tenant_id,
                username=admin_a.username,
                role=admin_a.role,
            ),
            admin_b_token=create_access_token(
                user_id=admin_b.id,
                tenant_id=admin_b.tenant_id,
                username=admin_b.username,
                role=admin_b.role,
            ),
        )


def test_unauthenticated_requests_rejected_401(sec_ctx: MultiTenantContext) -> None:
    for method, path in (
        ("GET", "/cases"),
        ("GET", "/cases/CASE-0001"),
        ("POST", "/cases/CASE-0001/assess"),
        ("GET", "/queue"),
        ("GET", "/analytics/summary"),
        ("GET", "/metrics"),
        ("GET", "/audit/verify"),
        ("GET", "/auth/me"),
    ):
        resp = sec_ctx.client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"


def test_login_expired_and_tampered_tokens(sec_ctx: MultiTenantContext) -> None:
    bad_login = sec_ctx.client.post(
        "/auth/token",
        json={"username": "sec-agent-a", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    good_login = sec_ctx.client.post(
        "/auth/token",
        json={"username": "sec-agent-a", "password": "PasswordA!123"},
    )
    assert good_login.status_code == 200
    token_data = good_login.json()
    assert "password_hash" not in token_data["user"]

    me = sec_ctx.client.get(
        "/auth/me", headers={"Authorization": f"Bearer {token_data['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["role"] == "support_agent"

    # Expired token
    expired = create_access_token(
        user_id=uuid4(),
        tenant_id=DEFAULT_TENANT_ID,
        username="sec-agent-a",
        role=UserRole.ADMIN,
        ttl_seconds=-60,
        now=datetime.now(UTC) - timedelta(minutes=5),
    )
    assert (
        sec_ctx.client.get("/cases", headers={"Authorization": f"Bearer {expired}"}).status_code
        == 401
    )

    # Tampered token signature
    tampered = token_data["access_token"][:-4] + "XXXX"
    assert (
        sec_ctx.client.get("/cases", headers={"Authorization": f"Bearer {tampered}"}).status_code
        == 401
    )


def test_role_escalation_and_user_provisioning_rbac(sec_ctx: MultiTenantContext) -> None:
    # Support agent cannot create users (403)
    agent_create_user = sec_ctx.client.post(
        "/users",
        json={
            "username": "rogue-admin",
            "display_name": "Rogue",
            "password": "Password1234",
            "role": "admin",
        },
        headers={"Authorization": f"Bearer {sec_ctx.agent_a_token}"},
    )
    assert agent_create_user.status_code == 403

    # Support agent cannot approve actions even if spoofing reviewer_role="admin" in JSON
    req = sec_ctx.client.post(
        "/cases/CASE-0001/approvals",
        json={"action_type": "ORDER_CANCELLATION", "proposed_action": {"order_reference": "88213"}},
        headers={"Authorization": f"Bearer {sec_ctx.agent_a_token}"},
    )
    assert req.status_code == 201
    approval_id = req.json()["id"]

    escalate = sec_ctx.client.post(
        f"/approvals/{approval_id}/decision",
        json={
            "decision": "APPROVED",
            "reviewed_by": "sec-admin-a",
            "reviewer_role": "admin",
        },
        headers={"Authorization": f"Bearer {sec_ctx.agent_a_token}"},
    )
    assert escalate.status_code == 403


def test_cross_tenant_idor_blocked(sec_ctx: MultiTenantContext) -> None:
    # Tenant A listing/queue must not show Tenant B's CASE-B-0001
    cases_a = sec_ctx.client.get(
        "/cases", headers={"Authorization": f"Bearer {sec_ctx.admin_a_token}"}
    ).json()
    assert all(c["case_reference"] != "CASE-B-0001" for c in cases_a)

    # Tenant A direct UUID lookup against Tenant B case must return 404 and log block
    idor = sec_ctx.client.get(
        f"/cases/{sec_ctx.tenant_b_case_id}",
        headers={"Authorization": f"Bearer {sec_ctx.admin_a_token}"},
    )
    assert idor.status_code == 404

    # Tenant B admin creates an approval in Tenant B; Tenant A manager cannot decide it
    req_b = sec_ctx.client.post(
        f"/cases/{sec_ctx.tenant_b_case_id}/approvals",
        json={"action_type": "REFUND_EXECUTION", "proposed_action": {"amount": 500}},
        headers={"Authorization": f"Bearer {sec_ctx.admin_b_token}"},
    )
    assert req_b.status_code == 201
    approval_b_id = req_b.json()["id"]

    cross_decide = sec_ctx.client.post(
        f"/approvals/{approval_b_id}/decision",
        json={"decision": "APPROVED"},
        headers={"Authorization": f"Bearer {sec_ctx.manager_a_token}"},
    )
    assert cross_decide.status_code == 404

    with sec_ctx.factory() as s:
        blocked = s.scalars(
            select(AuditLog).where(AuditLog.action == "CROSS_TENANT_ACCESS_BLOCKED")
        ).all()
        assert len(blocked) >= 2


def test_rate_limiting_and_payload_size_limit(
    sec_ctx: MultiTenantContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUEUEMIND_AUTH_RATE_LIMIT_REQUESTS", "3")
    monkeypatch.setenv("QUEUEMIND_MAX_REQUEST_BYTES", "1024")
    get_settings.cache_clear()
    sec_ctx.client.app.state.rate_limiter.clear()  # type: ignore[union-attr]

    try:
        # Payload size > 1024 bytes rejected with 413
        oversized = sec_ctx.client.post(
            "/cases/CASE-0001/approvals",
            json={
                "action_type": "ORDER_CANCELLATION",
                "proposed_action": {"padding": "x" * 2048},
            },
            headers={"Authorization": f"Bearer {sec_ctx.agent_a_token}"},
        )
        assert oversized.status_code == 413

        # 4th login attempt triggers 429 + Retry-After
        for _ in range(3):
            r = sec_ctx.client.post(
                "/auth/token", json={"username": "sec-agent-a", "password": "wrong"}
            )
            assert r.status_code == 401
        limited = sec_ctx.client.post(
            "/auth/token", json={"username": "sec-agent-a", "password": "wrong"}
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
    finally:
        get_settings.cache_clear()


def test_secret_redaction_in_log_sanitizer() -> None:
    sample = (
        "Authorization=Bearer eyJhbGciOiJIUzI1NiJ9.secret "
        "openrouter=sk-or-v1-abc123456789 "
        "dsn=postgresql+psycopg://queuemind:supersecret@db:5432/queuemind"
    )
    cleaned = sanitize_log_text(sample)
    assert "supersecret" not in cleaned
    assert "sk-or-v1-" not in cleaned
    assert "eyJhbGciOiJIUzI1NiJ9" not in cleaned
