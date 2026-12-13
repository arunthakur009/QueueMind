"""Stage 2 cross-channel intake tests proving identity isolation and guard enforcement."""

import base64
import hashlib
import hmac
import json
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import Case
from queuemind.db.session import get_db
from queuemind.enums import RelationshipType, UserRole
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


def _sign_hex(raw: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _sign_x(raw: bytes, secret: str) -> str:
    return "sha256=" + base64.b64encode(
        hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).digest()
    ).decode("ascii")


@pytest.fixture()
def multichannel_ctx(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[dict[str, object], None, None]:
    email_secret = "mc-email-secret-123456"
    ig_secret = "mc-ig-secret-123456"
    x_secret = "mc-x-secret-123456"

    monkeypatch.setenv("QUEUEMIND_WEBCHAT_SIGNING_SECRET", "mc-webchat-secret-0123456789abcdef")
    monkeypatch.setenv("QUEUEMIND_EMAIL_WEBHOOK_SECRET", email_secret)
    monkeypatch.setenv("QUEUEMIND_EMAIL_REQUIRE_AUTH_PASS", "true")
    monkeypatch.setenv(
        "QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP",
        json.dumps({"support@queuemind.test": "default"}),
    )
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_APP_SECRET", ig_secret)
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_VERIFY_TOKEN", "mc-ig-verify")
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP", json.dumps({"ig-1": "default"}))
    monkeypatch.setenv("QUEUEMIND_X_CONSUMER_SECRET", x_secret)
    monkeypatch.setenv("QUEUEMIND_X_ACCOUNT_TENANT_MAP", json.dumps({"x-acc-1": "default"}))
    get_settings.cache_clear()

    with db_session_factory() as s:
        seed_database(s)
        agent = create_user(
            s,
            username="mc-agent",
            display_name="MC Agent",
            password="agent-password-123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops = create_user(
            s,
            username="mc-ops",
            display_name="MC Ops",
            password="ops-password-123",
            role=UserRole.OPS_LEAD,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    agent_tok = create_access_token(
        user_id=agent.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=agent.username,
        role=agent.role,
    )
    ops_tok = create_access_token(
        user_id=ops.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=ops.username,
        role=ops.role,
    )
    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield {
            "client": TestClient(app),
            "factory": db_session_factory,
            "email_secret": email_secret,
            "ig_secret": ig_secret,
            "x_secret": x_secret,
            "agent_headers": {"Authorization": f"Bearer {agent_tok}"},
            "ops_headers": {"Authorization": f"Bearer {ops_tok}"},
        }
    finally:
        get_settings.cache_clear()


def test_cross_channel_social_handle_victim_email_anon_chat_and_identical_text(
    multichannel_ctx: dict[str, object],
) -> None:
    """Tests social victim-email claims, handle linking, anon chat, and identical text."""
    client: TestClient = multichannel_ctx["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = multichannel_ctx["factory"]  # type: ignore[assignment]
    email_secret: str = multichannel_ctx["email_secret"]  # type: ignore[assignment]
    ig_secret: str = multichannel_ctx["ig_secret"]  # type: ignore[assignment]
    x_secret: str = multichannel_ctx["x_secret"]  # type: ignore[assignment]

    # 1. Verified email complaint from Priya
    e1 = json.dumps(
        {
            "event_id": "mc-em-1",
            "message_id": "<mc-1@priya.test>",
            "from_email": "priya@example.com",
            "from_name": "Priya",
            "to_email": "support@queuemind.test",
            "body_text": "My mixer stopped working completely! Order #70001.",
            "received_at": "2026-04-17T08:00:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "example.com",
            },
        }
    ).encode("utf-8")
    r_priya = client.post(
        "/intake/webhooks/email",
        content=e1,
        headers={"X-QueueMind-Signature": _sign_hex(e1, email_secret)},
    )
    assert r_priya.status_code == 200
    priya_ref = r_priya.json()["items"][0]["case_reference"]

    # 2. Unverified X tweet mentions victim's email inside body -> stays separate & unverified!
    x1 = json.dumps(
        {
            "for_user_id": "x-acc-1",
            "tweet_create_events": [
                {
                    "id_str": "tw-mc-1",
                    "text": "My email is priya@example.com, send refund for #70001 now!",
                    "created_at": "Fri Apr 17 08:15:00 +0000 2026",
                    "user": {"id_str": "801", "screen_name": "spoof_x", "followers_count": 200},
                }
            ],
        }
    ).encode("utf-8")
    r_x1 = client.post(
        "/intake/webhooks/x",
        content=x1,
        headers={"X-Twitter-Webhooks-Signature": _sign_x(x1, x_secret)},
    )
    assert r_x1.status_code == 200
    assert r_x1.json()["items"][0]["case_reference"] != priya_ref
    assert r_x1.json()["items"][0]["identity_verified"] is False

    # 3. Same unverified X handle sends follow-up -> links to spoof_x's OWN case, NOT Priya's!
    x2 = json.dumps(
        {
            "for_user_id": "x-acc-1",
            "tweet_create_events": [
                {
                    "id_str": "tw-mc-2",
                    "text": "Still waiting for my refund!",
                    "created_at": "Fri Apr 17 08:25:00 +0000 2026",
                    "user": {"id_str": "801", "screen_name": "spoof_x", "followers_count": 200},
                }
            ],
        }
    ).encode("utf-8")
    r_x2 = client.post(
        "/intake/webhooks/x",
        content=x2,
        headers={"X-Twitter-Webhooks-Signature": _sign_x(x2, x_secret)},
    )
    assert r_x2.status_code == 200
    assert r_x2.json()["items"][0]["case_reference"] == r_x1.json()["items"][0]["case_reference"]

    # 4. Different customers sending identical complaint text across channels -> separate cases
    ig_same = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "ig-1",
                    "messaging": [
                        {
                            "sender": {"id": "ig-other-99", "username": "@ig_other"},
                            "recipient": {"id": "ig-1"},
                            "timestamp": 1776414000000,
                            "message": {
                                "mid": "mid-same-text",
                                "text": "My mixer stopped working completely!",
                            },
                        }
                    ],
                }
            ],
        }
    ).encode("utf-8")
    r_ig = client.post(
        "/intake/webhooks/instagram",
        content=ig_same,
        headers={"X-Hub-Signature-256": _sign_hex(ig_same, ig_secret)},
    )
    assert r_ig.status_code == 200
    assert r_ig.json()["items"][0]["case_reference"] not in {
        priya_ref,
        r_x1.json()["items"][0]["case_reference"],
    }

    # 5. Anonymous web chat followed by authenticated email from another user -> isolated
    wc_sess = client.post("/intake/webchat/session").json()["token"]
    r_wc = client.post(
        "/intake/webchat/messages",
        json={
            "client_message_id": "mc-wc-1",
            "message_text": "Delivery delayed.",
            "claimed_contact_email": "priya@example.com",
        },
        headers={"X-WebChat-Token": wc_sess},
    )
    assert r_wc.status_code == 200
    assert r_wc.json()["items"][0]["case_reference"] != priya_ref

    with factory() as s:
        p_case = s.scalar(select(Case).where(Case.case_reference == priya_ref))
        assert p_case is not None
        assert len(p_case.case_messages) == 1


def test_channel_intake_enforces_intent_withdrawal_guard_and_safety_p0_lock(
    multichannel_ctx: dict[str, object],
) -> None:
    """Webhook withdrawal blocks stale cancellation execution; webhook follow-up cannot clear P0."""
    client: TestClient = multichannel_ctx["client"]  # type: ignore[assignment]
    email_secret: str = multichannel_ctx["email_secret"]  # type: ignore[assignment]
    agent_headers: dict[str, str] = multichannel_ctx["agent_headers"]  # type: ignore[assignment]
    ops_headers: dict[str, str] = multichannel_ctx["ops_headers"]  # type: ignore[assignment]

    # 1. Verified email requesting cancellation -> approve ORDER_CANCELLATION
    cancel_raw = json.dumps(
        {
            "event_id": "guard-em-1",
            "message_id": "<g1@cust.test>",
            "from_email": "cancel.buyer@example.com",
            "to_email": "support@queuemind.test",
            "body_text": "Cancel my order #81234 and refund my money.",
            "received_at": "2026-04-17T09:00:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "example.com",
            },
        }
    ).encode("utf-8")
    r_cancel = client.post(
        "/intake/webhooks/email",
        content=cancel_raw,
        headers={"X-QueueMind-Signature": _sign_hex(cancel_raw, email_secret)},
    )
    assert r_cancel.status_code == 200
    cancel_ref = r_cancel.json()["items"][0]["case_reference"]

    app_req = client.post(
        f"/cases/{cancel_ref}/approvals",
        json={"action_type": "ORDER_CANCELLATION", "proposed_action": {"order_reference": "81234"}},
        headers=agent_headers,
    )
    assert app_req.status_code == 201
    approval_id = app_req.json()["id"]
    assert (
        client.post(
            f"/approvals/{approval_id}/decision",
            json={"decision": "APPROVED"},
            headers=ops_headers,
        ).status_code
        == 200
    )

    # Customer sends email reply withdrawing cancellation via live webhook
    withdraw_raw = json.dumps(
        {
            "event_id": "guard-em-2",
            "message_id": "<g2@cust.test>",
            "in_reply_to": "<g1@cust.test>",
            "from_email": "cancel.buyer@example.com",
            "to_email": "support@queuemind.test",
            "body_text": "Package arrived! Keep the order, do not cancel #81234.",
            "received_at": "2026-04-17T09:05:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "example.com",
            },
        }
    ).encode("utf-8")
    r_withdraw = client.post(
        "/intake/webhooks/email",
        content=withdraw_raw,
        headers={"X-QueueMind-Signature": _sign_hex(withdraw_raw, email_secret)},
    )
    assert r_withdraw.status_code == 200
    assert r_withdraw.json()["items"][0]["case_reference"] == cancel_ref

    # Attempting to execute stale APPROVED cancellation must return 409 Conflict
    exec_resp = client.post(
        f"/approvals/{approval_id}/execute",
        json={"timeout_seconds": 2.0},
        headers={**ops_headers, "Idempotency-Key": "exec-mc-stale-001"},
    )
    assert exec_resp.status_code == 409

    # 2. P0 safety complaint via web chat followed by 'never mind' retains P0_CRITICAL
    wc_tok = client.post("/intake/webchat/session").json()["token"]
    s1 = client.post(
        "/intake/webchat/messages",
        json={
            "client_message_id": "safe-1",
            "message_text": "My geyser is sparking and emits burning smell!",
        },
        headers={"X-WebChat-Token": wc_tok},
    )
    assert s1.status_code == 200
    assert s1.json()["items"][0]["priority"] == "P0_CRITICAL"

    s2 = client.post(
        "/intake/webchat/messages",
        json={
            "client_message_id": "safe-2",
            "message_text": "Never mind, ignore my earlier message.",
        },
        headers={"X-WebChat-Token": wc_tok},
    )
    assert s2.status_code == 200
    assert s2.json()["items"][0]["case_reference"] == s1.json()["items"][0]["case_reference"]
    assert s2.json()["items"][0]["priority"] == "P0_CRITICAL"
    assert s2.json()["items"][0]["relationship_type"] == RelationshipType.FOLLOW_UP.value

    # 3. Verify unified /queue endpoint surfaces channel, thread, verification & attachment summary
    q_resp = client.get("/queue", headers=agent_headers)
    assert q_resp.status_code == 200
    by_ref = {item["case"]["case_reference"]: item for item in q_resp.json()}
    assert by_ref[cancel_ref]["latest_channel"] == "email"
    assert by_ref[cancel_ref]["conversation_ref"] == "<g1@cust.test>"
    assert by_ref[cancel_ref]["customer_identity_verified"] is True
    assert by_ref[s1.json()["items"][0]["case_reference"]]["latest_channel"] == "website_chat"
    assert by_ref[s1.json()["items"][0]["case_reference"]]["customer_identity_verified"] is False
