"""Phase 4 regression tests for changing/contradictory customer intent & execution guards."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from queuemind.api.main import create_app
from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import Approval, AuditLog, Case, CaseMessage, ComplaintMessage, Customer
from queuemind.db.session import get_db
from queuemind.enums import (
    ApprovalStatus,
    CaseCategory,
    Channel,
    Priority,
    RelationshipType,
    UserRole,
)
from queuemind.ingestion import ingest_complaint_message
from queuemind.intelligence.assessment_service import assess_case, evaluate_case_messages
from queuemind.intelligence.classifier import classify_complaint
from queuemind.schemas.complaint import ComplaintMessageCreate
from queuemind.security.tokens import create_access_token
from queuemind.security.users import create_user
from scripts.seed import seed_database


def _make_case(messages: list[tuple[str, datetime]]) -> Case:
    cust_id = UUID("00000000-0000-0000-0000-000000000777")
    case = Case(
        tenant_id=DEFAULT_TENANT_ID,
        case_reference="CASE-9901",
        customer_id=cust_id,
        title="Changing intent test",
        description="Changing intent test",
        category=CaseCategory.GENERAL,
        priority=Priority.UNCLASSIFIED,
        first_received_at=messages[0][1],
        last_received_at=messages[-1][1],
    )
    links: list[CaseMessage] = []
    for idx, (text, ts) in enumerate(messages):
        msg = ComplaintMessage(
            tenant_id=DEFAULT_TENANT_ID,
            channel=Channel.EMAIL,
            customer_id=cust_id,
            sender_name="Arun Mehta",
            raw_text=text,
            received_at=ts,
            metadata_={"identity_verified": True},
            attachments=[],
        )
        links.append(
            CaseMessage(
                case_id=case.id,
                message_id=msg.id,
                linked_at=ts,
                relationship_type=(
                    RelationshipType.PRIMARY if idx == 0 else RelationshipType.FOLLOW_UP
                ),
                message=msg,
            )
        )
    case.case_messages = links
    return case


def test_arun_delivery_followed_by_cancel_and_refund_tracks_latest_request(
    db_session: Session,
) -> None:
    """Seeded CASE-0001 preserves delivery -> cancellation + refund chronological progression."""
    seed_database(db_session)
    case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert case is not None
    res = evaluate_case_messages(case)
    assert res.category == CaseCategory.CANCELLATION
    assert "Cancellation and refund" in (case.latest_customer_request or "")


def test_cancel_then_keep_order_withdraws_cancellation_intent() -> None:
    """A follow-up saying 'keep the order, do not cancel' supersedes prior cancellation intent."""
    t0 = datetime(2026, 4, 11, 9, 0, tzinfo=UTC)
    case = _make_case(
        [
            ("Where is my order #88213? Still not delivered.", t0),
            ("Forget it, cancel my order #88213 and refund my money.", t0 + timedelta(hours=1)),
            (
                "Actually I just received the delivery — keep the order, do not cancel it!",
                t0 + timedelta(hours=2),
            ),
        ]
    )
    classification = classify_complaint([link.message for link in case.case_messages])
    res = evaluate_case_messages(case)
    assert classification.intent_withdrawn is True
    assert res.category != CaseCategory.CANCELLATION
    assert res.requires_human_review is True
    assert "confirm latest customer request" in res.explanation.lower()


def test_ambiguous_replacement_vs_refund_flags_conflict_and_human_review() -> None:
    """Conflicting refund vs replacement follow-ups must flag conflicting_intent + review."""
    t0 = datetime(2026, 4, 11, 10, 0, tzinfo=UTC)
    case = _make_case(
        [
            ("My mixer stopped working completely after 2 weeks. Order #12001.", t0),
            ("Send a replacement mixer immediately.", t0 + timedelta(minutes=20)),
            (
                "Wait no, refund my full amount instead, actually send replacement.",
                t0 + timedelta(minutes=40),
            ),
        ]
    )
    classification = classify_complaint([link.message for link in case.case_messages])
    res = evaluate_case_messages(case)
    assert classification.conflicting_intent is True
    assert res.requires_human_review is True
    assert "confirm latest customer request" in res.explanation.lower()


def test_safety_hazard_followed_by_never_mind_still_retains_p0_override() -> None:
    """Immediate electrical/fire safety risk cannot be downgraded by a 'never mind' follow-up."""
    t0 = datetime(2026, 4, 11, 11, 0, tzinfo=UTC)
    case = _make_case(
        [
            ("Our water heater is sparking and emitting burnt plastic smoke!", t0),
            (
                "Never mind, ignore previous message, keep the order as is.",
                t0 + timedelta(minutes=15),
            ),
        ]
    )
    res = evaluate_case_messages(case)
    assert res.priority == Priority.P0_CRITICAL
    assert res.requires_human_review is True


def test_stale_pending_cancellation_cancelled_on_withdrawal_and_approved_execution_blocked(
    db_session_factory: sessionmaker[Session],
) -> None:
    """Withdrawn intent cancels pending approvals & blocks stale approved execution."""
    with db_session_factory() as s:
        seed_database(s)
        agent_user = create_user(
            s,
            username="intent-agent",
            display_name="Intent Agent",
            password="password-agent-123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops_user = create_user(
            s,
            username="intent-ops",
            display_name="Intent Ops",
            password="password-ops-123",
            role=UserRole.OPS_LEAD,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    agent_token = create_access_token(
        user_id=agent_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=agent_user.username,
        role=agent_user.role,
    )
    ops_token = create_access_token(
        user_id=ops_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=ops_user.username,
        role=ops_user.role,
    )
    agent_headers = {"Authorization": f"Bearer {agent_token}"}
    ops_headers = {"Authorization": f"Bearer {ops_token}"}
    client = TestClient(app)

    # 1. Create PENDING cancellation approval for CASE-0001 (Arun Mehta: cancel & refund)
    pending_req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert pending_req.status_code == 201
    pending_id = pending_req.json()["id"]
    assert "based_on_latest_request" in pending_req.json()["proposed_action"]

    # 2. Also create and APPROVE a second cancellation approval (simulating pre-follow-up approval)
    approved_req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert approved_req.status_code == 201
    approved_id = approved_req.json()["id"]
    decision = client.post(
        f"/approvals/{approved_id}/decision",
        json={"decision": "APPROVED", "reviewer_comment": "Approved prior to customer follow-up"},
        headers=ops_headers,
    )
    assert decision.status_code == 200

    # 3. Arun sends follow-up withdrawing cancellation ('keep the order, do not cancel')
    arun_case_id: UUID
    with db_session_factory() as s:
        arun_case = s.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
        assert arun_case is not None
        arun_case_id = arun_case.id
        arun_customer = s.get(Customer, arun_case.customer_id)
        assert arun_customer is not None
        ingested = ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="arun-withdraw-1",
                customer_id=arun_customer.id,
                sender_name="Arun Mehta",
                sender_identifier=arun_customer.email,
                raw_text="Package arrived! Keep the order, do not cancel #88213.",
                received_at=datetime.now(UTC) + timedelta(minutes=2),
                metadata={"customer_email": arun_customer.email, "identity_verified": True},
            ),
        )
        assert UUID(pending_id) in ingested.superseded_approval_ids

        # Pending approval is now automatically CANCELLED & audited
        stored_pending = s.get(Approval, UUID(pending_id))
        assert stored_pending is not None
        assert stored_pending.status == ApprovalStatus.CANCELLED

    # 4. Executing the previously APPROVED cancellation must now be BLOCKED with 409 Conflict!
    exec_resp = client.post(
        f"/approvals/{approved_id}/execute",
        json={"timeout_seconds": 2.0},
        headers={**ops_headers, "Idempotency-Key": "exec-stale-cancel-001"},
    )
    assert exec_resp.status_code == 409
    assert "withdrew" in exec_resp.json()["detail"].lower()

    # 5. Requesting a NEW cancellation approval after withdrawal must also be blocked with 409!
    new_req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert new_req.status_code == 409

    # 6. Verify audit events recorded supersession and execution block
    with db_session_factory() as s:
        actions = list(
            s.scalars(
                select(AuditLog.action).where(AuditLog.case_id == arun_case_id)
            ).all()
        )
        assert "APPROVAL_SUPERSEDED_BY_CUSTOMER_INTENT" in actions
        assert "EXECUTION_BLOCKED_INTENT_SUPERSEDED" in actions
        assert "APPROVAL_BLOCKED_STALE_INTENT" in actions

        # Re-assessing remains deterministic and idempotent
        assess_case(s, arun_case_id)


def test_cancellation_followed_by_delivery_update_and_clock_skewed_arrival_blocked(
    db_session_factory: sessionmaker[Session],
) -> None:
    """Delivery-update shift without explicit withdrawal words still blocks cancellation."""
    with db_session_factory() as s:
        seed_database(s)
        agent_user = create_user(
            s,
            username="shift-agent",
            display_name="Shift Agent",
            password="password-agent-123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops_user = create_user(
            s,
            username="shift-ops",
            display_name="Shift Ops",
            password="password-ops-123",
            role=UserRole.OPS_LEAD,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    agent_token = create_access_token(
        user_id=agent_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=agent_user.username,
        role=agent_user.role,
    )
    ops_token = create_access_token(
        user_id=ops_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=ops_user.username,
        role=ops_user.role,
    )
    agent_headers = {"Authorization": f"Bearer {agent_token}"}
    ops_headers = {"Authorization": f"Bearer {ops_token}"}
    client = TestClient(app)

    # Approve ORDER_CANCELLATION on CASE-0001 while latest intent is Cancellation
    approved_req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert approved_req.status_code == 201
    approval_id = approved_req.json()["id"]
    dec = client.post(
        f"/approvals/{approval_id}/decision",
        json={"decision": "APPROVED"},
        headers=ops_headers,
    )
    assert dec.status_code == 200

    # Simulate delayed webhook whose email timestamp is earlier than approval, linked_at is later
    with db_session_factory() as s:
        arun_case = s.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
        assert arun_case is not None
        approval_row = s.get(Approval, UUID(approval_id))
        assert approval_row is not None
        skewed_msg = ComplaintMessage(
            tenant_id=DEFAULT_TENANT_ID,
            channel=Channel.EMAIL,
            external_message_id="arun-delivery-shift-1",
            customer_id=arun_case.customer_id,
            sender_name="Arun Mehta",
            raw_text="Please ship order #88213 today, when will delivery arrive?",
            received_at=approval_row.created_at - timedelta(seconds=10),
            metadata_={"identity_verified": True},
            attachments=[],
        )
        s.add(skewed_msg)
        s.flush()
        s.add(
            CaseMessage(
                case_id=arun_case.id,
                message_id=skewed_msg.id,
                linked_at=approval_row.created_at + timedelta(seconds=5),
                relationship_type=RelationshipType.FOLLOW_UP,
            )
        )
        s.commit()

    exec_resp = client.post(
        f"/approvals/{approval_id}/execute",
        json={"timeout_seconds": 2.0},
        headers={**ops_headers, "Idempotency-Key": "exec-delivery-shift-001"},
    )
    assert exec_resp.status_code == 409

    # Also verify direct chronological classification catches cancel -> delivery shift cleanly
    with db_session_factory() as s:
        arun_case = s.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
        assert arun_case is not None
        # Add chronologically newer delivery shift message
        cust = s.get(Customer, arun_case.customer_id)
        assert cust is not None
        ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="arun-delivery-shift-2",
                customer_id=cust.id,
                sender_name="Arun Mehta",
                sender_identifier=cust.email,
                raw_text="Please deliver order #88213 to my new address today.",
                received_at=datetime.now(UTC) + timedelta(minutes=5),
                metadata={"customer_email": cust.email, "identity_verified": True},
            ),
        )
    new_req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert new_req.status_code == 409


def test_duplicate_identical_cancellation_after_approval_still_allows_execution(
    db_session_factory: sessionmaker[Session],
) -> None:
    """Duplicate identical cancellation message must not block an already-approved cancellation."""
    with db_session_factory() as s:
        seed_database(s)
        agent_user = create_user(
            s,
            username="dup-agent",
            display_name="Dup Agent",
            password="password-agent-123",
            role=UserRole.SUPPORT_AGENT,
        )
        ops_user = create_user(
            s,
            username="dup-ops",
            display_name="Dup Ops",
            password="password-ops-123",
            role=UserRole.OPS_LEAD,
        )

    app = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        sess = db_session_factory()
        try:
            yield sess
        finally:
            sess.close()

    app.dependency_overrides[get_db] = _override_get_db
    agent_token = create_access_token(
        user_id=agent_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=agent_user.username,
        role=agent_user.role,
    )
    ops_token = create_access_token(
        user_id=ops_user.id,
        tenant_id=DEFAULT_TENANT_ID,
        username=ops_user.username,
        role=ops_user.role,
    )
    agent_headers = {"Authorization": f"Bearer {agent_token}"}
    ops_headers = {"Authorization": f"Bearer {ops_token}"}
    client = TestClient(app)

    req = client.post(
        "/cases/CASE-0001/approvals",
        json={
            "action_type": "ORDER_CANCELLATION",
            "proposed_action": {"order_reference": "88213"},
            "requested_by": "queuemind-agent",
        },
        headers=agent_headers,
    )
    assert req.status_code == 201
    approval_id = req.json()["id"]
    dec = client.post(
        f"/approvals/{approval_id}/decision",
        json={"decision": "APPROVED"},
        headers=ops_headers,
    )
    assert dec.status_code == 200

    with db_session_factory() as s:
        arun_case = s.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
        assert arun_case is not None
        cust = s.get(Customer, arun_case.customer_id)
        assert cust is not None
        res = ingest_complaint_message(
            s,
            tenant_id=DEFAULT_TENANT_ID,
            payload=ComplaintMessageCreate(
                channel=Channel.EMAIL,
                external_message_id="arun-repeat-dup-1",
                customer_id=cust.id,
                sender_name="Arun Mehta",
                sender_identifier=cust.email,
                raw_text="Forget it. Cancel the order and refund me.",
                received_at=datetime.now(UTC) + timedelta(minutes=2),
                metadata={"customer_email": cust.email, "identity_verified": True},
            ),
        )
        assert res.relationship_type == RelationshipType.DUPLICATE

    exec_resp = client.post(
        f"/approvals/{approval_id}/execute",
        json={"timeout_seconds": 2.0},
        headers={**ops_headers, "Idempotency-Key": "exec-dup-ok-001"},
    )
    assert exec_resp.status_code == 200
