"""Stage 3 security, policy validation, draft lifecycle, intent drift, and delivery tests."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.audit import verify_audit_chain
from queuemind.config import get_settings
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import (
    Case,
    CaseMessage,
    ResponseDeliveryAttempt,
    ResponseDraft,
    Tenant,
)
from queuemind.db.session import get_db
from queuemind.enums import (
    Channel,
    DeliveryStatus,
    DraftStatus,
    UserRole,
)
from queuemind.ingestion import ingest_complaint_message
from queuemind.responses.delivery import (
    MockEmailDeliveryAdapter,
    deliver_response_draft,
)
from queuemind.schemas.complaint import ComplaintMessageCreate
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def response_ctx(
    db_session_factory: sessionmaker[Session],
) -> Generator[dict[str, object], None, None]:
    get_settings.cache_clear()
    with db_session_factory() as s:
        seed_database(s)
        agent_user = create_user(
            s,
            username="r-agent",
            display_name="Response Agent",
            password="Password123!",
            role=UserRole.SUPPORT_AGENT,
        )
        mgr_user = create_user(
            s,
            username="r-mgr",
            display_name="Response Manager",
            password="Password123!",
            role=UserRole.SUPPORT_MANAGER,
        )
        mgr2_user = create_user(
            s,
            username="r-mgr2",
            display_name="Second Manager",
            password="Password123!",
            role=UserRole.SUPPORT_MANAGER,
        )
        tenant_b = Tenant(slug="resp-tenant-b", name="Tenant B", is_active=True)
        s.add(tenant_b)
        s.commit()
        s.refresh(tenant_b)
        user_b = create_user(
            s,
            tenant_id=tenant_b.id,
            username="r-admin-b",
            display_name="Tenant B Admin",
            password="Password123!",
            role=UserRole.ADMIN,
        )

    app = create_app()

    def _override_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    yield {
        "client": client,
        "factory": db_session_factory,
        "agent_token": create_access_token(
            user_id=agent_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            username=agent_user.username,
            role=agent_user.role,
        ),
        "mgr_token": create_access_token(
            user_id=mgr_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            username=mgr_user.username,
            role=mgr_user.role,
        ),
        "mgr2_token": create_access_token(
            user_id=mgr2_user.id,
            tenant_id=DEFAULT_TENANT_ID,
            username=mgr2_user.username,
            role=mgr2_user.role,
        ),
        "tenant_b_id": tenant_b.id,
        "tenant_b_token": create_access_token(
            user_id=user_b.id,
            tenant_id=tenant_b.id,
            username=user_b.username,
            role=user_b.role,
        ),
    }


def _first_msg_id(factory: sessionmaker[Session], case_ref: str) -> str:
    with factory() as s:
        case = s.scalar(
            select(Case).where(Case.tenant_id == DEFAULT_TENANT_ID, Case.case_reference == case_ref)
        )
        assert case is not None
        link = s.scalar(select(CaseMessage).where(CaseMessage.case_id == case.id).limit(1))
        assert link is not None
        return str(link.message_id)


def test_full_draft_lifecycle_edit_reapproval_and_simulated_delivery(
    response_ctx: dict[str, object],
) -> None:
    """Draft lifecycle: pending approval -> edit invalidates approval -> re-approve -> deliver."""
    client: TestClient = response_ctx["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = response_ctx["factory"]  # type: ignore[assignment]
    agent_tok: str = response_ctx["agent_token"]  # type: ignore[assignment]
    mgr_tok: str = response_ctx["mgr_token"]  # type: ignore[assignment]
    mgr2_tok: str = response_ctx["mgr2_token"]  # type: ignore[assignment]

    msg_id = _first_msg_id(factory, "CASE-0004")

    # 1. Agent creates a grounded refund-discrepancy draft (no bank-settlement fabrication)
    create_res = client.post(
        "/cases/CASE-0004/drafts",
        json={
            "language": "en",
            "intent_summary": "Clarify refund status vs bank receipt for #778899",
            "customer_sentiment": "FRUSTRATED",
            "response_type": "REFUND_PROPOSAL",
            "response_text": (
                "Thank you for contacting us regarding order #778899. Our internal billing record "
                "cannot confirm bank settlement yet; a support manager is reviewing."
            ),
            "evidence_references": [
                {
                    "ref_id": "case:CASE-0004",
                    "provenance": "ai_inference",
                    "source_label": "Case Summary",
                    "summary": "CASE-0004 refund discrepancy case",
                },
                {
                    "ref_id": f"msg:{msg_id}",
                    "provenance": "customer_reported",
                    "source_label": "Customer Message",
                    "summary": "Customer says refund has not arrived in bank account.",
                },
                {
                    "ref_id": "verification:refund",
                    "provenance": "unverified_external_claim",
                    "source_label": "Refund Verifier",
                    "summary": "Bank settlement not verified.",
                    "is_mock_source": True,
                },
            ],
            "resolution_proposal": {
                "proposed_action": "REFUND",
                "reason": "Reconcile refund processing with payment gateway.",
                "relevant_evidence": [f"msg:{msg_id}", "verification:refund"],
                "preconditions": ["Manager approval required"],
                "customer_intent": "Verify refund status for #778899",
                "expected_operator_role": "support_manager",
                "requires_approval": True,
                "unresolved_uncertainty": ["bank_settlement_confirmation"],
            },
            "confidence": 0.99,  # High confidence must NOT bypass approval!
        },
        headers=_auth_header(agent_tok),
    )
    assert create_res.status_code == 201
    draft = create_res.json()
    draft_id = draft["draft_id"]
    assert draft["status"] == DraftStatus.PENDING_APPROVAL.value
    assert draft["requires_approval"] is True
    assert draft["approval_id"] is not None

    # 2. Unauthorized agent cannot approve
    r_unauth = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/decision",
        json={"decision": "APPROVED"},
        headers=_auth_header(agent_tok),
    )
    assert r_unauth.status_code == 403

    # 3. Delivery fails before approval
    r_pre_del = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr_tok), "Idempotency-Key": "del-pre-1"},
    )
    assert r_pre_del.status_code == 409

    # 4. Manager approves draft
    r_app = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/decision",
        json={"decision": "APPROVED", "comment": "Verified tone & mock caveat"},
        headers=_auth_header(mgr_tok),
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == DraftStatus.APPROVED.value
    assert r_app.json()["approved_text"] == draft["response_text"]

    # 5. Editing an APPROVED draft transitions to EDITED, clears approved_text, cancels Approval!
    edited_text = (
        "Thank you for following up on order #778899. Our team cannot confirm bank "
        "settlement yet; a manager is escalating a payment gateway verification check."
    )
    r_edit = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/edit",
        json={"response_text": edited_text, "edit_note": "Clarify escalation phrasing"},
        headers=_auth_header(mgr_tok),
    )
    assert r_edit.status_code == 200
    edited = r_edit.json()
    assert edited["status"] == DraftStatus.EDITED.value
    assert edited["approved_text"] is None
    assert edited["original_text"] == draft["response_text"]
    assert edited["response_text"] == edited_text

    # Delivery MUST now be rejected until re-approved
    r_post_edit_del = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr_tok), "Idempotency-Key": "del-edited-blocked"},
    )
    assert r_post_edit_del.status_code == 409

    # Re-submit edited draft by mgr, then approve by mgr2 (separation of duties!)
    r_sub = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/submit-approval",
        headers=_auth_header(mgr_tok),
    )
    assert r_sub.status_code == 200
    assert r_sub.json()["status"] == DraftStatus.PENDING_APPROVAL.value

    # Self-approval by submitter mgr is blocked!
    assert (
        client.post(
            f"/cases/CASE-0004/drafts/{draft_id}/decision",
            json={"decision": "APPROVED"},
            headers=_auth_header(mgr_tok),
        ).status_code
        == 403
    )

    # Different manager mgr2 approves
    r_reapp = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/decision",
        json={"decision": "APPROVED"},
        headers=_auth_header(mgr2_tok),
    )
    assert r_reapp.status_code == 200
    assert r_reapp.json()["approved_text"] == edited_text

    # 6. Deliver (simulated) + idempotent replay + duplicate-key block
    r_del1 = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr2_tok), "Idempotency-Key": "del-real-1"},
    )
    assert r_del1.status_code == 200
    del1 = r_del1.json()
    assert del1["status"] == DeliveryStatus.DELIVERY_SUCCEEDED.value
    assert del1["is_simulated"] is True
    assert del1["delivered_text"] == edited_text
    assert del1["response_payload"]["real_message_sent"] is False

    # Replay same idempotency key -> deduplicated
    r_del_replay = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr2_tok), "Idempotency-Key": "del-real-1"},
    )
    assert r_del_replay.status_code == 200
    assert r_del_replay.json()["deduplicated"] is True

    # New key after SENT -> 409 duplicate delivery blocked!
    r_del_dup = client.post(
        f"/cases/CASE-0004/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr2_tok), "Idempotency-Key": "del-real-2"},
    )
    assert r_del_dup.status_code == 409

    with factory() as s:
        audit_check = verify_audit_chain(s, DEFAULT_TENANT_ID)
        assert audit_check.valid is True, audit_check.errors


def test_fabricated_evidence_bank_claims_and_p0_safety_lock(
    response_ctx: dict[str, object],
) -> None:
    """Blocks fabricated refs, bank settlement claims, P0 troubleshooting, legal/fraud errors."""
    client: TestClient = response_ctx["client"]  # type: ignore[assignment]
    agent_tok: str = response_ctx["agent_token"]  # type: ignore[assignment]
    mgr_tok: str = response_ctx["mgr_token"]  # type: ignore[assignment]

    # 1. Fabricated evidence reference -> 422
    r_fab = client.post(
        "/cases/CASE-0001/drafts",
        json={
            "intent_summary": "Delivery update",
            "response_type": "STATUS_UPDATE",
            "response_text": "Checking order #45891.",
            "evidence_references": [
                {
                    "ref_id": f"msg:{uuid4()}",  # non-existent UUID
                    "provenance": "verified_company_record",
                    "source_label": "Fabricated",
                    "summary": "Fake warehouse log",
                }
            ],
        },
        headers=_auth_header(agent_tok),
    )
    assert r_fab.status_code == 422

    # Cross-case reference inside CASE-0001 -> 422
    r_cross_case_ev = client.post(
        "/cases/CASE-0001/drafts",
        json={
            "intent_summary": "Delivery update",
            "response_type": "STATUS_UPDATE",
            "response_text": "Checking order #45891.",
            "evidence_references": [
                {
                    "ref_id": "case:CASE-0002",
                    "provenance": "ai_inference",
                    "source_label": "Wrong Case",
                    "summary": "Other case ref",
                }
            ],
        },
        headers=_auth_header(agent_tok),
    )
    assert r_cross_case_ev.status_code == 422

    # 2. P0 safety case: unsafe troubleshooting saved -> NEEDS_REVIEW (blocked from approval)
    r_p0_bad = client.post(
        "/cases/CASE-0003/drafts",
        json={
            "intent_summary": "Electrical sparking geyser",
            "response_type": "TROUBLESHOOTING_GUIDANCE",
            "safety_escalation": False,
            "response_text": (
                "Please plug it back in and restart the unit to verify if sparking stops."
            ),
            "evidence_references": [
                {
                    "ref_id": "case:CASE-0003",
                    "provenance": "ai_inference",
                    "source_label": "Case",
                    "summary": "Safety case",
                }
            ],
        },
        headers=_auth_header(agent_tok),
    )
    assert r_p0_bad.status_code == 201
    p0_bad = r_p0_bad.json()
    assert p0_bad["status"] == DraftStatus.NEEDS_REVIEW.value
    assert p0_bad["policy_validation"]["valid"] is False
    assert p0_bad["approval_id"] is None

    assert (
        client.post(
            f"/cases/CASE-0003/drafts/{p0_bad['draft_id']}/decision",
            json={"decision": "APPROVED"},
            headers=_auth_header(mgr_tok),
        ).status_code
        == 409
    )

    # 3. Bank settlement / false refund executed claim blocked
    val_bank = client.post(
        "/cases/CASE-0004/drafts/validate",
        json={
            "intent_summary": "Refund",
            "response_type": "REFUND_PROPOSAL",
            "response_text": (
                "Good news, the refund has been credited to your bank account already!"
            ),
        },
        headers=_auth_header(agent_tok),
    )
    assert val_bank.status_code == 200
    assert val_bank.json()["valid"] is False

    # 4. Legal liability admission & confirmed fraud assertion blocked
    val_legal = client.post(
        "/cases/CASE-0007/drafts/validate",
        json={
            "intent_summary": "Legal notice",
            "response_type": "LEGAL_ESCALATION",
            "response_text": "We admit full legal liability for the issue.",
        },
        headers=_auth_header(agent_tok),
    )
    assert val_legal.status_code == 200
    assert val_legal.json()["valid"] is False

    val_fraud = client.post(
        "/cases/CASE-0005/drafts/validate",
        json={
            "intent_summary": "Fraud allegation",
            "response_type": "FRAUD_ESCALATION",
            "response_text": (
                "We confirm our installer committed fraud in this confirmed fraud incident."
            ),
        },
        headers=_auth_header(agent_tok),
    )
    assert val_fraud.status_code == 200
    assert val_fraud.json()["valid"] is False


def test_intent_change_after_drafting_supersedes_draft_and_cross_tenant_blocked(
    response_ctx: dict[str, object],
) -> None:
    """Follow-up withdrawing cancellation supersedes draft; cross-tenant returns 404."""
    client: TestClient = response_ctx["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = response_ctx["factory"]  # type: ignore[assignment]
    agent_tok: str = response_ctx["agent_token"]  # type: ignore[assignment]
    mgr_tok: str = response_ctx["mgr_token"]  # type: ignore[assignment]
    tenant_b_tok: str = response_ctx["tenant_b_token"]  # type: ignore[assignment]

    # Ingest verified email requesting cancellation
    now = datetime.now(UTC)
    with factory() as s:
        res1 = ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="s3-intent-1",
                sender_name="Intent Buyer",
                sender_identifier="intent.buyer@example.com",
                raw_text="Cancel my order #88001 immediately!",
                received_at=now,
                metadata={"identity_verified": True, "order_reference": "88001"},
            ),
        )
        case_ref = res1.case.case_reference

    # Create pending cancellation proposal draft
    d_res = client.post(
        f"/cases/{case_ref}/drafts",
        json={
            "intent_summary": "Cancel order #88001",
            "response_type": "CANCELLATION_PROPOSAL",
            "response_text": (
                "Pending manager approval, we are reviewing your cancellation for order #88001."
            ),
            "resolution_proposal": {
                "proposed_action": "ORDER_CANCELLATION",
                "reason": "Customer requested cancellation.",
                "customer_intent": "Cancel #88001",
                "expected_operator_role": "support_manager",
                "requires_approval": True,
                "proposed_payload": {"order_reference": "88001"},
            },
        },
        headers=_auth_header(agent_tok),
    )
    assert d_res.status_code == 201
    draft_id = d_res.json()["draft_id"]

    # Cross-tenant read & decision MUST return 404
    assert (
        client.get(
            f"/cases/{case_ref}/drafts/{draft_id}", headers=_auth_header(tenant_b_tok)
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/cases/{case_ref}/drafts/{draft_id}/decision",
            json={"decision": "APPROVED"},
            headers=_auth_header(tenant_b_tok),
        ).status_code
        == 404
    )

    # Customer sends follow-up withdrawing cancellation!
    with factory() as s:
        ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="s3-intent-2",
                sender_name="Intent Buyer",
                sender_identifier="intent.buyer@example.com",
                raw_text=(
                    "Never mind! Order #88001 arrived today, please keep it and do not cancel."
                ),
                received_at=now + timedelta(minutes=5),
                metadata={"identity_verified": True, "order_reference": "88001"},
            ),
        )

    # Draft must now be SUPERSEDED & stale; attempting approval returns 409!
    get_res = client.get(f"/cases/{case_ref}/drafts/{draft_id}", headers=_auth_header(mgr_tok))
    assert get_res.status_code == 200
    assert get_res.json()["status"] == DraftStatus.SUPERSEDED.value
    assert get_res.json()["stale"] is True

    app_stale = client.post(
        f"/cases/{case_ref}/drafts/{draft_id}/decision",
        json={"decision": "APPROVED"},
        headers=_auth_header(mgr_tok),
    )
    assert app_stale.status_code == 409


def test_failed_delivery_keeps_draft_deliverable_for_retry_and_preserves_multilingual(
    response_ctx: dict[str, object],
) -> None:
    """Failed delivery sets DELIVERY_FAILED (not SENT), allowing retry; Hinglish preserved."""
    client: TestClient = response_ctx["client"]  # type: ignore[assignment]
    factory: sessionmaker[Session] = response_ctx["factory"]  # type: ignore[assignment]
    agent_tok: str = response_ctx["agent_token"]  # type: ignore[assignment]
    mgr_tok: str = response_ctx["mgr_token"]  # type: ignore[assignment]

    d_res = client.post(
        "/cases/CASE-0006/drafts",
        json={
            "detected_language": "hi-Latn",
            "language": "hi-Latn",
            "intent_summary": "AC remote working issue (Hinglish)",
            "response_type": "TROUBLESHOOTING_GUIDANCE",
            "response_text": (
                "Namaste! Aapke Split AC (CASE-0006) ke remote ke naye batteries "
                "check karein aur cooling mode verify karein."
            ),
        },
        headers=_auth_header(agent_tok),
    )
    assert d_res.status_code == 201
    draft_id = UUID(d_res.json()["draft_id"])
    assert d_res.json()["language"] == "hi-Latn"
    assert d_res.json()["detected_language"] == "hi-Latn"

    assert (
        client.post(
            f"/cases/CASE-0006/drafts/{draft_id}/decision",
            json={"decision": "APPROVED"},
            headers=_auth_header(mgr_tok),
        ).status_code
        == 200
    )

    # First delivery attempt fails cleanly -> status DELIVERY_FAILED (never SENT!)
    with factory() as s:
        fail_res = deliver_response_draft(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            case_ref_or_id="CASE-0006",
            draft_id=draft_id,
            actor_username="r-mgr",
            actor_role=UserRole.SUPPORT_MANAGER,
            idempotency_key="retry-key-1",
            delivery_registry={
                Channel.EMAIL: MockEmailDeliveryAdapter(fail_with="Simulated SMTP 503"),
                Channel.WEBSITE_CHAT: MockEmailDeliveryAdapter(fail_with="Simulated 503"),
            },
        )
        assert fail_res.status == DeliveryStatus.DELIVERY_FAILED
        stored = s.get(ResponseDraft, draft_id)
        assert stored is not None
        assert stored.status == DraftStatus.DELIVERY_FAILED

    # Retry with new Idempotency-Key via endpoint succeeds -> SENT
    r_retry = client.post(
        f"/cases/CASE-0006/drafts/{draft_id}/deliver",
        json={},
        headers={**_auth_header(mgr_tok), "Idempotency-Key": "retry-key-2"},
    )
    assert r_retry.status_code == 200
    assert r_retry.json()["status"] == DeliveryStatus.DELIVERY_SUCCEEDED.value
    assert r_retry.json()["is_simulated"] is True

    with factory() as s:
        stored_after = s.get(ResponseDraft, draft_id)
        assert stored_after is not None
        assert stored_after.status == DraftStatus.SENT
        attempts = s.scalars(
            select(ResponseDeliveryAttempt).where(ResponseDeliveryAttempt.draft_id == draft_id)
        ).all()
        assert len(attempts) == 2
        audit_ok = verify_audit_chain(s, DEFAULT_TENANT_ID)
        assert audit_ok.valid is True, audit_ok.errors
