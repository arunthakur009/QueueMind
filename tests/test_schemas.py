"""Tests for Pydantic v2 domain schemas and enum validation."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from queuemind.db.models import ComplaintMessage
from queuemind.enums import CaseCategory, CaseStatus, Channel, Priority
from queuemind.schemas import CaseCreate, ComplaintMessageCreate, ComplaintMessageRead


def test_valid_complaint_message_creation() -> None:
    now = datetime.now(UTC)
    msg = ComplaintMessageCreate(
        channel=Channel.EMAIL,
        sender_name="Arun Prakash",
        raw_text="Order #88213 still not delivered.",
        received_at=now,
        metadata={"order_reference": "88213", "tone": "polite"},
    )
    assert msg.channel == Channel.EMAIL
    assert msg.metadata["order_reference"] == "88213"


def test_missing_optional_order_reference_and_customer_identity() -> None:
    now = datetime.now(UTC)
    msg = ComplaintMessageCreate(
        channel=Channel.WEBSITE_CHAT,
        sender_name="Lakshmi R.",
        customer_id=None,
        sender_identifier=None,
        raw_text="geyser making sparking sound and burning smell",
        received_at=now,
    )
    assert msg.customer_id is None
    assert msg.sender_identifier is None

    case = CaseCreate(
        case_reference="CASE-9999",
        customer_id=None,
        title="Unidentified customer safety report",
        description="Geyser sparking reported without order reference.",
        category=CaseCategory.PRODUCT_SAFETY,
        status=CaseStatus.NEW,
        priority=Priority.P0_CRITICAL,
        order_reference=None,
        first_received_at=now,
        last_received_at=now,
    )
    assert case.order_reference is None
    assert case.customer_id is None


def test_valid_enum_values() -> None:
    now = datetime.now(UTC)
    for prio in Priority:
        case = CaseCreate(
            case_reference=f"CASE-{prio.value}",
            title="Test",
            description="Test",
            category=CaseCategory.GENERAL,
            status=CaseStatus.NEW,
            priority=prio,
            first_received_at=now,
            last_received_at=now,
        )
        assert case.priority == prio


def test_invalid_priority_rejected() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        CaseCreate(
            case_reference="CASE-BAD",
            title="Invalid priority",
            description="Should fail validation",
            category=CaseCategory.GENERAL,
            status=CaseStatus.NEW,
            priority="P99_INVALID",  # type: ignore[arg-type]
            first_received_at=now,
            last_received_at=now,
        )


def test_json_metadata_serialization_from_orm() -> None:
    now = datetime.now(UTC)
    orm_msg = ComplaintMessage(
        id=uuid4(),
        channel=Channel.INSTAGRAM,
        external_message_id="ig-123",
        customer_id=None,
        sender_name="Divya",
        sender_identifier="@divya.cooks",
        raw_text="mixer stopped in 2 weeks",
        language="en",
        received_at=now,
        metadata_={"follower_count": 12000, "nested": {"verified": False}},
        attachments=[{"type": "image", "url": "https://example.com/a.jpg"}],
        created_at=now,
    )
    read_schema = ComplaintMessageRead.model_validate(orm_msg)
    dumped = read_schema.model_dump()
    assert dumped["metadata"]["follower_count"] == 12000
    assert dumped["metadata"]["nested"]["verified"] is False
    assert dumped["attachments"][0]["type"] == "image"
