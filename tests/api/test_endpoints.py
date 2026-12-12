"""Integration tests for QueueMind FastAPI endpoints."""

from collections.abc import Generator
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.db.session import get_db
from queuemind.enums import UserRole
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@dataclass
class AuthenticatedTestClients:
    """Provides authenticated TestClient plus per-role headers."""

    client: TestClient
    agent_headers: dict[str, str]
    approver_headers: dict[str, str]


@pytest.fixture()
def api_client(
    db_session_factory: sessionmaker[Session],
) -> Generator[AuthenticatedTestClients, None, None]:
    """Provide a FastAPI TestClient wired to the isolated temporary SQLite database."""
    with db_session_factory() as seed_session:
        seed_database(seed_session)
        agent_user = create_user(
            seed_session,
            username="test-agent",
            display_name="Test Support Agent",
            password="agent-password-123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops_user = create_user(
            seed_session,
            username="ops-lead",
            display_name="Test Ops Lead",
            password="ops-password-123",
            role=UserRole.OPS_LEAD,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        session = db_session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    agent_token = create_access_token(
        user_id=agent_user.id,
        tenant_id=agent_user.tenant_id,
        username=agent_user.username,
        role=agent_user.role,
    )
    ops_token = create_access_token(
        user_id=ops_user.id,
        tenant_id=ops_user.tenant_id,
        username=ops_user.username,
        role=ops_user.role,
    )
    with TestClient(app) as client:
        client.headers.update({"Authorization": f"Bearer {agent_token}"})
        yield AuthenticatedTestClients(
            client=client,
            agent_headers={"Authorization": f"Bearer {agent_token}"},
            approver_headers={"Authorization": f"Bearer {ops_token}"},
        )


def test_health_and_cases_endpoints(api_client: AuthenticatedTestClients) -> None:
    health = api_client.client.get("/health")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "service": "queuemind-api",
        "database_connected": True,
    }

    cases_resp = api_client.client.get("/cases")
    assert cases_resp.status_code == 200
    cases = cases_resp.json()
    assert len(cases) == 7

    filtered = api_client.client.get("/cases", params={"priority": "P0_CRITICAL"})
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["case_reference"] == "CASE-0003"


def test_case_details_messages_and_404(api_client: AuthenticatedTestClients) -> None:
    detail = api_client.client.get("/cases/CASE-0001")
    assert detail.status_code == 200
    data = detail.json()
    assert data["customer"]["display_name"] == "Arun Prakash"
    assert len(data["messages"]) == 2

    msgs = api_client.client.get("/cases/CASE-0001/messages")
    assert msgs.status_code == 200
    ordered = msgs.json()
    assert ordered[0]["relationship_type"] == "PRIMARY"
    assert ordered[1]["relationship_type"] == "FOLLOW_UP"
    assert ordered[1]["message"]["raw_text"] == "Forget it. Cancel the order and refund me."

    missing = api_client.client.get("/cases/CASE-9999")
    assert missing.status_code == 404


def test_assess_endpoint_benchmark_and_priority_queue(
    api_client: AuthenticatedTestClients,
) -> None:
    for ref in [f"CASE-000{i}" for i in range(1, 8)]:
        resp = api_client.client.post(f"/cases/{ref}/assess")
        assert resp.status_code == 200

    queue_resp = api_client.client.get("/queue")
    assert queue_resp.status_code == 200
    queue = queue_resp.json()
    assert len(queue) == 7

    # P0 Lakshmi must be first; P4 Sunita must be last
    assert queue[0]["case"]["case_reference"] == "CASE-0003"
    assert queue[0]["case"]["priority"] == "P0_CRITICAL"
    assert queue[-1]["case"]["case_reference"] == "CASE-0006"
    assert queue[-1]["case"]["priority"] == "P4_LOW"

    # P1 cases (Legal & Fraud) come before P2 and P3
    p1_refs = {item["case"]["case_reference"] for item in queue[1:3]}
    assert p1_refs == {"CASE-0005", "CASE-0007"}

    assessments = api_client.client.get("/cases/CASE-0003/assessments")
    assert assessments.status_code == 200
    assert len(assessments.json()) >= 2

    summary = api_client.client.get("/analytics/summary")
    assert summary.status_code == 200
    s_data = summary.json()
    assert s_data["total_cases"] == 7
    assert s_data["total_messages"] == 8
    assert s_data["by_priority"]["P0_CRITICAL"] == 1
    assert s_data["by_priority"]["P1_HIGH"] == 2
    assert s_data["requires_human_review_count"] == 3


def test_approval_persistence_lifecycle(api_client: AuthenticatedTestClients) -> None:
    create_resp = api_client.client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213", "reason": "Customer requested"},
            "requested_by": "queuemind-operations-agent",
        },
        headers=api_client.agent_headers,
    )
    assert create_resp.status_code == 201
    approval = create_resp.json()
    assert approval["status"] == "PENDING"

    decide_resp = api_client.client.post(
        f"/approvals/{approval['id']}/decision",
        json={
            "decision": "APPROVED",
            "reviewed_by": "ops-lead",
            "reviewer_comment": "Verified order eligibility",
        },
        headers=api_client.approver_headers,
    )
    assert decide_resp.status_code == 200
    assert decide_resp.json()["status"] == "APPROVED"

    # Second decision on already-settled approval returns 409 Conflict
    conflict = api_client.client.post(
        f"/approvals/{approval['id']}/decision",
        json={"decision": "REJECTED", "reviewed_by": "ops-lead"},
        headers=api_client.approver_headers,
    )
    assert conflict.status_code == 409
