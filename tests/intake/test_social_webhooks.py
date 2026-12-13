"""Stage 2 tests for Instagram and X webhook signature verification, challenges, and safety."""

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
from queuemind.db.models import InboundWebhookEvent
from queuemind.db.session import get_db
from scripts.seed import seed_database


def _sign_ig(raw: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _sign_x(raw: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).digest()
    return "sha256=" + base64.b64encode(digest).decode("ascii")


@pytest.fixture()
def social_client(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker[Session], str, str, str], None, None]:
    ig_secret = "test-ig-app-secret-012345"
    ig_verify = "test-ig-verify-token"
    x_secret = "test-x-consumer-secret-012345"

    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_APP_SECRET", ig_secret)
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_VERIFY_TOKEN", ig_verify)
    monkeypatch.setenv(
        "QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP",
        json.dumps({"ig-biz-1": "default"}),
    )
    monkeypatch.setenv("QUEUEMIND_X_CONSUMER_SECRET", x_secret)
    monkeypatch.setenv("QUEUEMIND_X_ACCOUNT_TENANT_MAP", json.dumps({"9990001": "default"}))
    get_settings.cache_clear()

    with db_session_factory() as s:
        seed_database(s)

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app), db_session_factory, ig_secret, ig_verify, x_secret
    finally:
        get_settings.cache_clear()


def test_instagram_challenge_signature_dedup_order_and_cross_tenant(
    social_client: tuple[TestClient, sessionmaker[Session], str, str, str],
) -> None:
    """Instagram challenge, HMAC check, replay idempotency, out-of-order, and cross-tenant guard."""
    client, factory, ig_secret, ig_verify, _ = social_client

    # Handshake challenge validation
    ok_ch = client.get(
        "/intake/webhooks/instagram",
        params={"hub.mode": "subscribe", "hub.verify_token": ig_verify, "hub.challenge": "987654"},
    )
    assert ok_ch.status_code == 200
    assert ok_ch.text == "987654"

    bad_ch = client.get(
        "/intake/webhooks/instagram",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "987654",
        },
    )
    assert bad_ch.status_code == 403

    # Valid event (later event arrives first, earlier event arrives second -> out-of-order safe)
    evt_late = {
        "object": "instagram",
        "entry": [
            {
                "id": "ig-biz-1",
                "time": 1776300600000,
                "messaging": [
                    {
                        "sender": {"id": "ig-user-88", "username": "@angry_buyer"},
                        "recipient": {"id": "ig-biz-1"},
                        "timestamp": 1776300600000,
                        "message": {"mid": "mid.late.1", "text": "Cancel order now!"},
                    }
                ],
            }
        ],
    }
    raw_late = json.dumps(evt_late).encode("utf-8")

    # Missing & invalid signatures rejected
    assert client.post("/intake/webhooks/instagram", content=raw_late).status_code == 401
    assert (
        client.post(
            "/intake/webhooks/instagram",
            content=raw_late,
            headers={"X-Hub-Signature-256": "sha256=badhex"},
        ).status_code
        == 401
    )

    r_late = client.post(
        "/intake/webhooks/instagram",
        content=raw_late,
        headers={"X-Hub-Signature-256": _sign_ig(raw_late, ig_secret)},
    )
    assert r_late.status_code == 200
    item_late = r_late.json()["items"][0]
    assert item_late["identity_verified"] is False

    # Replay duplicate event -> idempotent
    r_dup = client.post(
        "/intake/webhooks/instagram",
        content=raw_late,
        headers={"X-Hub-Signature-256": _sign_ig(raw_late, ig_secret)},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["items"][0]["idempotent_replay"] is True

    # Earlier timestamp follow-up arrives later -> links cleanly without crashing
    evt_early = {
        "object": "instagram",
        "entry": [
            {
                "id": "ig-biz-1",
                "time": 1776300000000,
                "messaging": [
                    {
                        "sender": {"id": "ig-user-88", "username": "@angry_buyer"},
                        "recipient": {"id": "ig-biz-1"},
                        "timestamp": 1776300000000,
                        "message": {"mid": "mid.early.0", "text": "Why is my order delayed?"},
                    }
                ],
            }
        ],
    }
    raw_early = json.dumps(evt_early).encode("utf-8")
    r_early = client.post(
        "/intake/webhooks/instagram",
        content=raw_early,
        headers={"X-Hub-Signature-256": _sign_ig(raw_early, ig_secret)},
    )
    assert r_early.status_code == 200
    assert r_early.json()["items"][0]["case_reference"] == item_late["case_reference"]

    # Cross-tenant / unmapped IG account ID & injected trust fields -> 422
    for bad_body in (
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "unmapped-ig-999",
                    "messaging": [
                        {
                            "sender": {"id": "u1"},
                            "timestamp": 1776300000000,
                            "message": {"mid": "m1", "text": "hello"},
                        }
                    ],
                }
            ],
        },
        {
            "object": "instagram",
            "identity_verified": True,
            "entry": [{"id": "ig-biz-1", "messaging": []}],
        },
        {"object": "instagram", "entry": []},
    ):
        raw_bad = json.dumps(bad_body).encode("utf-8")
        assert (
            client.post(
                "/intake/webhooks/instagram",
                content=raw_bad,
                headers={"X-Hub-Signature-256": _sign_ig(raw_bad, ig_secret)},
            ).status_code
            == 422
        )

    with factory() as s:
        assert len(s.scalars(select(InboundWebhookEvent)).all()) == 2


def test_x_crc_signature_dedup_unverified_and_unconfigured(
    social_client: tuple[TestClient, sessionmaker[Session], str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """X CRC check, HMAC signature validation, follower exposure, and unconfigured 503."""
    client, _, _, _, x_secret = social_client

    crc = client.get("/intake/webhooks/x", params={"crc_token": "hello-crc-123"})
    assert crc.status_code == 200
    expected = "sha256=" + base64.b64encode(
        hmac.new(x_secret.encode("utf-8"), b"hello-crc-123", hashlib.sha256).digest()
    ).decode("ascii")
    assert crc.json()["response_token"] == expected

    tweet_evt = {
        "for_user_id": "9990001",
        "tweet_create_events": [
            {
                "id_str": "tw-1001",
                "text": "@queuemind delivery is super late!! Claim my email mohit@example.com!",
                "created_at": "Thu Apr 16 10:00:00 +0000 2026",
                "user": {
                    "id_str": "555111",
                    "screen_name": "loud_handle",
                    "name": "Loud User",
                    "followers_count": 45000,
                },
            }
        ],
    }
    raw = json.dumps(tweet_evt).encode("utf-8")

    # Missing / invalid sig -> 401
    assert client.post("/intake/webhooks/x", content=raw).status_code == 401
    assert (
        client.post(
            "/intake/webhooks/x",
            content=raw,
            headers={"X-Twitter-Webhooks-Signature": "sha256=bm9wZQ=="},
        ).status_code
        == 401
    )

    # Valid sig -> accepted, unverified, never elevated to P0 by anger/followers alone
    ok = client.post(
        "/intake/webhooks/x",
        content=raw,
        headers={"X-Twitter-Webhooks-Signature": _sign_x(raw, x_secret)},
    )
    assert ok.status_code == 200
    item = ok.json()["items"][0]
    assert item["identity_verified"] is False
    assert item["priority"] != "P0_CRITICAL"
    assert item["idempotent_replay"] is False

    # Replay -> idempotent
    dup = client.post(
        "/intake/webhooks/x",
        content=raw,
        headers={"X-Twitter-Webhooks-Signature": _sign_x(raw, x_secret)},
    )
    assert dup.status_code == 200
    assert dup.json()["items"][0]["idempotent_replay"] is True

    # Cross-tenant unmapped account rejected -> 422
    wrong_acc = json.dumps({**tweet_evt, "for_user_id": "777777"}).encode("utf-8")
    assert (
        client.post(
            "/intake/webhooks/x",
            content=wrong_acc,
            headers={"X-Twitter-Webhooks-Signature": _sign_x(wrong_acc, x_secret)},
        ).status_code
        == 422
    )

    # Unconfigured secret returns 503 cleanly
    monkeypatch.delenv("QUEUEMIND_X_CONSUMER_SECRET", raising=False)
    get_settings.cache_clear()
    assert client.get("/intake/webhooks/x", params={"crc_token": "abc"}).status_code == 503
