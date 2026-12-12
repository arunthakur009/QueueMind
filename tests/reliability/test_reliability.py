"""Operational reliability, idempotency, concurrency, DB outage, and metrics tests."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.session import get_db
from queuemind.enums import UserRole
from queuemind.observability import metrics_registry
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@dataclass
class ReliabilityCtx:
    client: TestClient
    factory: sessionmaker[Session]
    agent_headers: dict[str, str]
    ops_headers: dict[str, str]


@pytest.fixture()
def rel_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[ReliabilityCtx, None, None]:
    metrics_registry.reset()
    with db_session_factory() as s:
        seed_database(s)
        agent = create_user(
            s,
            username="rel-agent",
            display_name="Rel Agent",
            password="PasswordRel123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops = create_user(
            s,
            username="rel-ops",
            display_name="Rel Ops",
            password="PasswordOps123",
            role=UserRole.OPS_LEAD,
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
    ops_token = create_access_token(
        user_id=ops.id, tenant_id=ops.tenant_id, username=ops.username, role=ops.role
    )
    with TestClient(app) as client:
        yield ReliabilityCtx(
            client=client,
            factory=db_session_factory,
            agent_headers={"Authorization": f"Bearer {agent_token}"},
            ops_headers={"Authorization": f"Bearer {ops_token}"},
        )


def test_ready_metrics_and_correlation_id(rel_ctx: ReliabilityCtx) -> None:
    ready = rel_ctx.client.get("/ready", headers={"X-Correlation-ID": "trace-abc-123"})
    assert ready.status_code == 200
    assert ready.headers["X-Correlation-ID"] == "trace-abc-123"
    assert ready.json()["database_connected"] is True

    # Trigger queue snapshot metrics
    rel_ctx.client.get("/queue", headers=rel_ctx.agent_headers)
    metrics = rel_ctx.client.get("/metrics", headers=rel_ctx.agent_headers)
    assert metrics.status_code == 200
    data = metrics.json()
    assert data["requests_total"] >= 1
    assert data["latency_ms"]["p95_ms"] >= 0.0
    assert data["queue_size"] == 7
    assert "P0_CRITICAL" in data["cases_by_priority"]


def test_approval_idempotency_and_key_conflict(rel_ctx: ReliabilityCtx) -> None:
    headers = {**rel_ctx.agent_headers, "Idempotency-Key": "idem-req-001"}
    first = rel_ctx.client.post(
        "/cases/CASE-0001/approvals",
        json={"action_type": "ORDER_CANCELLATION", "proposed_action": {"order_reference": "88213"}},
        headers=headers,
    )
    assert first.status_code == 201

    replay = rel_ctx.client.post(
        "/cases/CASE-0001/approvals",
        json={"action_type": "ORDER_CANCELLATION", "proposed_action": {"order_reference": "88213"}},
        headers=headers,
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == first.json()["id"]

    # Reusing key on a different case triggers 409 Conflict
    conflict = rel_ctx.client.post(
        "/cases/CASE-0002/approvals",
        json={"action_type": "ORDER_CANCELLATION", "proposed_action": {"order_reference": "88213"}},
        headers=headers,
    )
    assert conflict.status_code == 409


def test_concurrent_approval_decisions_single_winner(rel_ctx: ReliabilityCtx) -> None:
    created = rel_ctx.client.post(
        "/cases/CASE-0004/approvals",
        json={"action_type": "REFUND_EXECUTION", "proposed_action": {"amount": 2499}},
        headers=rel_ctx.agent_headers,
    ).json()
    approval_id = created["id"]

    def _decide(idx: int) -> int:
        resp = rel_ctx.client.post(
            f"/approvals/{approval_id}/decision",
            json={"decision": "APPROVED" if idx % 2 == 0 else "REJECTED"},
            headers=rel_ctx.ops_headers,
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(_decide, range(4)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 3


def test_database_outage_returns_503_without_leaking_dsn(rel_ctx: ReliabilityCtx) -> None:
    class _BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise OperationalError(
                "psycopg error",
                {},
                Exception("postgresql+psycopg://user:secret_pass@db:5432/qm unreachable"),
            )

        def close(self) -> None:
            pass

    def _broken_db() -> Generator[_BrokenSession, None, None]:
        yield _BrokenSession()

    rel_ctx.client.app.dependency_overrides[get_db] = _broken_db  # type: ignore[index]
    resp = rel_ctx.client.get("/health")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Database temporarily unavailable."
    assert "secret_pass" not in resp.text


def test_ready_rejects_sqlite_in_production_mode(
    rel_ctx: ReliabilityCtx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QUEUEMIND_ENV", "production")
    monkeypatch.setenv("QUEUEMIND_AUTH_SECRET", "production-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("QUEUEMIND_DATABASE_URL", "sqlite:///./prod_disallowed.db")
    get_settings.cache_clear()
    try:
        resp = rel_ctx.client.get("/ready")
        assert resp.status_code == 503
    finally:
        get_settings.cache_clear()
