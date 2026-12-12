"""Unit tests for the independent risk detector."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from queuemind.enums import Channel, EvidenceSource, RiskType
from queuemind.intelligence.risk_detector import detect_risks


@dataclass
class FakeMessage:
    raw_text: str
    channel: Channel | str = Channel.WEBSITE_CHAT
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata_: dict[str, Any] = field(default_factory=dict)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    id: UUID | None = field(default_factory=uuid4)
    customer_id: UUID | None = None


def test_detects_electrical_and_fire_hazards_without_anger() -> None:
    msg = FakeMessage(
        raw_text=(
            "geyser making sparking sound and burning smell, "
            "is it safe to use?? have small kids"
        )
    )
    res = detect_risks([msg])
    assert RiskType.ELECTRICAL_HAZARD in res.risk_types
    assert RiskType.FIRE_HAZARD in res.risk_types
    assert RiskType.PRODUCT_SAFETY in res.risk_types
    assert res.requires_human_review is True
    assert "order_reference" in res.missing_information
    assert "product_model" in res.missing_information
    assert all(
        ev["source"] == EvidenceSource.CUSTOMER_MESSAGE.value
        for ev in res.evidence
        if ev.get("risk_type") in {"ELECTRICAL_HAZARD", "FIRE_HAZARD"}
    )


def test_detects_legal_attachment_metadata() -> None:
    msg = FakeMessage(
        channel=Channel.EMAIL,
        raw_text="On behalf of our client, regarding the defective washing machine…",
        attachments=[
            {
                "type": "legal_notice",
                "filename": "notice.pdf",
                "content_supplied": False,
            }
        ],
    )
    res = detect_risks([msg])
    assert RiskType.LEGAL_EXPOSURE in res.risk_types
    assert res.formal_legal_exposure is True
    assert res.requires_human_review is True
    assert "attachment_text" in res.missing_information
    assert any(
        ev["source"] == EvidenceSource.ATTACHMENT_METADATA.value for ev in res.evidence
    )


def test_detects_repeated_unresolved_complaint_and_company_record() -> None:
    t0 = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)
    m1 = FakeMessage(
        channel=Channel.EMAIL,
        raw_text="Kindly refund ₹2,499 for the order cancelled on 3rd.",
        received_at=t0,
        metadata_={
            "claimed_refund_amount": 2499,
            "mock_company_record": {"refund_status": "processed_on_5th"},
        },
    )
    m2 = FakeMessage(
        channel=Channel.EMAIL,
        raw_text="Still waiting for my refund.",
        received_at=t0 + timedelta(days=1),
    )
    res = detect_risks([m1, m2])
    assert RiskType.REPEATED_UNRESOLVED_COMPLAINT in res.risk_types
    assert RiskType.FINANCIAL_DISPUTE in res.risk_types
    assert any(ev["source"] == EvidenceSource.COMPANY_RECORD.value for ev in res.evidence)
