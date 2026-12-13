"""Phase 3 tests for message deduplication, identity matching, and case linking."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import (
    Case,
    CaseMessage,
    ComplaintMessage,
    CustomerIdentity,
    Tenant,
)
from queuemind.enums import CaseCategory, CaseStatus, Channel, Priority, RelationshipType
from queuemind.ingestion import MatchConfidence, ingest_complaint_message
from queuemind.schemas.complaint import ComplaintMessageCreate
from scripts.seed import seed_database


def test_exact_duplicate_external_message_id_is_idempotent(db_session: Session) -> None:
    """Replaying the same webhook event ID creates no duplicate message or case link."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)

    payload = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="msg-dup-001",
        sender_name="Meera Nair",
        sender_identifier="meera@example.com",
        raw_text="My mixer stopped working after two weeks. Order #99101.",
        received_at=t0,
        metadata={"customer_email": "meera@example.com", "identity_verified": True},
    )

    first = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=payload)
    second = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=payload)

    assert first.idempotent_replay is False
    assert second.idempotent_replay is True
    assert second.message.id == first.message.id
    assert second.case.id == first.case.id

    msgs = db_session.scalars(
        select(ComplaintMessage).where(ComplaintMessage.external_message_id == "msg-dup-001")
    ).all()
    assert len(msgs) == 1
    links = db_session.scalars(
        select(CaseMessage).where(CaseMessage.case_id == first.case.id)
    ).all()
    assert len(links) == 1


def test_duplicate_text_without_external_id_links_as_duplicate_without_score_inflation(
    db_session: Session,
) -> None:
    """Identical complaint with a new event ID marks RelationshipType.DUPLICATE."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 10, 0, tzinfo=UTC)

    msg1 = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="evt-a",
        sender_name="Rohan Das",
        sender_identifier="rohan@example.com",
        raw_text="My order #77410 has not been delivered yet.",
        received_at=t0,
        metadata={"customer_email": "rohan@example.com", "identity_verified": True},
    )
    msg2 = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="evt-b",
        sender_name="Rohan Das",
        sender_identifier="rohan@example.com",
        raw_text="  my order #77410 has not been delivered yet. ",
        received_at=t0 + timedelta(minutes=10),
        metadata={"customer_email": "rohan@example.com", "identity_verified": True},
    )

    r1 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=msg1)
    r2 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=msg2)

    assert r2.idempotent_replay is False
    assert r2.case.id == r1.case.id
    assert r2.relationship_type == RelationshipType.DUPLICATE
    assert r2.duplicate_of_message_id == r1.message.id
    assert r2.assessment.priority == r1.assessment.priority


def test_same_customer_same_issue_across_channels_links_as_cross_channel(
    db_session: Session,
) -> None:
    """Follow-up from a verified channel on the same issue links as CROSS_CHANNEL."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 11, 0, tzinfo=UTC)

    email_msg = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="email-kiran-1",
        sender_name="Kiran Verma",
        sender_identifier="kiran@example.com",
        raw_text="Water heater is making a sparking sound and smells burnt. Order #55100.",
        received_at=t0,
        metadata={"customer_email": "kiran@example.com", "identity_verified": True},
    )
    chat_follow_up = ComplaintMessageCreate(
        channel=Channel.WEBSITE_CHAT,
        external_message_id="chat-kiran-2",
        sender_name="Kiran Verma",
        sender_identifier="kiran-chat-session-1",
        raw_text="Please check order 55100 urgently, the geyser is still unsafe!",
        received_at=t0 + timedelta(minutes=20),
        metadata={
            "customer_email": "kiran@example.com",
            "order_reference": "55100",
            "identity_verified": True,
        },
    )

    r1 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=email_msg)
    r2 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=chat_follow_up)

    assert r2.case.id == r1.case.id
    assert r2.relationship_type == RelationshipType.CROSS_CHANNEL
    assert r2.match_confidence == MatchConfidence.VERIFIED_CONTACT_MATCH
    assert r2.identity_verified is True
    assert r2.case.priority == Priority.P0_CRITICAL
    assert len(r2.case.case_messages) == 2


def test_same_customer_different_issue_creates_separate_case(db_session: Session) -> None:
    """Same verified customer reporting two distinct orders/issues gets two separate cases."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)

    delivery_msg = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="multi-1",
        sender_name="Ananya Roy",
        sender_identifier="ananya@example.com",
        raw_text="Order #66101 washing machine delivery is delayed by 4 days.",
        received_at=t0,
        metadata={"customer_email": "ananya@example.com", "identity_verified": True},
    )
    defect_msg = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="multi-2",
        sender_name="Ananya Roy",
        sender_identifier="ananya@example.com",
        raw_text="Order #66999 mixer grinder stopped working after 1 week.",
        received_at=t0 + timedelta(hours=1),
        metadata={"customer_email": "ananya@example.com", "identity_verified": True},
    )

    r1 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=delivery_msg)
    r2 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=defect_msg)

    assert r1.case.customer_id == r2.case.customer_id
    assert r2.case.id != r1.case.id
    assert r2.relationship_type == RelationshipType.PRIMARY
    assert r1.case.order_reference == "66101"
    assert r2.case.order_reference == "66999"


def test_different_customers_similar_complaint_never_merged(db_session: Session) -> None:
    """Two customers with identical text and no shared verified identity remain separate cases."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 13, 0, tzinfo=UTC)

    c1_msg = ComplaintMessageCreate(
        channel=Channel.WEBSITE_CHAT,
        external_message_id="sim-1",
        sender_name="Amit Sharma",
        sender_identifier="chat-amit-1",
        raw_text="My mixer stopped working completely after 2 weeks.",
        received_at=t0,
    )
    c2_msg = ComplaintMessageCreate(
        channel=Channel.WEBSITE_CHAT,
        external_message_id="sim-2",
        sender_name="Amit Sharma",  # Same display name, different identifier — must NOT merge!
        sender_identifier="chat-amit-2",
        raw_text="My mixer stopped working completely after 2 weeks.",
        received_at=t0 + timedelta(minutes=5),
    )

    r1 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=c1_msg)
    r2 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=c2_msg)

    assert r2.case.id != r1.case.id
    assert r2.case.customer_id != r1.case.customer_id
    assert r2.relationship_type == RelationshipType.PRIMARY


def test_unverified_social_identity_stays_unverified_and_never_merges_with_verified_customer(
    db_session: Session,
) -> None:
    """An X or Instagram handle stays verified=False even when referencing an order number."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 14, 0, tzinfo=UTC)

    arun_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert arun_case is not None

    # Spoofed/unverified social handle claiming Arun's display name and order #88213
    spoof_social = ComplaintMessageCreate(
        channel=Channel.X,
        external_message_id="x-spoof-88213",
        sender_name="Arun Mehta",
        sender_identifier="@unknown_x_handle",
        raw_text="Where is my order #88213? Send refund right now!",
        received_at=t0,
        metadata={"followers": 50000},
    )
    res = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=spoof_social)

    assert res.identity_verified is False
    assert res.match_confidence == MatchConfidence.UNVERIFIED_HANDLE
    assert res.case.id != arun_case.id
    assert res.case.customer_id != arun_case.customer_id

    ident = db_session.scalar(
        select(CustomerIdentity).where(
            CustomerIdentity.channel == Channel.X,
            CustomerIdentity.external_identifier == "@unknown_x_handle",
        )
    )
    assert ident is not None
    assert ident.verified is False


def test_missing_order_id_matches_compatible_active_issue_for_verified_customer(
    db_session: Session,
) -> None:
    """Verified follow-up without an order ID matches compatible issue, not unrelated case."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 15, 0, tzinfo=UTC)

    mixer_case_msg = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="dev-1",
        sender_name="Sonal Gupta",
        sender_identifier="sonal@example.com",
        raw_text="My mixer stopped working completely after 2 weeks. Order #44210.",
        received_at=t0,
        metadata={"customer_email": "sonal@example.com", "identity_verified": True},
    )
    follow_up_no_order = ComplaintMessageCreate(
        channel=Channel.WEBSITE_CHAT,
        external_message_id="dev-2",
        sender_name="Sonal Gupta",
        sender_identifier="sonal-chat",
        raw_text="Following up about the broken mixer — still dead and vibrating weirdly.",
        received_at=t0 + timedelta(minutes=30),
        metadata={"customer_email": "sonal@example.com", "identity_verified": True},
    )
    unrelated_no_order = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="dev-3",
        sender_name="Sonal Gupta",
        sender_identifier="sonal@example.com",
        raw_text="Also my washing machine delivery has been delayed.",
        received_at=t0 + timedelta(minutes=45),
        metadata={"customer_email": "sonal@example.com", "identity_verified": True},
    )

    r1 = ingest_complaint_message(
        db_session, tenant_id=DEFAULT_TENANT_ID, payload=mixer_case_msg
    )
    r2 = ingest_complaint_message(
        db_session, tenant_id=DEFAULT_TENANT_ID, payload=follow_up_no_order
    )
    r3 = ingest_complaint_message(
        db_session, tenant_id=DEFAULT_TENANT_ID, payload=unrelated_no_order
    )

    assert r2.case.id == r1.case.id
    assert r2.relationship_type == RelationshipType.CROSS_CHANNEL
    assert r3.case.id != r1.case.id
    assert r3.relationship_type == RelationshipType.PRIMARY


def test_repeated_message_after_closed_case_opens_new_linked_follow_up_case(
    db_session: Session,
) -> None:
    """Complaint arriving after case closure creates a fresh case linking the closed one."""
    seed_database(db_session)
    t0 = datetime(2026, 4, 10, 16, 0, tzinfo=UTC)

    initial = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="cls-1",
        sender_name="Deepak Joshi",
        sender_identifier="deepak@example.com",
        raw_text="My mixer stopped working. Order #33102.",
        received_at=t0,
        metadata={"customer_email": "deepak@example.com", "identity_verified": True},
    )
    r1 = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=initial)
    closed_ref = r1.case.case_reference

    stored_case = db_session.get(Case, r1.case.id)
    assert stored_case is not None
    stored_case.status = CaseStatus.CLOSED
    stored_case.resolved_at = t0 + timedelta(hours=2)
    db_session.commit()

    follow_up_after_close = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="cls-2",
        sender_name="Deepak Joshi",
        sender_identifier="deepak@example.com",
        raw_text="The same mixer under order #33102 stopped working again!",
        received_at=t0 + timedelta(days=2),
        metadata={"customer_email": "deepak@example.com", "identity_verified": True},
    )
    r2 = ingest_complaint_message(
        db_session, tenant_id=DEFAULT_TENANT_ID, payload=follow_up_after_close
    )

    assert r2.case.id != r1.case.id
    assert r2.case.status == CaseStatus.NEW
    assert r2.prior_closed_case_reference == closed_ref
    assert closed_ref in r2.case.description
    assert r2.message.metadata_.get("prior_closed_case_reference") == closed_ref
    assert r2.case.category == CaseCategory.PRODUCT_DEFECT


def test_unverified_chat_and_public_contact_claims_never_hijack_verified_customer(
    db_session: Session,
) -> None:
    """Unauthenticated chat or social claims of an existing email/phone must stay isolated."""
    seed_database(db_session)
    arun_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert arun_case is not None
    t0 = datetime(2026, 4, 12, 9, 0, tzinfo=UTC)

    # First, unverified web chat claims a fresh customer's email before verified user exists
    impostor_first = ingest_complaint_message(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        payload=ComplaintMessageCreate(
            channel=Channel.WEBSITE_CHAT,
            external_message_id="chat-impostor-new",
            sender_name="Fake Priya",
            sender_identifier="chat-anon-99",
            raw_text="Send refund to my account for order #99555!",
            received_at=t0,
            metadata={"customer_email": "priya.real@example.com"},
        ),
    )
    assert impostor_first.identity_verified is False
    assert impostor_first.case.customer is not None
    assert impostor_first.case.customer.email is None

    # Real verified user registers later -> must NOT inherit impostor's case
    real_priya = ingest_complaint_message(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        payload=ComplaintMessageCreate(
            channel=Channel.EMAIL,
            external_message_id="email-real-priya",
            sender_name="Priya Real",
            sender_identifier="priya.real@example.com",
            raw_text="My mixer stopped working after 2 weeks.",
            received_at=t0 + timedelta(minutes=5),
            metadata={"customer_email": "priya.real@example.com", "identity_verified": True},
        ),
    )
    assert real_priya.identity_verified is True
    assert real_priya.case.id != impostor_first.case.id
    assert real_priya.case.customer_id != impostor_first.case.customer_id

    # Unverified web chat claiming Arun's order & email must NOT merge into CASE-0001
    assert arun_case.customer is not None
    unauth_chat = ingest_complaint_message(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        payload=ComplaintMessageCreate(
            channel=Channel.WEBSITE_CHAT,
            external_message_id="chat-unauth-priya",
            sender_name="Household Member",
            sender_identifier="chat-sess-hh1",
            raw_text="Please deliver order #88213 to office instead.",
            received_at=t0 + timedelta(minutes=10),
            metadata={"customer_email": "priya.real@example.com"},
        ),
    )
    assert unauth_chat.identity_verified is False
    assert unauth_chat.case.id != real_priya.case.id
    assert unauth_chat.case.id != arun_case.id
    assert unauth_chat.case.customer_id != real_priya.case.customer_id
    assert "unverified_contact_claim" in unauth_chat.warnings
    assert "unverified_order_reference_collision:CASE-0001" in unauth_chat.warnings

    # Public X handle claiming verified Priya's email must NOT attach handle to Priya's profile
    public_claim = ingest_complaint_message(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        payload=ComplaintMessageCreate(
            channel=Channel.X,
            external_message_id="x-claim-priya",
            sender_name="Public Claim",
            sender_identifier="@random_x_claim",
            raw_text="Refund me now!",
            received_at=t0 + timedelta(minutes=15),
            metadata={"customer_email": "priya.real@example.com"},
        ),
    )
    assert public_claim.identity_verified is False
    assert public_claim.case.customer_id != real_priya.case.customer_id


def test_tenant_isolation_and_mixed_naive_aware_timestamps(db_session: Session) -> None:
    """Identical external IDs and emails in two tenants remain strictly isolated."""
    seed_database(db_session)
    tenant_b = Tenant(id=uuid4(), slug="tenant-b", name="Tenant B")
    db_session.add(tenant_b)
    db_session.commit()

    payload_a = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="shared-webhook-1",
        sender_name="Shared Name",
        sender_identifier="shared@example.com",
        raw_text="My mixer stopped working completely.",
        received_at=datetime(2026, 4, 12, 10, 0),  # Naive timestamp
        metadata={"customer_email": "shared@example.com", "identity_verified": True},
    )
    payload_b = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        external_message_id="shared-webhook-1",
        sender_name="Shared Name",
        sender_identifier="shared@example.com",
        raw_text="My mixer stopped working completely.",
        received_at=datetime(2026, 4, 12, 10, 5, tzinfo=UTC),  # UTC-aware timestamp
        metadata={"customer_email": "shared@example.com", "identity_verified": True},
    )

    res_a = ingest_complaint_message(db_session, tenant_id=DEFAULT_TENANT_ID, payload=payload_a)
    res_b = ingest_complaint_message(db_session, tenant_id=tenant_b.id, payload=payload_b)

    assert res_b.idempotent_replay is False
    assert res_b.case.id != res_a.case.id
    assert res_b.case.customer_id != res_a.case.customer_id

    # Follow-up in Tenant A with mixed tz-aware timestamp links cleanly without TypeError
    follow_a = ingest_complaint_message(
        db_session,
        tenant_id=DEFAULT_TENANT_ID,
        payload=ComplaintMessageCreate(
            channel=Channel.EMAIL,
            external_message_id="shared-webhook-a2",
            sender_name="Shared Name",
            sender_identifier="shared@example.com",
            raw_text="Still waiting on mixer repair!",
            received_at=datetime(2026, 4, 12, 11, 0, tzinfo=UTC),
            metadata={"customer_email": "shared@example.com", "identity_verified": True},
        ),
    )
    assert follow_a.case.id == res_a.case.id
