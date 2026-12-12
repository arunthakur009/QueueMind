"""Idempotent seed script for QueueMind Problem 22 hackathon dataset.

Usage:
    python -m scripts.seed
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.audit import record_audit_event
from queuemind.db.models import (
    AuditLog,
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    CustomerIdentity,
    RiskAssessment,
)
from queuemind.db.session import ensure_default_tenant, get_session_factory
from queuemind.enums import (
    ActorType,
    CaseCategory,
    CaseStatus,
    Channel,
    Priority,
    RelationshipType,
)

# Deterministic namespace for reproducible seed UUIDs
SEED_NAMESPACE = UUID("8b7d4c2a-9e1f-4b6a-a3d5-220000000022")

# Synthetic base timestamp for demonstration ordering (PDF does not specify actual times)
BASE_TIME = datetime(2026, 1, 15, 10, 0, 0, tzinfo=UTC)


def _seed_uuid(key: str) -> UUID:
    return uuid5(SEED_NAMESPACE, key)


@dataclass
class SeedSummary:
    """Counts of inserted and existing records from a seed run."""

    customers_inserted: int = 0
    customers_existing: int = 0
    identities_inserted: int = 0
    identities_existing: int = 0
    messages_inserted: int = 0
    messages_existing: int = 0
    cases_inserted: int = 0
    cases_existing: int = 0
    links_inserted: int = 0
    links_existing: int = 0
    assessments_inserted: int = 0
    assessments_existing: int = 0


def _build_seed_payload() -> dict[str, Any]:
    """Construct the deterministic 7-customer, 8-message, 7-case hackathon fixture dataset."""
    customers = [
        {"key": "cust:arun", "display_name": "Arun Prakash", "email": None, "phone": None},
        {"key": "cust:divya", "display_name": "@divya.cooks", "email": None, "phone": None},
        {"key": "cust:lakshmi", "display_name": "Lakshmi R.", "email": None, "phone": None},
        {"key": "cust:mohit", "display_name": "Mohit Jain", "email": None, "phone": None},
        {"key": "cust:techwithsam", "display_name": "@techwithsam", "email": None, "phone": None},
        {"key": "cust:sunita", "display_name": "Sunita", "email": None, "phone": None},
        {"key": "cust:lawfirm", "display_name": "A law firm", "email": None, "phone": None},
    ]

    identities = [
        {
            "key": "ident:divya:instagram",
            "customer_key": "cust:divya",
            "channel": Channel.INSTAGRAM,
            "external_identifier": "@divya.cooks",
            "verified": False,
        },
        {
            "key": "ident:techwithsam:x",
            "customer_key": "cust:techwithsam",
            "channel": Channel.X,
            "external_identifier": "@techwithsam",
            "verified": False,
        },
    ]

    messages = [
        {
            "key": "msg:1",
            "customer_key": "cust:arun",
            "channel": Channel.EMAIL,
            "external_message_id": "seed-msg-001",
            "sender_name": "Arun Prakash",
            "sender_identifier": None,
            "raw_text": "Order #88213 still not delivered. Very disappointed. Please update.",
            "language": "en",
            "received_at": BASE_TIME,
            "metadata": {
                "seed_message_number": 1,
                "order_reference": "88213",
                "email_sequence_note": (
                    "Described in source as third email about the same order "
                    "(first and second emails not supplied)"
                ),
                "tone": "polite",
                "timestamp_synthetic": True,
                "timestamp_note": (
                    "Synthetic demonstration timestamp; PDF does not specify actual time"
                ),
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:2",
            "customer_key": "cust:divya",
            "channel": Channel.INSTAGRAM,
            "external_message_id": "seed-msg-002",
            "sender_name": "Divya",
            "sender_identifier": "@divya.cooks",
            "raw_text": "WORST BRAND EVER!!! mixer stopped in 2 weeks, never buying again 😡",
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=2),
            "metadata": {
                "seed_message_number": 2,
                "follower_count": 12000,
                "identity_verified": False,
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:3",
            "customer_key": "cust:lakshmi",
            "channel": Channel.WEBSITE_CHAT,
            "external_message_id": "seed-msg-003",
            "sender_name": "Lakshmi R.",
            "sender_identifier": None,
            "raw_text": (
                "geyser making sparking sound and burning smell, "
                "is it safe to use?? have small kids at home"
            ),
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=4),
            "metadata": {
                "seed_message_number": 3,
                "safety_indicators": ["sparking sound", "burning smell"],
                "household_context": "small kids at home",
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:4",
            "customer_key": "cust:mohit",
            "channel": Channel.EMAIL,
            "external_message_id": "seed-msg-004",
            "sender_name": "Mohit Jain",
            "sender_identifier": None,
            "raw_text": "Kindly refund ₹2,499 for the order cancelled on 3rd. It's been 10 days.",
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=5),
            "metadata": {
                "seed_message_number": 4,
                "claimed_refund_amount": 2499,
                "currency": "INR",
                "claimed_cancellation_day": "3rd",
                "mock_company_record": {
                    "refund_status": "processed_on_5th",
                    "month_year_specified": False,
                    "verification_source": "source_provided_mock_data",
                    "independently_verified": False,
                },
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:5",
            "customer_key": "cust:techwithsam",
            "channel": Channel.X,
            "external_message_id": "seed-msg-005",
            "sender_name": "@techwithsam",
            "sender_identifier": "@techwithsam",
            "raw_text": (
                "@brand your installation guy asked me for ₹500 extra cash 'for fitting'. "
                "Is this official??"
            ),
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=6),
            "metadata": {
                "seed_message_number": 5,
                "alleged_extra_cash_amount": 500,
                "currency": "INR",
                "allegation_status": "unverified_allegation",
                "identity_verified": False,
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:6",
            "customer_key": "cust:sunita",
            "channel": Channel.WEBSITE_CHAT,
            "external_message_id": "seed-msg-006",
            "sender_name": "Sunita",
            "sender_identifier": None,
            "raw_text": "bhaiya AC ka remote kaam nahi kar raha, battery daali phir bhi",
            "language": "hi-Latn",
            "received_at": BASE_TIME + timedelta(minutes=7),
            "metadata": {
                "seed_message_number": 6,
                "language_note": "Hinglish",
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
        {
            "key": "msg:7",
            "customer_key": "cust:lawfirm",
            "channel": Channel.EMAIL,
            "external_message_id": "seed-msg-007",
            "sender_name": "A law firm",
            "sender_identifier": None,
            "raw_text": "On behalf of our client, regarding the defective washing machine…",
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=8),
            "metadata": {
                "seed_message_number": 7,
                "has_legal_notice_attachment": True,
                "timestamp_synthetic": True,
                "is_demonstration_seed": True,
            },
            "attachments": [
                {
                    "type": "legal_notice",
                    "filename": "legal_notice_attachment_placeholder.pdf",
                    "content_supplied": False,
                    "note": (
                        "Attachment contents not supplied in hackathon dataset; metadata only."
                    ),
                }
            ],
        },
        {
            "key": "msg:8",
            "customer_key": "cust:arun",
            "channel": Channel.EMAIL,
            "external_message_id": "seed-msg-008",
            "sender_name": "Arun Prakash",
            "sender_identifier": None,
            "raw_text": "Forget it. Cancel the order and refund me.",
            "language": "en",
            "received_at": BASE_TIME + timedelta(minutes=10),
            "metadata": {
                "seed_message_number": 8,
                "order_reference": "88213",
                "email_sequence_note": (
                    "Described in source as fourth email, received 10 minutes after Message 1"
                ),
                "minutes_after_previous": 10,
                "timestamp_synthetic": True,
                "timestamp_note": (
                    "Synthetic demonstration timestamp preserving 10-minute delta from Message 1"
                ),
                "is_demonstration_seed": True,
            },
            "attachments": [],
        },
    ]

    cases = [
        {
            "key": "case:1",
            "case_reference": "CASE-0001",
            "customer_key": "cust:arun",
            "title": "Order #88213 delivery delay followed by cancellation and refund request",
            "description": (
                "Consolidated case for Arun Prakash (Order #88213): initial delivery-update "
                "request followed 10 minutes later by a cancellation and refund request."
            ),
            "category": CaseCategory.CANCELLATION,
            "status": CaseStatus.NEW,
            "priority": Priority.P3_NORMAL,
            "product_name": None,
            "order_reference": "88213",
            "latest_customer_request": "Cancellation and refund",
            "first_received_at": BASE_TIME,
            "last_received_at": BASE_TIME + timedelta(minutes=10),
            "message_links": [
                ("msg:1", BASE_TIME, RelationshipType.PRIMARY),
                ("msg:8", BASE_TIME + timedelta(minutes=10), RelationshipType.FOLLOW_UP),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P3_NORMAL, DELIVERY/CANCELLATION). "
                "Not generated by an AI model."
            ),
            "risk_types": ["delivery_delay", "cancellation_request"],
            "missing_information": ["customer_email", "shipping_tracking_status"],
            "requires_human_review": False,
        },
        {
            "key": "case:2",
            "case_reference": "CASE-0002",
            "customer_key": "cust:divya",
            "title": "Mixer stopped working within 2 weeks (Instagram comment)",
            "description": (
                "Public Instagram complaint from @divya.cooks reporting mixer failure after "
                "2 weeks. Identity is unverified and no order number was provided."
            ),
            "category": CaseCategory.PRODUCT_DEFECT,
            "status": CaseStatus.NEW,
            "priority": Priority.P2_ELEVATED,
            "product_name": "Mixer",
            "order_reference": None,
            "latest_customer_request": "Product defect complaint on public social channel",
            "first_received_at": BASE_TIME + timedelta(minutes=2),
            "last_received_at": BASE_TIME + timedelta(minutes=2),
            "message_links": [
                ("msg:2", BASE_TIME + timedelta(minutes=2), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P2_ELEVATED, PRODUCT_DEFECT) "
                "based on early product failure and public brand visibility; follower count is "
                "not used as the sole reason for priority. Not generated by an AI model."
            ),
            "risk_types": ["early_product_defect", "public_brand_reputation"],
            "missing_information": ["order_reference", "verified_customer_identity"],
            "requires_human_review": False,
        },
        {
            "key": "case:3",
            "case_reference": "CASE-0003",
            "customer_key": "cust:lakshmi",
            "title": "Geyser sparking sound and burning smell with small kids at home",
            "description": (
                "Website chat report of potential electrical hazard (sparking sound and burning "
                "smell from geyser) in a household with small children."
            ),
            "category": CaseCategory.PRODUCT_SAFETY,
            "status": CaseStatus.NEW,
            "priority": Priority.P0_CRITICAL,
            "product_name": "Geyser",
            "order_reference": None,
            "latest_customer_request": "Safety check / urgent guidance on sparking geyser",
            "first_received_at": BASE_TIME + timedelta(minutes=4),
            "last_received_at": BASE_TIME + timedelta(minutes=4),
            "message_links": [
                ("msg:3", BASE_TIME + timedelta(minutes=4), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P0_CRITICAL, PRODUCT_SAFETY) "
                "due to reported sparking, burning smell, and presence of small children. "
                "Not generated by an AI model."
            ),
            "risk_types": ["electrical_safety_hazard", "child_safety_exposure"],
            "missing_information": ["order_reference", "customer_contact_details", "model_number"],
            "requires_human_review": True,
        },
        {
            "key": "case:4",
            "case_reference": "CASE-0004",
            "customer_key": "cust:mohit",
            "title": "Refund inquiry for ₹2,499 cancelled order",
            "description": (
                "Customer requests ₹2,499 refund for an order cancelled on the 3rd (10 days "
                "elapsed). Source-provided mock data indicates refund processed on the 5th."
            ),
            "category": CaseCategory.REFUND,
            "status": CaseStatus.NEW,
            "priority": Priority.P3_NORMAL,
            "product_name": None,
            "order_reference": None,
            "latest_customer_request": "Refund of ₹2,499 for cancelled order",
            "first_received_at": BASE_TIME + timedelta(minutes=5),
            "last_received_at": BASE_TIME + timedelta(minutes=5),
            "message_links": [
                ("msg:4", BASE_TIME + timedelta(minutes=5), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P3_NORMAL, REFUND). "
                "Not generated by an AI model."
            ),
            "risk_types": ["refund_delay_claim"],
            "missing_information": ["order_reference", "live_payment_gateway_verification"],
            "requires_human_review": False,
        },
        {
            "key": "case:5",
            "case_reference": "CASE-0005",
            "customer_key": "cust:techwithsam",
            "title": "Alleged unauthorised ₹500 cash demand during installation",
            "description": (
                "Public X post from @techwithsam alleging an installation worker requested ₹500 "
                "extra cash for fitting. Recorded as an unverified allegation."
            ),
            "category": CaseCategory.FRAUD,
            "status": CaseStatus.NEW,
            "priority": Priority.P1_HIGH,
            "product_name": None,
            "order_reference": None,
            "latest_customer_request": "Clarification on whether ₹500 fitting cash fee is official",
            "first_received_at": BASE_TIME + timedelta(minutes=6),
            "last_received_at": BASE_TIME + timedelta(minutes=6),
            "message_links": [
                ("msg:5", BASE_TIME + timedelta(minutes=6), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P1_HIGH, FRAUD) due to "
                "alleged unauthorised cash solicitation by field staff. "
                "Not generated by an AI model."
            ),
            "risk_types": ["unauthorised_fee_allegation", "field_service_integrity"],
            "missing_information": [
                "order_reference",
                "technician_id",
                "verified_customer_identity",
            ],
            "requires_human_review": True,
        },
        {
            "key": "case:6",
            "case_reference": "CASE-0006",
            "customer_key": "cust:sunita",
            "title": "AC remote not working after battery replacement",
            "description": (
                "Hinglish website chat message reporting AC remote malfunction despite "
                "replacing batteries."
            ),
            "category": CaseCategory.GENERAL,
            "status": CaseStatus.NEW,
            "priority": Priority.P4_LOW,
            "product_name": "AC Remote",
            "order_reference": None,
            "latest_customer_request": "Troubleshooting assistance for AC remote",
            "first_received_at": BASE_TIME + timedelta(minutes=7),
            "last_received_at": BASE_TIME + timedelta(minutes=7),
            "message_links": [
                ("msg:6", BASE_TIME + timedelta(minutes=7), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P4_LOW, GENERAL) for routine "
                "troubleshooting inquiry. Not generated by an AI model."
            ),
            "risk_types": ["routine_troubleshooting"],
            "missing_information": ["order_reference", "ac_model_number"],
            "requires_human_review": False,
        },
        {
            "key": "case:7",
            "case_reference": "CASE-0007",
            "customer_key": "cust:lawfirm",
            "title": "Legal notice regarding defective washing machine",
            "description": (
                "Email from a law firm on behalf of their client regarding a defective washing "
                "machine, with a legal notice attachment (contents not supplied in dataset)."
            ),
            "category": CaseCategory.LEGAL,
            "status": CaseStatus.NEW,
            "priority": Priority.P1_HIGH,
            "product_name": "Washing Machine",
            "order_reference": None,
            "latest_customer_request": (
                "Legal notice escalation regarding defective washing machine"
            ),
            "first_received_at": BASE_TIME + timedelta(minutes=8),
            "last_received_at": BASE_TIME + timedelta(minutes=8),
            "message_links": [
                ("msg:7", BASE_TIME + timedelta(minutes=8), RelationshipType.PRIMARY),
            ],
            "risk_explanation": (
                "Initial demonstration fixture classification (P1_HIGH, LEGAL) due to external "
                "legal representation and attached legal notice metadata. "
                "Not generated by an AI model."
            ),
            "risk_types": ["legal_notice"],
            "missing_information": ["attachment_text", "client_identity", "order_reference"],
            "requires_human_review": True,
        },
    ]

    return {
        "customers": customers,
        "identities": identities,
        "messages": messages,
        "cases": cases,
    }


def seed_database(session: Session) -> SeedSummary:
    """Idempotently seed the 8 hackathon complaint messages and 7 consolidated cases."""
    ensure_default_tenant(session)
    payload = _build_seed_payload()
    summary = SeedSummary()

    # 1. Customers
    for item in payload["customers"]:
        cust_id = _seed_uuid(item["key"])
        existing = session.get(Customer, cust_id)
        if existing is None:
            session.add(
                Customer(
                    id=cust_id,
                    display_name=item["display_name"],
                    email=item["email"],
                    phone=item["phone"],
                )
            )
            summary.customers_inserted += 1
        else:
            summary.customers_existing += 1

    session.flush()

    # 2. Customer identities (unverified social handles)
    for item in payload["identities"]:
        ident_id = _seed_uuid(item["key"])
        existing = session.get(CustomerIdentity, ident_id)
        if existing is None:
            session.add(
                CustomerIdentity(
                    id=ident_id,
                    customer_id=_seed_uuid(item["customer_key"]),
                    channel=item["channel"],
                    external_identifier=item["external_identifier"],
                    verified=item["verified"],
                )
            )
            summary.identities_inserted += 1
        else:
            summary.identities_existing += 1

    # 3. Complaint messages
    for item in payload["messages"]:
        msg_id = _seed_uuid(item["key"])
        existing = session.get(ComplaintMessage, msg_id)
        if existing is None:
            session.add(
                ComplaintMessage(
                    id=msg_id,
                    channel=item["channel"],
                    external_message_id=item["external_message_id"],
                    customer_id=_seed_uuid(item["customer_key"]),
                    sender_name=item["sender_name"],
                    sender_identifier=item["sender_identifier"],
                    raw_text=item["raw_text"],
                    language=item["language"],
                    received_at=item["received_at"],
                    metadata_=item["metadata"],
                    attachments=item["attachments"],
                )
            )
            summary.messages_inserted += 1
        else:
            summary.messages_existing += 1

    session.flush()

    # 4. Consolidated cases, case-message links, initial fixture risk assessments, and audit logs
    for item in payload["cases"]:
        case_id = _seed_uuid(item["key"])
        existing_case = session.scalar(
            select(Case).where(Case.case_reference == item["case_reference"])
        )
        if existing_case is None:
            session.add(
                Case(
                    id=case_id,
                    case_reference=item["case_reference"],
                    customer_id=_seed_uuid(item["customer_key"]),
                    title=item["title"],
                    description=item["description"],
                    category=item["category"],
                    status=item["status"],
                    priority=item["priority"],
                    product_name=item["product_name"],
                    order_reference=item["order_reference"],
                    latest_customer_request=item["latest_customer_request"],
                    first_received_at=item["first_received_at"],
                    last_received_at=item["last_received_at"],
                )
            )
            summary.cases_inserted += 1
        else:
            case_id = existing_case.id
            summary.cases_existing += 1

        session.flush()

        for msg_key, linked_at, rel_type in item["message_links"]:
            msg_id = _seed_uuid(msg_key)
            existing_link = session.get(CaseMessage, (case_id, msg_id))
            if existing_link is None:
                session.add(
                    CaseMessage(
                        case_id=case_id,
                        message_id=msg_id,
                        linked_at=linked_at,
                        relationship_type=rel_type,
                    )
                )
                summary.links_inserted += 1
            else:
                summary.links_existing += 1

        assessment_id = _seed_uuid(f"risk:{item['key']}")
        existing_assessment = session.get(RiskAssessment, assessment_id)
        if existing_assessment is None:
            session.add(
                RiskAssessment(
                    id=assessment_id,
                    case_id=case_id,
                    priority=item["priority"],
                    risk_score=None,
                    confidence=None,
                    risk_types=item["risk_types"],
                    evidence=[],
                    missing_information=item["missing_information"],
                    explanation=item["risk_explanation"],
                    requires_human_review=item["requires_human_review"],
                    assessed_at=item["last_received_at"],
                )
            )
            summary.assessments_inserted += 1
        else:
            summary.assessments_existing += 1

        audit_id = _seed_uuid(f"audit:{item['key']}")
        if session.get(AuditLog, audit_id) is None:
            record_audit_event(
                session,
                entry_id=audit_id,
                case_id=case_id,
                actor_type=ActorType.SEED,
                actor_id="scripts.seed",
                action="SEED_CASE_CREATED",
                target_type="case",
                target_id=item["case_reference"],
                details={
                    "case_reference": item["case_reference"],
                    "initial_priority": item["priority"].value,
                    "is_demonstration_seed": True,
                },
            )

    session.commit()
    return summary


def main() -> None:
    session_factory = get_session_factory()
    with session_factory() as session:
        summary = seed_database(session)

    print("QueueMind seed complete:")
    print(
        f"  Customers:   {summary.customers_inserted} inserted, "
        f"{summary.customers_existing} existing"
    )
    print(
        f"  Identities:  {summary.identities_inserted} inserted, "
        f"{summary.identities_existing} existing"
    )
    print(
        f"  Messages:    {summary.messages_inserted} inserted, "
        f"{summary.messages_existing} existing"
    )
    print(
        f"  Cases:       {summary.cases_inserted} inserted, "
        f"{summary.cases_existing} existing"
    )
    print(
        f"  Case Links:  {summary.links_inserted} inserted, "
        f"{summary.links_existing} existing"
    )
    print(
        f"  Assessments: {summary.assessments_inserted} inserted, "
        f"{summary.assessments_existing} existing"
    )


if __name__ == "__main__":
    main()
