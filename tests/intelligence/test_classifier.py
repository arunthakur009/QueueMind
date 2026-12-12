"""Unit tests for the deterministic complaint classifier."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from queuemind.enums import CaseCategory, Channel
from queuemind.intelligence.classifier import classify_complaint


@dataclass
class FakeMessage:
    raw_text: str
    channel: Channel | str = Channel.EMAIL
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata_: dict[str, Any] = field(default_factory=dict)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    id: UUID | None = field(default_factory=uuid4)
    customer_id: UUID | None = None


def test_classifier_primary_categories() -> None:
    cases = [
        ("Geyser making sparking sound", CaseCategory.PRODUCT_SAFETY),
        ("Mixer stopped working in 2 weeks", CaseCategory.PRODUCT_DEFECT),
        ("Order #88213 still not delivered", CaseCategory.DELIVERY),
        ("Refund of ₹2,499 not received yet", CaseCategory.REFUND),
        ("Please cancel my order immediately", CaseCategory.CANCELLATION),
        ("Installation guy asked for ₹500 extra cash for fitting", CaseCategory.FRAUD),
        ("On behalf of our client, legal notice attached", CaseCategory.LEGAL),
        ("bhaiya AC ka remote kaam nahi kar raha, battery daali phir bhi", CaseCategory.GENERAL),
    ]
    for text, expected in cases:
        result = classify_complaint([FakeMessage(raw_text=text)])
        assert result.category == expected, f"Failed for: {text}"
        assert 0.0 < result.confidence <= 1.0


def test_polite_safety_complaint_still_classified_as_safety() -> None:
    msg = FakeMessage(
        raw_text="Hello team, kindly assist when free. My geyser has a sparking sound."
    )
    result = classify_complaint([msg])
    assert result.category == CaseCategory.PRODUCT_SAFETY
    assert len(result.evidence) >= 1


def test_arun_latest_request_determines_category_while_keeping_history() -> None:
    t0 = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)
    m1 = FakeMessage(
        raw_text="Order #88213 still not delivered. Very disappointed. Please update.",
        received_at=t0,
    )
    m2 = FakeMessage(
        raw_text="Forget it. Cancel the order and refund me.",
        received_at=t0 + timedelta(minutes=10),
    )
    result = classify_complaint([m1, m2])
    assert result.category == CaseCategory.CANCELLATION
    assert result.latest_customer_request == "Forget it. Cancel the order and refund me."
    # Evidence from both messages is preserved
    assert len(result.evidence) >= 2
