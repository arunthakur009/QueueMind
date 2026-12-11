"""Tests for the Problem 22 eight-message, seven-case seed dataset."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from queuemind.db.models import Case, ComplaintMessage, Customer, CustomerIdentity, RiskAssessment
from queuemind.enums import CaseCategory, Channel, Priority
from scripts.seed import seed_database


def test_seed_counts_and_arun_grouping(db_session: Session) -> None:
    summary = seed_database(db_session)
    assert summary.customers_inserted == 7
    assert summary.messages_inserted == 8
    assert summary.cases_inserted == 7
    assert summary.links_inserted == 8
    assert summary.assessments_inserted == 7

    assert db_session.scalar(select(func.count(ComplaintMessage.id))) == 8
    assert db_session.scalar(select(func.count(Case.id))) == 7
    assert db_session.scalar(select(func.count(Customer.id))) == 7

    arun_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert arun_case is not None
    assert arun_case.order_reference == "88213"
    assert arun_case.latest_customer_request == "Cancellation and refund"
    assert len(arun_case.case_messages) == 2

    linked_msgs = sorted(
        (link.message for link in arun_case.case_messages),
        key=lambda m: m.received_at,
    )
    assert linked_msgs[0].raw_text == (
        "Order #88213 still not delivered. Very disappointed. Please update."
    )
    assert linked_msgs[1].raw_text == "Forget it. Cancel the order and refund me."
    assert linked_msgs[1].received_at - linked_msgs[0].received_at == timedelta(minutes=10)


def test_seed_preserves_all_original_texts_and_constraints(db_session: Session) -> None:
    seed_database(db_session)

    messages = db_session.scalars(select(ComplaintMessage)).all()
    texts = {m.raw_text for m in messages}

    expected_texts = {
        "Order #88213 still not delivered. Very disappointed. Please update.",
        "WORST BRAND EVER!!! mixer stopped in 2 weeks, never buying again 😡",
        (
            "geyser making sparking sound and burning smell, "
            "is it safe to use?? have small kids at home"
        ),
        "Kindly refund ₹2,499 for the order cancelled on 3rd. It's been 10 days.",
        (
            "@brand your installation guy asked me for ₹500 extra cash 'for fitting'. "
            "Is this official??"
        ),
        "bhaiya AC ka remote kaam nahi kar raha, battery daali phir bhi",
        "On behalf of our client, regarding the defective washing machine…",
        "Forget it. Cancel the order and refund me.",
    }
    assert texts == expected_texts

    # Social handles remain unverified
    identities = db_session.scalars(select(CustomerIdentity)).all()
    assert len(identities) == 2
    assert all(ident.verified is False for ident in identities)

    # Legal notice represented via metadata without fabricated content
    law_msg = db_session.scalar(
        select(ComplaintMessage).where(ComplaintMessage.sender_name == "A law firm")
    )
    assert law_msg is not None
    assert law_msg.attachments[0]["type"] == "legal_notice"
    assert law_msg.attachments[0]["content_supplied"] is False

    # Initial fixture classifications
    lakshmi_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0003"))
    assert lakshmi_case is not None
    assert lakshmi_case.category == CaseCategory.PRODUCT_SAFETY
    assert lakshmi_case.priority == Priority.P0_CRITICAL

    # Every seeded case has an explanation noting initial fixture classification
    assessments = db_session.scalars(select(RiskAssessment)).all()
    assert len(assessments) == 7
    assert all("fixture" in a.explanation.lower() for a in assessments)


def test_seed_is_idempotent(db_session: Session) -> None:
    first = seed_database(db_session)
    assert first.messages_inserted == 8
    assert first.cases_inserted == 7

    # Add a custom user message to verify seed does not delete existing user data
    custom_msg = ComplaintMessage(
        channel=Channel.EMAIL,
        sender_name="Existing User",
        raw_text="Do not delete me",
        received_at=first and db_session.scalars(select(ComplaintMessage)).first().received_at,
    )
    db_session.add(custom_msg)
    db_session.commit()

    second = seed_database(db_session)
    assert second.customers_inserted == 0
    assert second.customers_existing == 7
    assert second.messages_inserted == 0
    assert second.messages_existing == 8
    assert second.cases_inserted == 0
    assert second.cases_existing == 7

    assert db_session.scalar(select(func.count(ComplaintMessage.id))) == 9
    assert db_session.scalar(select(func.count(Case.id))) == 7
