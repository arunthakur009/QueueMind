"""Tests for ORM relationships and foreign-key integrity."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from queuemind.db.models import (
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
    CustomerIdentity,
    RiskAssessment,
)
from queuemind.enums import CaseCategory, CaseStatus, Channel, Priority, RelationshipType
from scripts.seed import seed_database


def test_one_customer_can_have_multiple_messages(db_session: Session) -> None:
    now = datetime.now(UTC)
    customer = Customer(display_name="Test Customer")
    db_session.add(customer)
    db_session.flush()

    m1 = ComplaintMessage(
        channel=Channel.EMAIL,
        customer_id=customer.id,
        sender_name="Test Customer",
        raw_text="First complaint",
        received_at=now,
    )
    m2 = ComplaintMessage(
        channel=Channel.EMAIL,
        customer_id=customer.id,
        sender_name="Test Customer",
        raw_text="Second complaint",
        received_at=now + timedelta(minutes=5),
    )
    db_session.add_all([m1, m2])
    db_session.commit()

    db_session.refresh(customer)
    assert len(customer.messages) == 2


def test_one_case_can_contain_multiple_messages(db_session: Session) -> None:
    now = datetime.now(UTC)
    m1 = ComplaintMessage(
        channel=Channel.EMAIL,
        sender_name="Customer A",
        raw_text="Initial issue",
        received_at=now,
    )
    m2 = ComplaintMessage(
        channel=Channel.WEBSITE_CHAT,
        sender_name="Customer A",
        raw_text="Cross-channel follow-up",
        received_at=now + timedelta(minutes=15),
    )
    case = Case(
        case_reference="CASE-MULTI-1",
        title="Multi-message case",
        description="Consolidated issue",
        category=CaseCategory.DELIVERY,
        status=CaseStatus.NEW,
        priority=Priority.P3_NORMAL,
        first_received_at=now,
        last_received_at=now + timedelta(minutes=15),
    )
    db_session.add_all([m1, m2, case])
    db_session.flush()

    db_session.add_all(
        [
            CaseMessage(
                case_id=case.id,
                message_id=m1.id,
                linked_at=now,
                relationship_type=RelationshipType.PRIMARY,
            ),
            CaseMessage(
                case_id=case.id,
                message_id=m2.id,
                linked_at=now + timedelta(minutes=15),
                relationship_type=RelationshipType.CROSS_CHANNEL,
            ),
        ]
    )
    db_session.commit()

    db_session.refresh(case)
    assert len(case.case_messages) == 2


def test_seed_arun_two_messages_linked_and_others_separate(db_session: Session) -> None:
    seed_database(db_session)

    cases = db_session.query(Case).order_by(Case.case_reference).all()
    assert len(cases) == 7

    arun_case = next(c for c in cases if c.case_reference == "CASE-0001")
    assert len(arun_case.case_messages) == 2

    other_cases = [c for c in cases if c.case_reference != "CASE-0001"]
    assert all(len(c.case_messages) == 1 for c in other_cases)


def test_foreign_key_integrity_enforced(db_session: Session) -> None:
    missing_id = uuid4()

    with pytest.raises(IntegrityError):
        db_session.add(
            CustomerIdentity(
                customer_id=missing_id,
                channel=Channel.X,
                external_identifier="@ghost",
                verified=False,
            )
        )
        db_session.commit()
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.add(
            RiskAssessment(
                case_id=missing_id,
                priority=Priority.P3_NORMAL,
                explanation="Invalid FK test",
                assessed_at=datetime.now(UTC),
            )
        )
        db_session.commit()
    db_session.rollback()
