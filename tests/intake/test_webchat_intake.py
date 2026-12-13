"""Stage 2 tests for web chat intake endpoint, session signing, limits, and tenant safety."""

import json
from collections.abc import Generator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import Case, ComplaintMessage, Customer, InboundWebhookEvent, Tenant
from queuemind.db.session import get_db
from queuemind.enums import Channel, InboundEventStatus, UserRole
from queuemind.ingestion import ingest_complaint_message
from queuemind.intake.security import issue_webchat_token
from queuemind.schemas.complaint import ComplaintMessageCreate
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


@pytest.fixture()
def webchat_client(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker[Session], str], None, None]:
    monkeypatch.setenv(
        "QUEUEMIND_WEBCHAT_SIGNING_SECRET",
        "test-webchat-signing-secret-0123456789abcd",
    )
    monkeypatch.setenv("QUEUEMIND_WEBCHAT_MAX_MESSAGE_CHARS", "500")
    monkeypatch.setenv("QUEUEMIND_WEBCHAT_RATE_LIMIT_REQUESTS", "10")
    get_settings.cache_clear()

    with db_session_factory() as s:
        seed_database(s)
        agent = create_user(
            s,
            username="wc-agent",
            display_name="WebChat Auth User",
            password="agent-password-123",
            role=UserRole.SUPPORT_AGENT,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    bearer = create_access_token(
        user_id=agent.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=agent.username,
        role=agent.role,
    )
    try:
        yield TestClient(app), db_session_factory, bearer
    finally:
        get_settings.cache_clear()


def test_webchat_authenticated_and_anonymous_submissions(
    webchat_client: tuple[TestClient, sessionmaker[Session], str],
) -> None:
    """Supports both authenticated user sessions and signed anonymous web chat tokens."""
    client, factory, bearer = webchat_client

    # 1. Anonymous session issuance + submission
    sess_resp = client.post("/intake/webchat/session")
    assert sess_resp.status_code == 201
    sess_data = sess_resp.json()
    assert sess_data["mode"] == "anonymous"
    chat_token = sess_data["token"]

    anon_submit = client.post(
        "/intake/webchat/messages",
        json={
            "client_message_id": "msg-anon-001",
            "sender_name": "Anon Visitor",
            "message_text": "My geyser is sparking and emits burning smell!",
        },
        headers={"X-WebChat-Token": chat_token},
    )
    assert anon_submit.status_code == 200
    body = anon_submit.json()
    assert body["accepted"] is True
    assert body["items"][0]["channel"] == "website_chat"
    assert body["items"][0]["priority"] == "P0_CRITICAL"
    assert body["items"][0]["identity_verified"] is False
    assert body["items"][0]["idempotent_replay"] is False

    # 2. Authenticated submission via Bearer JWT
    auth_submit = client.post(
        "/intake/webchat/messages",
        json={
            "client_message_id": "msg-auth-001",
            "sender_name": "Should Be Overridden By Principal",
            "message_text": "Mixer stopped working completely.",
        },
        headers={"Authorization": f"Bearer {bearer}"},
    )
    assert auth_submit.status_code == 200
    auth_item = auth_submit.json()["items"][0]
    assert auth_item["identity_verified"] is True
    assert auth_item["case_reference"] != body["items"][0]["case_reference"]

    with factory() as s:
        inbox = s.scalars(select(InboundWebhookEvent)).all()
        assert len(inbox) == 2
        assert all(ev.status == InboundEventStatus.PROCESSED for ev in inbox)


def test_webchat_rejects_invalid_sessions_oversize_and_forged_fields(
    webchat_client: tuple[TestClient, sessionmaker[Session], str],
) -> None:
    """Rejects missing/tampered tokens, oversized messages, and forbidden privilege fields."""
    client, _, bearer = webchat_client

    # Missing token
    no_auth = client.post(
        "/intake/webchat/messages",
        json={"client_message_id": "msg-x1", "message_text": "Hello"},
    )
    assert no_auth.status_code == 401

    # Tampered chat token
    bad_tok = client.post(
        "/intake/webchat/messages",
        json={"client_message_id": "msg-x2", "message_text": "Hello"},
        headers={"X-WebChat-Token": "invalid.token.sig"},
    )
    assert bad_tok.status_code == 401

    # Invalid Authorization Bearer does not fall back to anonymous
    bad_bearer = client.post(
        "/intake/webchat/session",
        headers={"Authorization": "Bearer tampered.jwt.here"},
    )
    assert bad_bearer.status_code == 401

    sess_resp = client.post("/intake/webchat/session")
    chat_token = sess_resp.json()["token"]

    # Operator endpoints reject webchat token
    op_attempt = client.get("/queue", headers={"Authorization": f"Bearer {chat_token}"})
    assert op_attempt.status_code == 401

    # Oversized message rejected
    too_long = client.post(
        "/intake/webchat/messages",
        json={"client_message_id": "msg-long", "message_text": "A" * 600},
        headers={"X-WebChat-Token": chat_token},
    )
    assert too_long.status_code == 422

    # Client-supplied identity_verified / tenant_id / customer_id rejected strictly
    for forged in (
        {"client_message_id": "msg-f1", "message_text": "Hi", "identity_verified": True},
        {
            "client_message_id": "msg-f2",
            "message_text": "Hi",
            "tenant_id": str(DEFAULT_TENANT_ID),
        },
        {
            "client_message_id": "msg-f3",
            "message_text": "Hi",
            "customer_id": str(DEFAULT_TENANT_ID),
        },
    ):
        resp = client.post(
            "/intake/webchat/messages",
            content=json.dumps(forged),
            headers={"X-WebChat-Token": chat_token, "Content-Type": "application/json"},
        )
        assert resp.status_code == 422

    # Token signed for Tenant B cannot access Tenant A / non-existent tenant rejected
    settings = get_settings()
    with_bad_tenant, _ = issue_webchat_token(
        settings=settings,
        tenant_id=DEFAULT_TENANT_ID,
        tenant_slug="nonexistent-tenant",
        conversation_id="wc-forged",
    )
    assert (
        client.post(
            "/intake/webchat/messages",
            json={"client_message_id": "msg-t1", "message_text": "Hi"},
            headers={"X-WebChat-Token": with_bad_tenant},
        ).status_code
        == 422
    )

    # Bearer token works on /intake/channels
    status_resp = client.get("/intake/channels", headers={"Authorization": f"Bearer {bearer}"})
    assert status_resp.status_code == 200
    assert {c["channel"]: c["configured"] for c in status_resp.json()}["website_chat"] is True


def test_webchat_replay_idempotency_tenant_isolation_and_contact_claim_isolation(
    webchat_client: tuple[TestClient, sessionmaker[Session], str],
) -> None:
    """Replayed message IDs deduplicate, tenant tokens isolate, and claimed emails never hijack."""
    from datetime import UTC, datetime
    from uuid import uuid4

    client, factory, _ = webchat_client
    with factory() as s:
        verified = ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="verified-victim-wc",
                sender_name="Victim User",
                sender_identifier="victim@example.com",
                raw_text="My mixer stopped working completely.",
                received_at=datetime(2026, 4, 16, 8, 0, tzinfo=UTC),
                metadata={"customer_email": "victim@example.com", "identity_verified": True},
            ),
        )
        victim_case_id = verified.case.id
        victim_cust_id = verified.case.customer_id

        tenant_b = Tenant(id=uuid4(), slug="wc-tenant-b", name="WC Tenant B", is_active=True)
        s.add(tenant_b)
        s.commit()
        tenant_b_id = tenant_b.id

    sess_resp = client.post("/intake/webchat/session")
    chat_token = sess_resp.json()["token"]

    payload = {
        "client_message_id": "replay-msg-1",
        "sender_name": "Impostor WebChat",
        "message_text": "Refund me immediately!",
        "claimed_contact_email": "victim@example.com",
    }
    first = client.post(
        "/intake/webchat/messages", json=payload, headers={"X-WebChat-Token": chat_token}
    )
    second = client.post(
        "/intake/webchat/messages", json=payload, headers={"X-WebChat-Token": chat_token}
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["items"][0]["idempotent_replay"] is False
    assert second.json()["items"][0]["idempotent_replay"] is True
    assert second.json()["items"][0]["message_id"] == first.json()["items"][0]["message_id"]
    assert first.json()["items"][0]["case_reference"] != "CASE-0001"

    # Impostor claiming victim@example.com must remain isolated from Victim User
    with factory() as s:
        anon_msg = s.get(ComplaintMessage, UUID(first.json()["items"][0]["message_id"]))
        assert anon_msg is not None
        assert anon_msg.customer_id != victim_cust_id
        anon_case = s.scalar(
            select(Case).where(Case.case_reference == first.json()["items"][0]["case_reference"])
        )
        assert anon_case is not None
        assert anon_case.id != victim_case_id
        anon_cust = s.get(Customer, anon_msg.customer_id)
        assert anon_cust is not None and anon_cust.email is None

    # Tenant B chat token creates isolated data strictly in Tenant B
    token_b, _ = issue_webchat_token(
        settings=get_settings(),
        tenant_id=tenant_b_id,
        tenant_slug="wc-tenant-b",
        conversation_id="wc-tenant-b-conv",
    )
    b_resp = client.post(
        "/intake/webchat/messages",
        json={"client_message_id": "replay-msg-1", "message_text": "Tenant B issue"},
        headers={"X-WebChat-Token": token_b},
    )
    assert b_resp.status_code == 200
    assert b_resp.json()["items"][0]["idempotent_replay"] is False

    # Sliding-window webchat rate limit triggers 429 cleanly
    for _i in range(15):
        r = client.post("/intake/webchat/session")
        if r.status_code == 429:
            assert "Retry-After" in r.headers
            break
    else:
        pytest.fail("Expected webchat rate limit to return 429.")
