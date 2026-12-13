"""Comprehensive Stage 2 adversarial security & reliability regression suite (Sections 1-7)."""

import base64
import hashlib
import hmac
import json
from collections.abc import Generator
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.config import get_settings
from queuemind.db.models import (
    AuditLog,
    Case,
    Customer,
    InboundWebhookEvent,
    Tenant,
)
from queuemind.db.session import get_db
from queuemind.enums import Channel, InboundEventStatus, UserRole
from queuemind.intake.attachments import validate_and_normalize_attachments
from queuemind.intake.contracts import NormalizedInboundMessage
from queuemind.intake.errors import IntakeAuthError, IntakeValidationError
from queuemind.intake.instagram import InstagramWebhookAdapter
from queuemind.intake.security import (
    TrustedIdentityContext,
    issue_unverified_identity,
    issue_verified_identity,
    verify_hmac_sha256_hex_signature,
    verify_webchat_token,
    verify_x_webhooks_signature,
)
from queuemind.intake.service import (
    process_normalized_messages,
    reconcile_stuck_received_events,
)
from queuemind.security.passwords import hash_password
from queuemind.security.tokens import create_access_token
from scripts.seed import seed_database


def _sign_hex(raw: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _sign_x_b64(raw: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).digest()
    return "sha256=" + base64.b64encode(digest).decode("ascii")


@pytest.fixture()
def adv_client(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[dict[str, object], None, None]:
    email_secret = "adv-email-secret-key-987654"
    ig_secret = "adv-instagram-secret-987654"
    ig_verify = "adv-ig-verify-token-987654"
    x_secret = "adv-x-consumer-secret-987654"

    monkeypatch.setenv("QUEUEMIND_WEBCHAT_SIGNING_SECRET", "adv-webchat-signing-secret-987654")
    monkeypatch.setenv("QUEUEMIND_EMAIL_WEBHOOK_SECRET", email_secret)
    monkeypatch.setenv("QUEUEMIND_EMAIL_REQUIRE_AUTH_PASS", "true")
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_APP_SECRET", ig_secret)
    monkeypatch.setenv("QUEUEMIND_INSTAGRAM_VERIFY_TOKEN", ig_verify)
    monkeypatch.setenv("QUEUEMIND_X_CONSUMER_SECRET", x_secret)
    monkeypatch.setenv("QUEUEMIND_RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("QUEUEMIND_WEBCHAT_RATE_LIMIT_REQUESTS", "10")
    monkeypatch.setenv("QUEUEMIND_MAX_REQUEST_BYTES", "65536")

    with db_session_factory() as s:
        seed_database(s)
        default_tenant = s.scalar(select(Tenant).where(Tenant.slug == "default"))
        assert default_tenant is not None
        tenant_b = Tenant(slug="tenant-b", name="Tenant B Corp", is_active=True)
        s.add(tenant_b)
        s.commit()
        s.refresh(tenant_b)

        default_tid = default_tenant.id
        tenant_b_tid = tenant_b.id

    monkeypatch.setenv(
        "QUEUEMIND_EMAIL_TENANT_RECIPIENT_MAP",
        json.dumps(
            {
                "support@default.queuemind.test": "default",
                "support@tenant-b.queuemind.test": "tenant-b",
            }
        ),
    )
    monkeypatch.setenv(
        "QUEUEMIND_INSTAGRAM_ACCOUNT_TENANT_MAP",
        json.dumps({"ig_acct_default": "default", "ig_acct_b": "tenant-b"}),
    )
    monkeypatch.setenv(
        "QUEUEMIND_X_ACCOUNT_TENANT_MAP",
        json.dumps({"x_user_default": "default", "x_user_b": "tenant-b"}),
    )
    get_settings.cache_clear()

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield {
            "client": TestClient(app),
            "factory": db_session_factory,
            "email_secret": email_secret,
            "ig_secret": ig_secret,
            "ig_verify": ig_verify,
            "x_secret": x_secret,
            "default_tenant_id": default_tid,
            "tenant_b_id": tenant_b_tid,
        }
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Section 1: Email Identity Verification & Alignment Policy
# ---------------------------------------------------------------------------


def test_email_identity_binding_policy_edge_cases(adv_client: dict[str, object]) -> None:
    """SPF+DKIM alone, mismatched DKIM domain, DMARC fail, forward, impersonation, same-domain."""
    client: TestClient = adv_client["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = adv_client["factory"]  # type: ignore[assignment]
    secret: str = adv_client["email_secret"]  # type: ignore[assignment]

    def _post(payload: dict[str, object]) -> object:
        raw = json.dumps(payload).encode("utf-8")
        return client.post(
            "/intake/webhooks/email",
            content=raw,
            headers={"X-QueueMind-Signature": _sign_hex(raw, secret)},
        )

    # 1. Baseline valid: SPF + DKIM + DMARC pass + aligned dkim_domain
    r_ok = _post(
        {
            "event_id": "sec-em-1",
            "message_id": "<sec1@company.test>",
            "from_email": "alice@company.test",
            "from_name": "Alice Customer",
            "to_email": "support@default.queuemind.test",
            "body_text": "Defective blender under warranty.",
            "received_at": "2026-04-18T08:00:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "company.test",
            },
        }
    )
    assert r_ok.status_code == 200  # type: ignore[attr-defined]
    assert r_ok.json()["items"][0]["identity_verified"] is True  # type: ignore[attr-defined]
    alice_case = r_ok.json()["items"][0]["case_reference"]  # type: ignore[attr-defined]

    # 2. SPF+DKIM only WITHOUT dmarc/dkim_domain -> MUST NOT be verified!
    r_no_dmarc = _post(
        {
            "event_id": "sec-em-2",
            "message_id": "<sec2@company.test>",
            "from_email": "alice@company.test",
            "to_email": "support@default.queuemind.test",
            "body_text": "Please cancel everything immediately.",
            "received_at": "2026-04-18T08:01:00Z",
            "auth_results": {"spf": "pass", "dkim": "pass"},
        }
    )
    assert r_no_dmarc.status_code == 200  # type: ignore[attr-defined]
    assert r_no_dmarc.json()["items"][0]["identity_verified"] is False  # type: ignore[attr-defined]
    assert r_no_dmarc.json()["items"][0]["case_reference"] != alice_case  # type: ignore[attr-defined]

    # 3. SPF+DKIM+DMARC pass, but mismatched dkim_domain -> MUST NOT be verified!
    r_mismatch = _post(
        {
            "event_id": "sec-em-3",
            "message_id": "<sec3@relay.test>",
            "from_email": "alice@company.test",
            "to_email": "support@default.queuemind.test",
            "body_text": "Update shipping address to evil street.",
            "received_at": "2026-04-18T08:02:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "attacker-relay.test",
            },
        }
    )
    assert r_mismatch.status_code == 200  # type: ignore[attr-defined]
    assert r_mismatch.json()["items"][0]["identity_verified"] is False  # type: ignore[attr-defined]
    assert r_mismatch.json()["items"][0]["case_reference"] != alice_case  # type: ignore[attr-defined]

    # 4. DMARC failure -> unverified
    r_dmarc_fail = _post(
        {
            "event_id": "sec-em-4",
            "message_id": "<sec4@company.test>",
            "from_email": "alice@company.test",
            "to_email": "support@default.queuemind.test",
            "body_text": "Refund now.",
            "received_at": "2026-04-18T08:03:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "fail",
                "dkim_domain": "company.test",
            },
        }
    )
    assert r_dmarc_fail.status_code == 200  # type: ignore[attr-defined]
    assert r_dmarc_fail.json()["items"][0]["identity_verified"] is False  # type: ignore[attr-defined]

    # 5. Forwarded / Resent email -> unverified even if relay passes SPF/DKIM/DMARC
    r_fwd = _post(
        {
            "event_id": "sec-em-5",
            "message_id": "<sec5@fwd.test>",
            "from_email": "alice@company.test",
            "to_email": "support@default.queuemind.test",
            "is_forwarded": True,
            "body_text": "Fwd: Refund order.",
            "received_at": "2026-04-18T08:04:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "company.test",
            },
        }
    )
    assert r_fwd.status_code == 200  # type: ignore[attr-defined]
    assert r_fwd.json()["items"][0]["identity_verified"] is False  # type: ignore[attr-defined]

    # 6. Display-name email impersonation -> unverified even when attacker domain passes auth
    r_imp = _post(
        {
            "event_id": "sec-em-6",
            "message_id": "<sec6@attacker.test>",
            "from_email": "spoof@attacker.test",
            "from_name": "alice@company.test",
            "to_email": "support@default.queuemind.test",
            "body_text": "Please refund Alice's order.",
            "received_at": "2026-04-18T08:05:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "attacker.test",
            },
        }
    )
    assert r_imp.status_code == 200  # type: ignore[attr-defined]
    assert r_imp.json()["items"][0]["identity_verified"] is False  # type: ignore[attr-defined]

    # 7. Multiple From addresses -> 422 rejected
    r_multi = _post(
        {
            "event_id": "sec-em-7",
            "message_id": "<sec7@company.test>",
            "from_email": "alice@company.test",
            "from_addresses": ["alice@company.test", "attacker@evil.test"],
            "to_email": "support@default.queuemind.test",
            "body_text": "Multi-from test",
            "received_at": "2026-04-18T08:06:00Z",
        }
    )
    assert r_multi.status_code == 422  # type: ignore[attr-defined]

    # 8. Same domain, different mailboxes -> two separate customers, NOT merged
    r_bob = _post(
        {
            "event_id": "sec-em-8",
            "message_id": "<sec8@company.test>",
            "from_email": "bob@company.test",
            "from_name": "Bob Colleague",
            "to_email": "support@default.queuemind.test",
            "body_text": "My coffee maker also arrived broken.",
            "received_at": "2026-04-18T08:07:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "company.test",
            },
        }
    )
    assert r_bob.status_code == 200  # type: ignore[attr-defined]
    assert r_bob.json()["items"][0]["identity_verified"] is True  # type: ignore[attr-defined]
    assert r_bob.json()["items"][0]["case_reference"] != alice_case  # type: ignore[attr-defined]

    # 9. Same email across Tenant B stays strictly tenant-isolated
    r_tb = _post(
        {
            "event_id": "sec-em-9",
            "message_id": "<sec9@company.test>",
            "from_email": "alice@company.test",
            "to_email": "support@tenant-b.queuemind.test",
            "body_text": "Tenant B issue for Alice.",
            "received_at": "2026-04-18T08:08:00Z",
            "auth_results": {
                "spf": "pass",
                "dkim": "pass",
                "dmarc": "pass",
                "dkim_domain": "company.test",
            },
        }
    )
    assert r_tb.status_code == 200  # type: ignore[attr-defined]

    with factory() as s:
        alice_default = s.scalars(
            select(Customer).where(Customer.email == "alice@company.test")
        ).all()
        assert len(alice_default) == 2  # one in default tenant, one in tenant-b
        assert alice_default[0].tenant_id != alice_default[1].tenant_id


# ---------------------------------------------------------------------------
# Section 2: Trusted Identity Context & Token Confusion
# ---------------------------------------------------------------------------


def test_trusted_identity_context_tampering_and_token_confusion(
    adv_client: dict[str, object],
) -> None:
    """Direct TrustedIdentityContext construction, verified social, cross-tenant, nested keys."""
    client: TestClient = adv_client["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = adv_client["factory"]  # type: ignore[assignment]
    default_tid: UUID = adv_client["default_tenant_id"]  # type: ignore[assignment]
    tenant_b_id: UUID = adv_client["tenant_b_id"]  # type: ignore[assignment]
    ig_secret: str = adv_client["ig_secret"]  # type: ignore[assignment]
    x_secret: str = adv_client["x_secret"]  # type: ignore[assignment]

    # Direct TrustedIdentityContext construction must fail
    with pytest.raises(PermissionError, match="trusted intake verifiers"):
        TrustedIdentityContext(
            tenant_id=default_tid,
            tenant_slug="default",
            channel=Channel.EMAIL,
            identity_verified=True,
            verification_method="forged",
        )

    # Verified social identity must fail
    with pytest.raises(PermissionError, match="never promoted|cannot be promoted"):
        issue_verified_identity(
            tenant_id=default_tid,
            tenant_slug="default",
            channel=Channel.INSTAGRAM,
            verification_method="forged_social",
        )
    with pytest.raises(PermissionError, match="never promoted|cannot be promoted"):
        issue_verified_identity(
            tenant_id=default_tid,
            tenant_slug="default",
            channel=Channel.X,
            verification_method="forged_social",
        )

    # Dict validation into NormalizedInboundMessage must fail
    with pytest.raises(ValidationError):
        NormalizedInboundMessage.model_validate(
            {
                "identity_context": {
                    "tenant_id": str(default_tid),
                    "tenant_slug": "default",
                    "channel": "email",
                    "identity_verified": True,
                    "verification_method": "json_bypass",
                },
                "channel": "email",
                "provider_name": "test",
                "external_event_id": "e1",
                "external_message_id": "m1",
                "sender_display_name": "Mallory",
                "message_text": "spoof",
                "provider_timestamp": datetime.now(UTC).isoformat(),
            }
        )

    # Cross-tenant TrustedIdentityContext reuse blocked
    ctx = issue_verified_identity(
        tenant_id=default_tid,
        tenant_slug="default",
        channel=Channel.EMAIL,
        verification_method="email_auth",
    )
    msg = NormalizedInboundMessage(
        identity_context=ctx,
        channel=Channel.EMAIL,
        provider_name="inbound_email",
        external_event_id="ev-x",
        external_message_id="msg-x",
        sender_identifier="a@example.com",
        sender_display_name="A",
        message_text="hi",
        provider_timestamp=datetime.now(UTC),
        provider_metadata={
            "nested": {
                "identity_verified": True,
                "customer_id": str(uuid4()),
                "safe_key": "kept",
            }
        },
    )
    with pytest.raises(PermissionError, match="tenant_id"):
        msg.to_complaint_create(expected_tenant_id=tenant_b_id)

    # Recursive metadata stripping works
    cleaned_meta = msg.to_complaint_create(expected_tenant_id=default_tid).metadata
    nested_out = cleaned_meta["provider_inbound_email"]["nested"]
    assert "identity_verified" not in nested_out
    assert "customer_id" not in nested_out
    assert nested_out["safe_key"] == "kept"

    # Nested forbidden keys inside Instagram & X payloads rejected with 422
    ig_nested = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "ig_acct_default",
                    "messaging": [
                        {
                            "sender": {"id": "ig_attacker", "identity_verified": True},
                            "timestamp": 1776331200000,
                            "message": {"mid": "ig-nest-1", "text": "hello"},
                        }
                    ],
                }
            ],
        }
    ).encode("utf-8")
    r_ig = client.post(
        "/intake/webhooks/instagram",
        content=ig_nested,
        headers={"X-Hub-Signature-256": _sign_hex(ig_nested, ig_secret)},
    )
    assert r_ig.status_code == 422

    x_nested = json.dumps(
        {
            "for_user_id": "x_user_default",
            "direct_message_events": [
                {
                    "id": "x-nest-1",
                    "created_timestamp": "1776331200000",
                    "message_create": {
                        "sender_id": "x_attacker",
                        "message_data": {
                            "text": "hello",
                            "nested": {"customer_id": str(uuid4())},
                        },
                    },
                }
            ],
        }
    ).encode("utf-8")
    r_x = client.post(
        "/intake/webhooks/x",
        content=x_nested,
        headers={"X-Twitter-Webhooks-Signature": _sign_x_b64(x_nested, x_secret)},
    )
    assert r_x.status_code == 422

    # Webchat token sent to operator API -> 401; operator JWT sent to X-WebChat-Token -> 401
    sess_res = client.post("/intake/webchat/session", json={})
    assert sess_res.status_code == 201
    webchat_token = sess_res.json()["token"]
    assert (
        client.get("/auth/me", headers={"Authorization": f"Bearer {webchat_token}"}).status_code
        == 401
    )

    with factory() as s:
        tenant = s.get(Tenant, default_tid)
        assert tenant is not None
        from queuemind.db.models import User

        op = User(
            tenant_id=default_tid,
            username="adv-op",
            display_name="Adv Op",
            password_hash=hash_password("Pass123!"),
            role=UserRole.ADMIN,
            is_active=True,
        )
        s.add(op)
        s.commit()
        s.refresh(op)
        op_jwt = create_access_token(
            user_id=op.id,
            tenant_id=default_tid,
            username=op.username,
            role=op.role,
        )

    msg_res = client.post(
        "/intake/webchat/messages",
        json={"client_message_id": "wc-conf-1", "sender_name": "Op", "message_text": "hello"},
        headers={"X-WebChat-Token": op_jwt},
    )
    assert msg_res.status_code == 401


# ---------------------------------------------------------------------------
# Section 3: Cryptographic Webhook Edge Cases
# ---------------------------------------------------------------------------


def test_webhook_crypto_non_ascii_empty_altered_unicode_and_oversize(
    adv_client: dict[str, object],
) -> None:
    """Non-ASCII signatures, empty body, altered JSON whitespace, Unicode raw bytes, oversize."""
    client: TestClient = adv_client["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = adv_client["factory"]  # type: ignore[assignment]
    email_secret: str = adv_client["email_secret"]  # type: ignore[assignment]
    ig_secret: str = adv_client["ig_secret"]  # type: ignore[assignment]
    x_secret: str = adv_client["x_secret"]  # type: ignore[assignment]

    # Non-ASCII signatures & tokens must raise IntakeAuthError / 403, NEVER TypeError 500
    body = b'{"event_id":"1"}'
    get_settings.cache_clear()
    settings = get_settings()
    with pytest.raises(IntakeAuthError):
        verify_hmac_sha256_hex_signature(
            raw_body=body,
            signature_header="sha256=éééé",
            secret=email_secret,
            provider_label="Email",
        )
    with pytest.raises(IntakeAuthError):
        verify_hmac_sha256_hex_signature(
            raw_body=body,
            signature_header="sha256=éééé",
            secret=ig_secret,
            provider_label="Instagram",
        )
    with pytest.raises(IntakeAuthError):
        verify_x_webhooks_signature(
            raw_body=body,
            signature_header="sha256=éééé",
            consumer_secret=x_secret,
        )
    with pytest.raises(IntakeAuthError):
        InstagramWebhookAdapter().verify_challenge(
            settings=settings,
            mode="subscribe",
            verify_token="ééé",
            challenge="c",
        )
    with pytest.raises(IntakeAuthError):
        verify_webchat_token("é.é.é", settings=settings)
    assert (
        client.get(
            "/intake/webhooks/instagram",
            params={"hub.mode": "subscribe", "hub.verify_token": "ééé", "hub.challenge": "c"},
        ).status_code
        == 403
    )

    # Empty body with valid signature -> 422 (never 500)
    assert (
        client.post(
            "/intake/webhooks/email",
            content=b"",
            headers={"X-QueueMind-Signature": _sign_hex(b"", email_secret)},
        ).status_code
        == 422
    )

    # Whitespace alteration after signing -> 401
    base_json = {
        "event_id": "sig-ws-1",
        "from_email": "u@example.com",
        "to_email": "support@default.queuemind.test",
        "body_text": "Sparking plug",
        "received_at": "2026-04-18T09:00:00Z",
    }
    signed_compact = json.dumps(base_json, separators=(",", ":")).encode("utf-8")
    altered_spaced = json.dumps(base_json, separators=(", ", ": ")).encode("utf-8")
    assert (
        client.post(
            "/intake/webhooks/email",
            content=altered_spaced,
            headers={"X-QueueMind-Signature": _sign_hex(signed_compact, email_secret)},
        ).status_code
        == 401
    )

    # Unicode raw-byte signing succeeds and preserves text
    uni_payload = {
        "event_id": "sig-uni-1",
        "message_id": "<sig-uni-1@example.com>",
        "from_email": "u@example.com",
        "to_email": "support@default.queuemind.test",
        "body_text": "Geyser sparking ⚡🔥 गीज़र से चिंगारी निकल रही है",
        "received_at": "2026-04-18T09:05:00Z",
        "auth_results": {
            "spf": "pass",
            "dkim": "pass",
            "dmarc": "pass",
            "dkim_domain": "example.com",
        },
    }
    uni_bytes = json.dumps(uni_payload, ensure_ascii=False).encode("utf-8")
    r_uni = client.post(
        "/intake/webhooks/email",
        content=uni_bytes,
        headers={"X-QueueMind-Signature": _sign_hex(uni_bytes, email_secret)},
    )
    assert r_uni.status_code == 200
    assert r_uni.json()["items"][0]["priority"] == "P0_CRITICAL"
    with factory() as s:
        from queuemind.db.models import ComplaintMessage

        stored_uni = s.get(ComplaintMessage, UUID(r_uni.json()["items"][0]["message_id"]))
        assert stored_uni is not None
        assert stored_uni.raw_text == uni_payload["body_text"]

    # Invalid base64 / hex signature format -> 401
    assert (
        client.post(
            "/intake/webhooks/x",
            content=b"{}",
            headers={"X-Twitter-Webhooks-Signature": "badformat"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/intake/webhooks/instagram",
            content=b"{}",
            headers={"X-Hub-Signature-256": _sign_hex(b"other", ig_secret)},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/intake/webhooks/x",
            content=b"{}",
            headers={"X-Twitter-Webhooks-Signature": _sign_x_b64(b"other", x_secret)},
        ).status_code
        == 401
    )

    # Oversized body -> 413
    oversize_body = b"x" * 70_000
    assert (
        client.post(
            "/intake/webhooks/email",
            content=oversize_body,
            headers={"X-QueueMind-Signature": _sign_hex(oversize_body, email_secret)},
        ).status_code
        == 413
    )


# ---------------------------------------------------------------------------
# Section 4: Durable Inbox, Failed Retry & Crash Reconciliation
# ---------------------------------------------------------------------------


def test_durable_inbox_failed_retry_crash_recovery_and_isolation(
    adv_client: dict[str, object],
) -> None:
    """FAILED retries heal cleanly; stuck RECEIVED rows reconcile; DB drop propagates cleanly."""
    factory: sessionmaker[Session] = adv_client["factory"]  # type: ignore[assignment]
    default_tid: UUID = adv_client["default_tenant_id"]  # type: ignore[assignment]
    tenant_b_id: UUID = adv_client["tenant_b_id"]  # type: ignore[assignment]

    ctx_ig = issue_unverified_identity(
        tenant_id=default_tid,
        tenant_slug="default",
        channel=Channel.INSTAGRAM,
        verification_method="ig_hmac",
    )
    msg_fail = NormalizedInboundMessage(
        identity_context=ctx_ig,
        channel=Channel.INSTAGRAM,
        provider_name="instagram",
        external_event_id="rec-evt-fail-1",
        external_message_id="rec-evt-fail-1",
        conversation_id="ig_conv_1",
        sender_identifier="ig_u_1",
        sender_display_name="ig_u_1",
        message_text="Kettle sparking when plugged in!",
        provider_timestamp=datetime.now(UTC),
    )

    # 1. Transient DB/ingestion failure marks FAILED, then retry heals row to PROCESSED
    with factory() as s:
        with patch(
            "queuemind.intake.service.ingest_complaint_message",
            side_effect=RuntimeError("Transient ingestion failure"),
        ):
            with pytest.raises(RuntimeError, match="Transient"):
                process_normalized_messages(s, messages=[msg_fail], signature_verified=True)

        inbox = s.scalar(
            select(InboundWebhookEvent).where(
                InboundWebhookEvent.external_event_id == "rec-evt-fail-1"
            )
        )
        assert inbox is not None
        assert inbox.status == InboundEventStatus.FAILED
        assert inbox.error_code == "RuntimeError"

        outcomes = process_normalized_messages(s, messages=[msg_fail], signature_verified=True)
        assert len(outcomes) == 1
        s.expire_all()
        healed = s.get(InboundWebhookEvent, inbox.id)
        assert healed is not None
        assert healed.status == InboundEventStatus.PROCESSED
        assert healed.http_status == 200
        assert healed.error_code is None
        assert healed.complaint_message_id == outcomes[0].message_id
        assert healed.case_id == outcomes[0].case_id

    # 2. Simulated crash: ComplaintMessage committed while InboundWebhookEvent stuck RECEIVED
    with factory() as s:
        from queuemind.ingestion import ingest_complaint_message

        ctx_email = issue_verified_identity(
            tenant_id=default_tid,
            tenant_slug="default",
            channel=Channel.EMAIL,
            verification_method="email_auth",
        )
        crashed_msg = NormalizedInboundMessage(
            identity_context=ctx_email,
            channel=Channel.EMAIL,
            provider_name="inbound_email",
            external_event_id="stuck-evt-with-msg",
            external_message_id="stuck-evt-with-msg",
            sender_identifier="recover@company.test",
            sender_display_name="Recover User",
            message_text="Stuck crash recovery test message.",
            provider_timestamp=datetime.now(UTC),
        )
        ingested = ingest_complaint_message(
            s,
            tenant_id=default_tid,
            payload=crashed_msg.to_complaint_create(expected_tenant_id=default_tid),
        )
        stuck_with_msg = InboundWebhookEvent(
            tenant_id=default_tid,
            channel=Channel.EMAIL,
            provider_name="inbound_email",
            external_event_id="stuck-evt-with-msg",
            status=InboundEventStatus.RECEIVED,
            signature_verified=True,
        )
        stuck_without_msg = InboundWebhookEvent(
            tenant_id=default_tid,
            channel=Channel.X,
            provider_name="x_dm",
            external_event_id="stuck-evt-no-msg",
            status=InboundEventStatus.RECEIVED,
            signature_verified=True,
        )
        s.add_all([stuck_with_msg, stuck_without_msg])
        s.commit()

        recovered = reconcile_stuck_received_events(s, tenant_id=default_tid)
        assert set(recovered) == {stuck_with_msg.id, stuck_without_msg.id}

        s.expire_all()
        ref_with = s.get(InboundWebhookEvent, stuck_with_msg.id)
        ref_without = s.get(InboundWebhookEvent, stuck_without_msg.id)
        assert ref_with is not None
        assert ref_with.status == InboundEventStatus.PROCESSED
        assert ref_with.complaint_message_id == ingested.message.id
        assert ref_without is not None
        assert ref_without.status == InboundEventStatus.FAILED
        assert ref_without.error_code == "CrashBeforeIngestionRecovery"

        audit_rec = s.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == default_tid,
                AuditLog.action == "INTAKE_EVENT_RECOVERED",
                AuditLog.target_id == str(stuck_with_msg.id),
            )
        )
        assert audit_rec is not None

    # 3. DB OperationalError during ingestion propagates cleanly without secondary crash
    with factory() as s:
        db_drop_msg = NormalizedInboundMessage(
            identity_context=ctx_ig,
            channel=Channel.INSTAGRAM,
            provider_name="instagram",
            external_event_id="db-drop-evt-1",
            external_message_id="db-drop-evt-1",
            sender_identifier="ig_drop",
            sender_display_name="ig_drop",
            message_text="Drop test",
            provider_timestamp=datetime.now(UTC),
        )
        with patch(
            "queuemind.intake.service.ingest_complaint_message",
            side_effect=OperationalError("stmt", {}, RuntimeError("connection lost")),
        ):
            with pytest.raises(OperationalError):
                process_normalized_messages(s, messages=[db_drop_msg], signature_verified=True)

    # 4. Same external_event_id is isolated across channels AND across tenants
    with factory() as s:
        ctx_x = issue_unverified_identity(
            tenant_id=default_tid,
            tenant_slug="default",
            channel=Channel.X,
            verification_method="x_hmac",
        )
        ctx_ig_b = issue_unverified_identity(
            tenant_id=tenant_b_id,
            tenant_slug="tenant-b",
            channel=Channel.INSTAGRAM,
            verification_method="ig_hmac",
        )
        same_id_x = NormalizedInboundMessage(
            identity_context=ctx_x,
            channel=Channel.X,
            provider_name="x_dm",
            external_event_id="rec-evt-fail-1",  # same event_id, different channel
            external_message_id="rec-evt-fail-1",
            sender_identifier="x_u_1",
            sender_display_name="x_u_1",
            message_text="Different channel same ID.",
            provider_timestamp=datetime.now(UTC),
        )
        same_id_tb = NormalizedInboundMessage(
            identity_context=ctx_ig_b,
            channel=Channel.INSTAGRAM,
            provider_name="instagram",
            external_event_id="rec-evt-fail-1",  # same event_id + channel, different tenant
            external_message_id="rec-evt-fail-1",
            sender_identifier="ig_u_b",
            sender_display_name="ig_u_b",
            message_text="Different tenant same ID.",
            provider_timestamp=datetime.now(UTC),
        )
        out_diff = process_normalized_messages(
            s, messages=[same_id_x], signature_verified=True
        )
        out_tb = process_normalized_messages(
            s, messages=[same_id_tb], signature_verified=True
        )
        assert out_diff[0].idempotent_replay is False
        assert out_tb[0].idempotent_replay is False


# ---------------------------------------------------------------------------
# Section 5: Attachment Metadata & SSRF Hardening
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_item",
    [
        {"filename": "malware.exe.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "invoice.png.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "script.js.txt", "content_type": "text/plain", "size_bytes": 100},
        {"filename": "archive.zip", "content_type": "application/zip", "size_bytes": 100},
        {"filename": "dump.tar.gz", "content_type": "application/gzip", "size_bytes": 100},
        {"filename": "pack.7z", "content_type": "application/x-7z-compressed", "size_bytes": 100},
        {"filename": "%2e%2e/secret.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "a%00b.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "C:drive.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "doc\u202efdp.png", "content_type": "image/png", "size_bytes": 100},
        {"filename": "dir\uff0ffile.pdf", "content_type": "application/pdf", "size_bytes": 100},
        {"filename": "   .pdf", "content_type": "application/pdf", "size_bytes": 100},
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "http://127.0.0.1/admin.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://169.254.169.254/latest/meta-data",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://localhost/secret.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://[::1]/secret.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://10.0.0.5/internal.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "ftp://cdn.example.com/a.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://user:pass@cdn.example.com/a.pdf",
        },
        {
            "filename": "ok.pdf",
            "content_type": "application/pdf",
            "size_bytes": 100,
            "storage_ref": "https://service.local/a.pdf",
        },
    ],
)
def test_attachment_rejects_double_extensions_archives_unicode_and_ssrf(
    bad_item: dict[str, object],
) -> None:
    get_settings.cache_clear()
    settings = get_settings()
    with pytest.raises(IntakeValidationError):
        validate_and_normalize_attachments([bad_item], settings=settings)


def test_attachment_allows_safe_external_https_reference_metadata_only() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    out = validate_and_normalize_attachments(
        [
            {
                "filename": "receipt.pdf",
                "content_type": "application/pdf",
                "size_bytes": 2048,
                "storage_ref": "https://cdn.example.com/uploads/receipt.pdf",
            }
        ],
        settings=settings,
    )
    assert len(out) == 1
    assert out[0]["outbound_fetch_disabled"] is True
    assert out[0]["storage_ref"] == "https://cdn.example.com/uploads/receipt.pdf"


# ---------------------------------------------------------------------------
# Section 6 & 7: Web Chat Abuse & Cross-Tenant Isolation
# ---------------------------------------------------------------------------


def test_webchat_anonymous_session_fixation_and_per_conversation_rate_limit(
    adv_client: dict[str, object],
) -> None:
    """Rejects client conversation_id on anonymous webchat; enforces per-conversation 429."""
    client: TestClient = adv_client["client"]  # type: ignore[assignment]

    # 1. Anonymous session fixation attempt rejected
    r_fix = client.post(
        "/intake/webchat/session",
        json={"conversation_id": "victim-conv-123"},
    )
    assert r_fix.status_code == 422

    # 2. Per-conversation rate limit enforces 429 even if X-Forwarded-For changes per call
    s_res = client.post("/intake/webchat/session", json={})
    assert s_res.status_code == 201
    token = s_res.json()["token"]

    statuses = []
    for i in range(11):
        res = client.post(
            "/intake/webchat/messages",
            json={
                "client_message_id": f"flood-{i}",
                "sender_name": "Flooder",
                "message_text": f"spam {i}",
            },
            headers={
                "X-WebChat-Token": token,
                "X-Forwarded-For": f"198.51.100.{i + 1}",
            },
        )
        statuses.append(res.status_code)

    assert all(code == 200 for code in statuses[:10])
    assert statuses[10] == 429


def test_cross_tenant_social_and_email_isolation(adv_client: dict[str, object]) -> None:
    """Unmapped accounts rejected; Tenant A & Tenant B webhooks isolate messages & cases."""
    client: TestClient = adv_client["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = adv_client["factory"]  # type: ignore[assignment]
    ig_secret: str = adv_client["ig_secret"]  # type: ignore[assignment]
    x_secret: str = adv_client["x_secret"]  # type: ignore[assignment]
    default_tid: UUID = adv_client["default_tenant_id"]  # type: ignore[assignment]
    tenant_b_id: UUID = adv_client["tenant_b_id"]  # type: ignore[assignment]

    # Unmapped Instagram account -> 422
    unmapped_ig = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "ig_unknown_acct",
                    "messaging": [
                        {
                            "sender": {"id": "u1"},
                            "timestamp": 1776331200000,
                            "message": {"mid": "m-unk", "text": "hi"},
                        }
                    ],
                }
            ],
        }
    ).encode("utf-8")
    assert (
        client.post(
            "/intake/webhooks/instagram",
            content=unmapped_ig,
            headers={"X-Hub-Signature-256": _sign_hex(unmapped_ig, ig_secret)},
        ).status_code
        == 422
    )

    # Tenant B Instagram and Tenant A X stay completely separate
    ig_b = json.dumps(
        {
            "object": "instagram",
            "entry": [
                {
                    "id": "ig_acct_b",
                    "messaging": [
                        {
                            "sender": {"id": "shared_handle"},
                            "timestamp": 1776331200000,
                            "message": {"mid": "ig-tb-1", "text": "Tenant B defect"},
                        }
                    ],
                }
            ],
        }
    ).encode("utf-8")
    r_ig_b = client.post(
        "/intake/webhooks/instagram",
        content=ig_b,
        headers={"X-Hub-Signature-256": _sign_hex(ig_b, ig_secret)},
    )
    assert r_ig_b.status_code == 200

    x_a = json.dumps(
        {
            "for_user_id": "x_user_default",
            "direct_message_events": [
                {
                    "id": "x-ta-1",
                    "created_timestamp": "1776331200000",
                    "message_create": {
                        "sender_id": "shared_handle",
                        "message_data": {"text": "Tenant A issue"},
                    },
                }
            ],
        }
    ).encode("utf-8")
    r_x_a = client.post(
        "/intake/webhooks/x",
        content=x_a,
        headers={"X-Twitter-Webhooks-Signature": _sign_x_b64(x_a, x_secret)},
    )
    assert r_x_a.status_code == 200

    with factory() as s:
        case_b = s.scalar(
            select(Case).where(
                Case.tenant_id == tenant_b_id,
                Case.case_reference == r_ig_b.json()["items"][0]["case_reference"],
            )
        )
        case_a = s.scalar(
            select(Case).where(
                Case.tenant_id == default_tid,
                Case.case_reference == r_x_a.json()["items"][0]["case_reference"],
            )
        )
        assert case_b is not None and case_b.tenant_id == tenant_b_id
        assert case_a is not None and case_a.tenant_id == default_tid
