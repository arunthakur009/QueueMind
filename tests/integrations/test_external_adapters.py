"""Tests for safe external action adapters and approval->execution lifecycle."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.db.models import AuditLog, ExternalActionExecution
from queuemind.db.session import get_db
from queuemind.enums import ApprovalStatus, ExternalActionStatus, UserRole
from queuemind.integrations.mocks import (
    MockOrderManagementAdapter,
    MockPaymentRefundAdapter,
    MockSocialResponseAdapter,
)
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@dataclass
class IntegrationTestCtx:
    client: TestClient
    factory: sessionmaker[Session]
    agent_headers: dict[str, str]
    manager_headers: dict[str, str]


@pytest.fixture()
def int_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[IntegrationTestCtx, None, None]:
    with db_session_factory() as session:
        seed_database(session)
        agent = create_user(
            session,
            username="int-agent",
            display_name="Integration Agent",
            password="PasswordAgent123",
            role=UserRole.SUPPORT_AGENT,
        )
        manager = create_user(
            session,
            username="int-manager",
            display_name="Integration Manager",
            password="PasswordMgr123",
            role=UserRole.SUPPORT_MANAGER,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        s = db_session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    agent_token = create_access_token(
        user_id=agent.id, tenant_id=agent.tenant_id, username=agent.username, role=agent.role
    )
    manager_token = create_access_token(
        user_id=manager.id,
        tenant_id=manager.tenant_id,
        username=manager.username,
        role=manager.role,
    )
    with TestClient(app) as client:
        yield IntegrationTestCtx(
            client=client,
            factory=db_session_factory,
            agent_headers={"Authorization": f"Bearer {agent_token}"},
            manager_headers={"Authorization": f"Bearer {manager_token}"},
        )


def test_full_lifecycle_pending_approved_executed_idempotent(int_ctx: IntegrationTestCtx) -> None:
    # 1. Recommendation / Approval requested (PENDING)
    req = int_ctx.client.post(
        "/cases/CASE-0004/approvals",
        json={
            "action_type": "refund",
            "proposed_action": {"order_reference": "ORD-004", "amount": 2499, "currency": "INR"},
        },
        headers=int_ctx.agent_headers,
    )
    assert req.status_code == 201
    approval_id = req.json()["id"]
    assert req.json()["status"] == ApprovalStatus.PENDING.value

    # Cannot execute while still PENDING (409)
    premature = int_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-pending-1"},
    )
    assert premature.status_code == 409

    # 2. Approval granted (still NOT executed)
    decide = int_ctx.client.post(
        f"/approvals/{approval_id}/decision",
        json={"decision": "APPROVED", "reviewer_comment": "Approved for mock refund boundary"},
        headers=int_ctx.manager_headers,
    )
    assert decide.status_code == 200
    assert decide.json()["status"] == ApprovalStatus.APPROVED.value

    # Support agent cannot execute (403)
    forbidden = int_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**int_ctx.agent_headers, "Idempotency-Key": "exec-forbidden-1"},
    )
    assert forbidden.status_code == 403

    # 3. Manager executes approved action -> EXECUTION_SUCCEEDED with real_side_effect=False
    executed = int_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-refund-1"},
    )
    assert executed.status_code == 200
    body = executed.json()
    assert body["status"] == ExternalActionStatus.EXECUTION_SUCCEEDED.value
    assert body["adapter_name"] == "payment_refund"
    assert body["response_payload"]["real_side_effect"] is False
    assert body["deduplicated"] is False

    # 4. Duplicate request with same Idempotency-Key is deduplicated
    replay = int_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-refund-1"},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == body["id"]
    assert replay.json()["deduplicated"] is True

    # 5. Different Idempotency-Key for same already-executed approval is rejected (409)
    dup_approval = int_ctx.client.post(
        f"/approvals/{approval_id}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-refund-2"},
    )
    assert dup_approval.status_code == 409

    listed = int_ctx.client.get("/cases/CASE-0004/executions", headers=int_ctx.agent_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_order_and_social_adapters_plus_failure_audit(int_ctx: IntegrationTestCtx) -> None:
    # Failing OMS mock + timeout social mock
    int_ctx.client.app.state.adapter_registry = {  # type: ignore[union-attr]
        "order_cancellation": MockOrderManagementAdapter(fail_with="OMS gateway 502"),
        "public_social_reply": MockSocialResponseAdapter(simulate_timeout=True),
        "refund": MockPaymentRefundAdapter(),
    }

    cancel_req = int_ctx.client.post(
        "/cases/CASE-0001/approvals",
        json={"action_type": "order_cancellation", "proposed_action": {"order_reference": "88213"}},
        headers=int_ctx.agent_headers,
    ).json()
    int_ctx.client.post(
        f"/approvals/{cancel_req['id']}/decision",
        json={"decision": "APPROVED"},
        headers=int_ctx.manager_headers,
    )
    failed = int_ctx.client.post(
        f"/approvals/{cancel_req['id']}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-oms-fail"},
    )
    assert failed.status_code == 200
    assert failed.json()["status"] == ExternalActionStatus.EXECUTION_FAILED.value
    assert "OMS gateway 502" in (failed.json()["error_message"] or "")

    social_req = int_ctx.client.post(
        "/cases/CASE-0002/approvals",
        json={
            "action_type": "public_social_reply",
            "proposed_action": {"channel": "instagram", "draft_reply": "We are checking this."},
        },
        headers=int_ctx.agent_headers,
    ).json()
    int_ctx.client.post(
        f"/approvals/{social_req['id']}/decision",
        json={"decision": "APPROVED"},
        headers=int_ctx.manager_headers,
    )
    timed_out = int_ctx.client.post(
        f"/approvals/{social_req['id']}/execute",
        headers={**int_ctx.manager_headers, "Idempotency-Key": "exec-social-timeout"},
    )
    assert timed_out.status_code == 200
    assert timed_out.json()["status"] == ExternalActionStatus.EXECUTION_FAILED.value

    with int_ctx.factory() as s:
        failed_audits = s.scalars(
            select(AuditLog).where(AuditLog.action == "external_action_failed")
        ).all()
        assert len(failed_audits) == 2
        stored = s.get(ExternalActionExecution, UUID(timed_out.json()["id"]))
        assert stored is not None and stored.status == ExternalActionStatus.EXECUTION_FAILED
