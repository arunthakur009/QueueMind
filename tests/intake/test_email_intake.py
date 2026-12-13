"""Stage 2 tests for inbound email adapter, threading, SPF/DKIM trust, and attachments."""

import hashlib
import hmac
import json
from collections.abc import Generator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.models import Case, ComplaintMessage
from queuemind.db.session import get_db
from queuemind.enums import RelationshipType
from scripts.seed import seed_database


def _sign_email(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


@pytest.fixture()
def email_client(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, sessionmaker[Session], str], None, None]:
    secret = "test-email-webhook-secret-xyz-123456"
    monkeypatch.setenv("QUEUEMIND_EMAIL_WEBHOOK_SECRET", secret)
    monkeypatch.setenv("QUEUEMIND_EMAIL_REQUIRE_AUTH_PASS", "true")
    monkeypatch.setenv(
        "QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP",
        json.dumps({"support@default.queuemind.test": "default"}),
    )
    monkeypatch.setenv("QUEUEMIND_INTAKE_MAX_ATTACHMENTS", "2")
    monkeypatch.setenv("QUEUEMIND_INTAKE_MAX_ATTACHMENT_BYTES", "50000")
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
        yield TestClient(app), db_session_factory, secret
    finally:
        get_settings.cache_clear()


def test_valid_normalized_email_threading_and_duplicate_event(
    email_client: tuple[TestClient, sessionmaker[Session], str],
) -> None:
    """Verified SPF+DKIM signed email links reply thread into the consolidated case cleanly."""
    client, factory, secret = email_client

    msg1 = {
        "event_id": "em-evt-1",
        "message_id": "<m1@customer.test>",
        "from_email": "kavita@example.com",
        "from_name": "Kavita Nair",
        "to_email": "support@default.queuemind.test",
        "subject": "Order #55401 defective mixer",
        "body_text": "My mixer stopped working after 1 week.",
        "received_at": "2026-04-16T09:00:00Z",
        "auth_results": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "dkim_domain": "example.com",
        },
        "attachments": [
            {
                "filename": "legal_notice.pdf",
                "content_type": "application/pdf",
                "size_bytes": 12000,
                "type": "legal_notice",
            }
        ],
    }
    raw1 = json.dumps(msg1).encode("utf-8")
    r1 = client.post(
        "/intake/webhooks/email",
        content=raw1,
        headers={"X-QueueMind-Signature": _sign_email(raw1, secret)},
    )
    assert r1.status_code == 200
    item1 = r1.json()["items"][0]
    assert item1["identity_verified"] is True
    assert item1["conversation_id"] == "<m1@customer.test>"
    assert item1["priority"] == "P1_HIGH"  # legal_notice.pdf preserved safely

    # Duplicate event replay -> idempotent
    r_dup = client.post(
        "/intake/webhooks/email",
        content=raw1,
        headers={"X-QueueMind-Signature": _sign_email(raw1, secret)},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["items"][0]["idempotent_replay"] is True

    # Reply preserving In-Reply-To & References correlates onto same case & thread
    msg2 = {
        "event_id": "em-evt-2",
        "message_id": "<m2@customer.test>",
        "in_reply_to": "<m1@customer.test>",
        "references": ["<m1@customer.test>"],
        "from_email": "kavita@example.com",
        "from_name": "Kavita Nair",
        "to_email": "support@default.queuemind.test",
        "subject": "Re: Order #55401 defective mixer",
        "body_text": "Following up — unit started sparking today!",
        "received_at": "2026-04-16T10:00:00Z",
        "auth_results": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "dkim_domain": "example.com",
        },
    }
    raw2 = json.dumps(msg2).encode("utf-8")
    r2 = client.post(
        "/intake/webhooks/email",
        content=raw2,
        headers={"X-QueueMind-Signature": _sign_email(raw2, secret)},
    )
    assert r2.status_code == 200
    item2 = r2.json()["items"][0]
    assert item2["case_reference"] == item1["case_reference"]
    assert item2["relationship_type"] == RelationshipType.FOLLOW_UP.value
    assert item2["conversation_id"] == "<m1@customer.test>"
    assert item2["priority"] == "P0_CRITICAL"

    with factory() as s:
        stored_m2 = s.get(ComplaintMessage, UUID(item2["message_id"]))
        assert stored_m2 is not None
        assert (
            stored_m2.metadata_["provider_inbound_email"]["email_threading"]["in_reply_to"]
            == "<m1@customer.test>"
        )


def test_email_spoofed_identity_missing_sender_bad_timestamp_and_unconfigured(
    email_client: tuple[TestClient, sessionmaker[Session], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SPF/DKIM failure stays unverified; bad sig/timestamp/sender/mapping rejected safely."""
    client, factory, secret = email_client

    # Legit verified customer
    good = {
        "event_id": "em-real-1",
        "message_id": "<real@example.com>",
        "from_email": "real.user@example.com",
        "to_email": "support@default.queuemind.test",
        "body_text": "My mixer stopped working.",
        "received_at": "2026-04-16T08:00:00Z",
        "auth_results": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "dkim_domain": "example.com",
        },
    }
    raw_good = json.dumps(good).encode("utf-8")
    real_res = client.post(
        "/intake/webhooks/email",
        content=raw_good,
        headers={"X-QueueMind-Signature": _sign_email(raw_good, secret)},
    )
    assert real_res.status_code == 200

    # Spoofed From address where SPF failed: signed relay reports spf=fail -> NEVER merges!
    spoof = {
        "event_id": "em-spoof-1",
        "message_id": "<spoof@evil.test>",
        "from_email": "real.user@example.com",
        "to_email": "support@default.queuemind.test",
        "body_text": "Cancel and refund immediately!",
        "received_at": "2026-04-16T08:30:00Z",
        "auth_results": {"spf": "fail", "dkim": "none"},
    }
    raw_spoof = json.dumps(spoof).encode("utf-8")
    spoof_res = client.post(
        "/intake/webhooks/email",
        content=raw_spoof,
        headers={"X-QueueMind-Signature": _sign_email(raw_spoof, secret)},
    )
    assert spoof_res.status_code == 200
    assert spoof_res.json()["items"][0]["identity_verified"] is False
    assert (
        spoof_res.json()["items"][0]["case_reference"]
        != real_res.json()["items"][0]["case_reference"]
    )

    with factory() as s:
        real_case = s.scalar(
            select(Case).where(Case.case_reference == real_res.json()["items"][0]["case_reference"])
        )
        spoof_ref = spoof_res.json()["items"][0]["case_reference"]
        spoof_case = s.scalar(select(Case).where(Case.case_reference == spoof_ref))
        assert real_case is not None and spoof_case is not None
        assert real_case.customer_id != spoof_case.customer_id

    # Invalid signature -> 401
    assert (
        client.post(
            "/intake/webhooks/email",
            content=raw_good,
            headers={"X-QueueMind-Signature": "sha256=deadbeef"},
        ).status_code
        == 401
    )

    # Missing/invalid sender or malformed timestamp or unknown recipient -> 422
    for mut in (
        {"from_email": "not-an-email"},
        {"received_at": "not-a-timestamp"},
        {"to_email": "unknown@other-tenant.test"},
    ):
        bad = {**good, "event_id": "em-bad", **mut}
        raw_bad = json.dumps(bad).encode("utf-8")
        assert (
            client.post(
                "/intake/webhooks/email",
                content=raw_bad,
                headers={"X-QueueMind-Signature": _sign_email(raw_bad, secret)},
            ).status_code
            == 422
        )

    # Unconfigured secret returns 503 fail-closed
    monkeypatch.delenv("QUEUEMIND_EMAIL_WEBHOOK_SECRET", raising=False)
    get_settings.cache_clear()
    assert (
        client.post(
            "/intake/webhooks/email",
            content=raw_good,
            headers={"X-QueueMind-Signature": _sign_email(raw_good, secret)},
        ).status_code
        == 503
    )


@pytest.mark.parametrize(
    "bad_attachments",
    [
        [{"filename": "../secret.pdf", "content_type": "application/pdf", "size_bytes": 100}],
        [{"filename": "payload.exe", "content_type": "application/pdf", "size_bytes": 100}],
        [{"filename": "xss.svg", "content_type": "image/svg+xml", "size_bytes": 100}],
        [{"filename": "doc.pdf", "content_type": "text/html", "size_bytes": 100}],
        [{"filename": "huge.pdf", "content_type": "application/pdf", "size_bytes": 999999}],
        [
            {"filename": "1.pdf", "size_bytes": 10},
            {"filename": "2.pdf", "size_bytes": 10},
            {"filename": "3.pdf", "size_bytes": 10},
        ],
        [{"filename": "blob.pdf", "content_type": "application/pdf", "data_base64": "AAAA"}],
    ],
)
def test_email_attachment_security_validation(
    email_client: tuple[TestClient, sessionmaker[Session], str],
    bad_attachments: list[dict[str, object]],
) -> None:
    """Rejects path traversal, unsafe extensions, MIME mismatch, oversize, count > max, binaries."""
    client, _, secret = email_client
    payload = {
        "event_id": "em-att-bad",
        "message_id": "<attbad@example.com>",
        "from_email": "att@example.com",
        "to_email": "support@default.queuemind.test",
        "body_text": "See attachment",
        "received_at": "2026-04-16T09:00:00Z",
        "auth_results": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "dkim_domain": "example.com",
        },
        "attachments": bad_attachments,
    }
    raw = json.dumps(payload).encode("utf-8")
    resp = client.post(
        "/intake/webhooks/email",
        content=raw,
        headers={"X-QueueMind-Signature": _sign_email(raw, secret)},
    )
    assert resp.status_code == 422
