"""Functional, RBAC, concurrency, and cross-tenant IDOR tests for Stage 1 endpoints."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.db.models import AuditLog, Case, CaseMessage, ComplaintMessage, Customer, Tenant
from queuemind.db.session import DEFAULT_TENANT_ID, get_db
from queuemind.enums import (
    ApprovalStatus,
    CaseCategory,
    CaseStatus,
    Channel,
    ExternalActionStatus,
    Priority,
    RelationshipType,
    UserRole,
)
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@dataclass
class Stage1Ctx:
    client: TestClient
    factory: sessionmaker[Session]
    agent_a_hdr: dict[str, str]
    manager_a_hdr: dict[str, str]
    ops_a_hdr: dict[str, str]
    admin_a_hdr: dict[str, str]
    admin_b_hdr: dict[str, str]
    tenant_b_case_id: str


@pytest.fixture()
def s1_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[Stage1Ctx, None, None]:
    tenant_b_id = uuid4()
    with db_session_factory() as s:
        seed_database(s)
        s.add(Tenant(id=tenant_b_id, slug="tenant-b", name="Tenant B", is_active=True))
        s.flush()

        cust_b = Customer(tenant_id=tenant_b_id, display_name="Tenant B Buyer")
        s.add(cust_b)
        s.flush()

        now = datetime.now(UTC)
        msg_b = ComplaintMessage(
            tenant_id=tenant_b_id,
            channel=Channel.EMAIL,
            customer_id=cust_b.id,
            sender_name="Tenant B Buyer",
            raw_text="Tenant B confidential refund claim",
            received_at=now,
        )
        s.add(msg_b)
        s.flush()

        case_b = Case(
            tenant_id=tenant_b_id,
            case_reference="CASE-B-0001",
            customer_id=cust_b.id,
            title="Tenant B Case",
            description="Isolated tenant case",
            category=CaseCategory.REFUND,
            status=CaseStatus.NEW,
            priority=Priority.P3_NORMAL,
            first_received_at=now,
            last_received_at=now,
        )
        s.add(case_b)
        s.flush()
        s.add(
            CaseMessage(
                case_id=case_b.id,
                message_id=msg_b.id,
                linked_at=now,
                relationship_type=RelationshipType.PRIMARY,
            )
        )
        s.commit()
        case_b_id = str(case_b.id)

        agent_a = create_user(
            s,
            username="s1-agent-a",
            display_name="Agent A",
            password="PasswordA!123",
            role=UserRole.SUPPORT_AGENT,
            tenant_id=DEFAULT_TENANT_ID,
        )
        manager_a = create_user(
            s,
            username="s1-mgr-a",
            display_name="Manager A",
            password="PasswordM!123",
            role=UserRole.SUPPORT_MANAGER,
            tenant_id=DEFAULT_TENANT_ID,
        )
        ops_a = create_user(
            s,
            username="s1-ops-a",
            display_name="Ops A",
            password="PasswordO!123",
            role=UserRole.OPS_LEAD,
            tenant_id=DEFAULT_TENANT_ID,
        )
        admin_a = create_user(
            s,
            username="s1-admin-a",
            display_name="Admin A",
            password="PasswordAd!123",
            role=UserRole.ADMIN,
            tenant_id=DEFAULT_TENANT_ID,
        )
        inactive_a = create_user(
            s,
            username="s1-inactive-a",
            display_name="Inactive A",
            password="PasswordIn!123",
            role=UserRole.SUPPORT_AGENT,
            tenant_id=DEFAULT_TENANT_ID,
        )
        inactive_a.is_active = False
        s.commit()

        admin_b = create_user(
            s,
            username="s1-admin-b",
            display_name="Admin B",
            password="PasswordAdB!123",
            role=UserRole.ADMIN,
            tenant_id=tenant_b_id,
        )

    def _hdr(u) -> dict[str, str]:
        tok = create_access_token(
            user_id=u.id, tenant_id=u.tenant_id, username=u.username, role=u.role
        )
        return {"Authorization": f"Bearer {tok}"}

    app = create_app()

    def _db() -> Generator[Session, None, None]:
        s = db_session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _db
    with TestClient(app) as client:
        yield Stage1Ctx(
            client=client,
            factory=db_session_factory,
            agent_a_hdr=_hdr(agent_a),
            manager_a_hdr=_hdr(manager_a),
            ops_a_hdr=_hdr(ops_a),
            admin_a_hdr=_hdr(admin_a),
            admin_b_hdr=_hdr(admin_b),
            tenant_b_case_id=case_b_id,
        )


def test_approvals_inbox_filtering_pagination_execution_and_tenancy(s1_ctx: Stage1Ctx) -> None:
    assert s1_ctx.client.get("/approvals").status_code == 401

    a1 = s1_ctx.client.post(
        "/cases/CASE-0001/approvals",
        json={"action_type": "order_cancellation", "proposed_action": {"order_reference": "88213"}},
        headers=s1_ctx.agent_a_hdr,
    ).json()
    a2 = s1_ctx.client.post(
        "/cases/CASE-0004/approvals",
        json={"action_type": "refund", "proposed_action": {"amount": 2499}},
        headers=s1_ctx.agent_a_hdr,
    ).json()
    # Tenant B approval must never appear in Tenant A inbox
    s1_ctx.client.post(
        f"/cases/{s1_ctx.tenant_b_case_id}/approvals",
        json={"action_type": "refund", "proposed_action": {"amount": 999}},
        headers=s1_ctx.admin_b_hdr,
    )

    # Approve and mock-execute a2
    s1_ctx.client.post(
        f"/approvals/{a2['id']}/decision",
        json={"decision": "APPROVED"},
        headers=s1_ctx.manager_a_hdr,
    )
    s1_ctx.client.post(
        f"/approvals/{a2['id']}/execute",
        headers={**s1_ctx.manager_a_hdr, "Idempotency-Key": "s1-exec-1"},
    )

    all_a = s1_ctx.client.get("/approvals", headers=s1_ctx.agent_a_hdr)
    assert all_a.status_code == 200
    items = all_a.json()
    assert len(items) == 2
    # Newest first (a2 before a1)
    assert items[0]["approval"]["id"] == a2["id"]
    assert items[0]["case_reference"] == "CASE-0004"
    assert items[0]["execution"]["status"] == ExternalActionStatus.EXECUTION_SUCCEEDED.value
    assert items[1]["approval"]["id"] == a1["id"]
    assert items[1]["execution"] is None

    pending = s1_ctx.client.get(
        "/approvals", params={"status": ApprovalStatus.PENDING.value}, headers=s1_ctx.agent_a_hdr
    ).json()
    assert len(pending) == 1
    assert pending[0]["approval"]["id"] == a1["id"]

    page = s1_ctx.client.get(
        "/approvals", params={"limit": 1, "offset": 1}, headers=s1_ctx.agent_a_hdr
    ).json()
    assert len(page) == 1
    assert page[0]["approval"]["id"] == a1["id"]


def test_audit_endpoints_rbac_filtering_and_tenancy(s1_ctx: Stage1Ctx) -> None:
    # Tenant A agent can inspect case audit chronologically
    case_audit = s1_ctx.client.get("/cases/CASE-0003/audit", headers=s1_ctx.agent_a_hdr)
    assert case_audit.status_code == 200
    rows = case_audit.json()
    assert len(rows) >= 1
    assert rows[0]["sequence_number"] is not None
    assert rows[0]["record_hash"] is not None
    assert rows[0]["prev_hash"] is not None

    # Cross-tenant case audit blocked (404)
    cross_audit = s1_ctx.client.get(
        f"/cases/{s1_ctx.tenant_b_case_id}/audit", headers=s1_ctx.admin_a_hdr
    )
    assert cross_audit.status_code == 404

    # Global /audit/logs restricted to ops_lead and admin
    assert s1_ctx.client.get("/audit/logs", headers=s1_ctx.agent_a_hdr).status_code == 403
    assert s1_ctx.client.get("/audit/logs", headers=s1_ctx.manager_a_hdr).status_code == 403

    ops_logs = s1_ctx.client.get(
        "/audit/logs", params={"limit": 5, "offset": 0}, headers=s1_ctx.ops_a_hdr
    )
    assert ops_logs.status_code == 200
    data = ops_logs.json()
    assert data["total"] >= 7
    assert len(data["items"]) <= 5
    # Verify Tenant B ID never appears in Tenant A global logs
    assert all(item["tenant_id"] == str(DEFAULT_TENANT_ID) for item in data["items"])

    # Cross-tenant case_id filter returns zero results
    foreign_filter = s1_ctx.client.get(
        "/audit/logs",
        params={"case_id": s1_ctx.tenant_b_case_id},
        headers=s1_ctx.admin_a_hdr,
    ).json()
    assert foreign_filter["total"] == 0
    assert foreign_filter["items"] == []

    # Action + actor filter works
    filtered = s1_ctx.client.get(
        "/audit/logs",
        params={"action": "CROSS_TENANT_ACCESS_BLOCKED", "actor_id": "s1-admin-a"},
        headers=s1_ctx.admin_a_hdr,
    ).json()
    assert filtered["total"] >= 1


def test_case_assignment_validation_rbac_tenancy_and_priority_preservation(
    s1_ctx: Stage1Ctx,
) -> None:
    # Unauthenticated & support_agent forbidden
    assert (
        s1_ctx.client.post(
            "/cases/CASE-0003/assign",
            json={"assigned_team": "safety_escalation", "assigned_agent": "s1-agent-a"},
        ).status_code
        == 401
    )
    assert (
        s1_ctx.client.post(
            "/cases/CASE-0003/assign",
            json={"assigned_team": "safety_escalation", "assigned_agent": "s1-agent-a"},
            headers=s1_ctx.agent_a_hdr,
        ).status_code
        == 403
    )

    # Empty body rejected (400)
    assert (
        s1_ctx.client.post(
            "/cases/CASE-0003/assign", json={}, headers=s1_ctx.manager_a_hdr
        ).status_code
        == 400
    )

    # Unknown team rejected (422)
    assert (
        s1_ctx.client.post(
            "/cases/CASE-0003/assign",
            json={"assigned_team": "not_a_real_team"},
            headers=s1_ctx.manager_a_hdr,
        ).status_code
        == 422
    )

    # Cross-tenant user rejected (404 + audited)
    cross_user = s1_ctx.client.post(
        "/cases/CASE-0003/assign",
        json={"assigned_agent": "s1-admin-b"},
        headers=s1_ctx.manager_a_hdr,
    )
    assert cross_user.status_code == 404

    # Inactive user in same tenant rejected (400)
    inactive = s1_ctx.client.post(
        "/cases/CASE-0003/assign",
        json={"assigned_agent": "s1-inactive-a"},
        headers=s1_ctx.manager_a_hdr,
    )
    assert inactive.status_code == 400

    # Cross-tenant case target rejected (404)
    assert (
        s1_ctx.client.post(
            f"/cases/{s1_ctx.tenant_b_case_id}/assign",
            json={"assigned_agent": "s1-agent-a"},
            headers=s1_ctx.admin_a_hdr,
        ).status_code
        == 404
    )

    # Valid manager assignment succeeds and preserves P0_CRITICAL
    ok = s1_ctx.client.post(
        "/cases/CASE-0003/assign",
        json={"assigned_team": "safety_escalation", "assigned_agent": "s1-agent-a"},
        headers=s1_ctx.manager_a_hdr,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["assigned_team"] == "safety_escalation"
    assert body["assigned_agent"] == "s1-agent-a"
    assert body["priority"] == Priority.P0_CRITICAL.value

    with s1_ctx.factory() as s:
        events = s.scalars(
            select(AuditLog).where(AuditLog.action == "CASE_ASSIGNED")
        ).all()
        assert len(events) == 1
        blocked = s.scalars(
            select(AuditLog).where(AuditLog.action == "CASE_ASSIGN_CROSS_TENANT_BLOCKED")
        ).all()
        assert len(blocked) == 1

    # Concurrent assignment updates complete cleanly without errors or priority drift
    def _assign_worker(idx: int) -> int:
        team = "safety_escalation" if idx % 2 == 0 else "triage"
        agent = "s1-agent-a" if idx % 2 == 0 else "s1-mgr-a"
        resp = s1_ctx.client.post(
            "/cases/CASE-0003/assign",
            json={"assigned_team": team, "assigned_agent": agent},
            headers=s1_ctx.manager_a_hdr,
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assign_codes = list(pool.map(_assign_worker, range(4)))
    assert all(code == 200 for code in assign_codes)
    refreshed = s1_ctx.client.get("/cases/CASE-0003", headers=s1_ctx.agent_a_hdr).json()
    assert refreshed["case"]["priority"] == Priority.P0_CRITICAL.value


def test_case_status_transitions_rbac_priority_guard_and_concurrency(s1_ctx: Stage1Ctx) -> None:
    # Cannot tamper with priority via extra field
    extra_prio = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "TRIAGED", "priority": "P4_LOW"},
        headers=s1_ctx.agent_a_hdr,
    )
    assert extra_prio.status_code == 422

    # Support agent can move P0_CRITICAL to TRIAGED / IN_PROGRESS
    triaged = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "TRIAGED", "reason": "Confirmed safety hazard queue"},
        headers=s1_ctx.agent_a_hdr,
    )
    assert triaged.status_code == 200
    assert triaged.json()["priority"] == Priority.P0_CRITICAL.value

    # Support agent CANNOT resolve or close P0_CRITICAL (403 + audit)
    agent_close = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "CLOSED", "reason": "Trying unauthorized closure"},
        headers=s1_ctx.agent_a_hdr,
    )
    assert agent_close.status_code == 403

    # Manager closing P0 without reason fails (400)
    no_reason = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "CLOSED", "reason": "   "},
        headers=s1_ctx.manager_a_hdr,
    )
    assert no_reason.status_code == 400

    # Concurrent status transitions from TRIAGED -> ESCALATED -> only ONE winner
    def _transition(idx: int) -> int:
        target = "IN_PROGRESS" if idx % 2 == 0 else "ESCALATED"
        r = s1_ctx.client.post(
            "/cases/CASE-0003/status",
            json={"status": target, "expected_status": "TRIAGED", "reason": "Concurrent check"},
            headers=s1_ctx.manager_a_hdr,
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        codes = list(pool.map(_transition, range(4)))
    assert codes.count(200) == 1
    assert codes.count(409) == 3

    # Manager closes P0 case cleanly -> sets resolved_at and blocks reopening
    closed = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "CLOSED", "reason": "Specialist handled offline and confirmed safe"},
        headers=s1_ctx.manager_a_hdr,
    )
    assert closed.status_code == 200
    assert closed.json()["resolved_at"] is not None

    reopen = s1_ctx.client.post(
        "/cases/CASE-0003/status",
        json={"status": "IN_PROGRESS", "reason": "Attempt silent reopen"},
        headers=s1_ctx.admin_a_hdr,
    )
    assert reopen.status_code == 409

    # Cannot reassign CLOSED case
    assign_closed = s1_ctx.client.post(
        "/cases/CASE-0003/assign",
        json={"assigned_agent": "s1-agent-a"},
        headers=s1_ctx.manager_a_hdr,
    )
    assert assign_closed.status_code == 409

    # Cross-tenant status update returns 404
    assert (
        s1_ctx.client.post(
            f"/cases/{s1_ctx.tenant_b_case_id}/status",
            json={"status": "TRIAGED"},
            headers=s1_ctx.admin_a_hdr,
        ).status_code
        == 404
    )

    # Low-severity P4_LOW case CAN be resolved by support_agent
    p4_resolved = s1_ctx.client.post(
        "/cases/CASE-0006/status",
        json={"status": "RESOLVED", "reason": "Provided remote pairing steps"},
        headers=s1_ctx.agent_a_hdr,
    )
    assert p4_resolved.status_code == 200
    assert p4_resolved.json()["resolved_at"] is not None


def test_user_directory_rbac_and_safety(s1_ctx: Stage1Ctx) -> None:
    assert s1_ctx.client.get("/users").status_code == 401
    assert s1_ctx.client.get("/users", headers=s1_ctx.agent_a_hdr).status_code == 403

    for hdr in (s1_ctx.manager_a_hdr, s1_ctx.ops_a_hdr, s1_ctx.admin_a_hdr):
        resp = s1_ctx.client.get("/users", headers=hdr)
        assert resp.status_code == 200
        users = resp.json()
        assert len(users) == 5
        assert all(u["tenant_id"] == str(DEFAULT_TENANT_ID) for u in users)
        assert all("password_hash" not in u for u in users)

    active_agents = s1_ctx.client.get(
        "/users",
        params={"role": "support_agent", "is_active": "true"},
        headers=s1_ctx.manager_a_hdr,
    ).json()
    assert [u["username"] for u in active_agents] == ["s1-agent-a"]


def test_queue_filtering_and_search(s1_ctx: Stage1Ctx) -> None:
    # Backward-compatible unfiltered call
    full = s1_ctx.client.get("/queue", headers=s1_ctx.agent_a_hdr)
    assert full.status_code == 200
    assert len(full.json()) == 7

    # Filter by priority & category
    p1_fraud = s1_ctx.client.get(
        "/queue",
        params={"priority": "P1_HIGH", "category": "FRAUD"},
        headers=s1_ctx.agent_a_hdr,
    ).json()
    assert [i["case"]["case_reference"] for i in p1_fraud] == ["CASE-0005"]

    # Search by order reference & customer name (plus wildcard escaping check)
    by_order = s1_ctx.client.get(
        "/queue", params={"search": "88213"}, headers=s1_ctx.agent_a_hdr
    ).json()
    assert [i["case"]["case_reference"] for i in by_order] == ["CASE-0001"]

    by_customer = s1_ctx.client.get(
        "/queue", params={"search": "lakshmi"}, headers=s1_ctx.agent_a_hdr
    ).json()
    assert [i["case"]["case_reference"] for i in by_customer] == ["CASE-0003"]

    wildcard_safe = s1_ctx.client.get(
        "/queue", params={"search": "%"}, headers=s1_ctx.agent_a_hdr
    ).json()
    assert wildcard_safe == []
