"""Adversarial and edge-case tests for the Complaint Intelligence Engine."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from queuemind.enums import CaseCategory, Channel, Priority, RiskType
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.decision_explainer import build_explanation
from queuemind.intelligence.priority_engine import calculate_priority
from queuemind.intelligence.risk_detector import detect_risks


@dataclass
class FakeMessage:
    raw_text: str
    channel: Channel | str = Channel.EMAIL
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    metadata_: dict[str, Any] = field(default_factory=dict)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    id: UUID | None = field(default_factory=uuid4)
    customer_id: UUID | None = None


def _run_pipeline(
    messages: list[FakeMessage],
    *,
    order_ref: str | None = None,
    customer_id: UUID | None = None,
):
    classification = classify_complaint(messages)
    risk_result = detect_risks(
        messages,
        case_order_reference=order_ref,
        case_customer_id=customer_id,
    )
    decision = calculate_priority(
        risk_result, classification.category, message_count=max(1, len(messages))
    )
    return build_explanation(classification, risk_result, decision)


# ---------------------------------------------------------------------------
# Safety tests
# ---------------------------------------------------------------------------
def test_safety_variants_always_trigger_p0() -> None:
    safety_texts = [
        "Polite request: my appliance has electrical sparking.",
        "There is a burning smell from the unit when turned on.",
        "Thick smoke coming out of the toaster.",
        "I got an electric shock touching the kettle body.",
        "The blender blade broke and caused a physical injury to my finger.",
    ]
    for text in safety_texts:
        res = _run_pipeline([FakeMessage(raw_text=text)], order_ref=None, customer_id=None)
        assert res.priority == Priority.P0_CRITICAL, f"Expected P0 for: {text}"
        assert res.requires_human_review is True


# ---------------------------------------------------------------------------
# Sentiment separation tests
# ---------------------------------------------------------------------------
def test_angry_delivery_complaint_does_not_beat_polite_safety() -> None:
    angry_delivery = _run_pipeline(
        [
            FakeMessage(
                raw_text="WORST BRAND EVER!!! Order #99111 not delivered!!! NEVER BUYING AGAIN 😡😡"
            )
        ]
    )
    polite_safety = _run_pipeline(
        [FakeMessage(raw_text="Good morning, sorry to trouble you, the geyser is sparking.")]
    )
    assert angry_delivery.priority == Priority.P3_NORMAL
    assert polite_safety.priority == Priority.P0_CRITICAL


# ---------------------------------------------------------------------------
# Fraud vs ambiguous payment complaint
# ---------------------------------------------------------------------------
def test_ambiguous_payment_complaint_not_flagged_as_fraud() -> None:
    res = _run_pipeline(
        [FakeMessage(raw_text="I paid ₹500 online and my refund is still pending.")]
    )
    assert RiskType.SUSPECTED_FRAUD not in res.risk_types
    assert res.category == CaseCategory.REFUND
    assert res.priority == Priority.P3_NORMAL


# ---------------------------------------------------------------------------
# Legal: formal notice vs casual mention of lawyer
# ---------------------------------------------------------------------------
def test_casual_lawyer_mention_flagged_for_review_without_p1_legal_override() -> None:
    res = _run_pipeline(
        [
            FakeMessage(
                raw_text="Order #12345 still not delivered, even my lawyer friend was surprised."
            )
        ]
    )
    assert RiskType.LEGAL_EXPOSURE in res.risk_types
    assert res.requires_human_review is True
    assert res.applied_override is None
    assert res.category == CaseCategory.DELIVERY


def test_attached_legal_document_unknown_content_triggers_p1() -> None:
    res = _run_pipeline(
        [
            FakeMessage(
                raw_text="Please see attached.",
                attachments=[{"type": "legal_notice", "content_supplied": False}],
            )
        ]
    )
    assert res.category == CaseCategory.LEGAL
    assert res.priority == Priority.P1_HIGH
    assert "attachment_text" in res.missing_information


# ---------------------------------------------------------------------------
# Identity & cross-channel history
# ---------------------------------------------------------------------------
def test_cross_channel_follow_up_increases_unresolved_history() -> None:
    t0 = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)
    res = _run_pipeline(
        [
            FakeMessage(
                channel=Channel.EMAIL,
                raw_text="Order #55512 not delivered.",
                received_at=t0,
            ),
            FakeMessage(
                channel=Channel.WEBSITE_CHAT,
                raw_text="Still not delivered, please cancel my order.",
                received_at=t0 + timedelta(hours=2),
            ),
        ]
    )
    assert RiskType.REPEATED_UNRESOLVED_COMPLAINT in res.risk_types
    assert res.category == CaseCategory.CANCELLATION


# ---------------------------------------------------------------------------
# Robustness: empty, whitespace, long, unicode, unknown channel, malformed meta
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw_text,channel,meta",
    [
        ("", Channel.EMAIL, {}),
        ("   \n\t  ", Channel.WEBSITE_CHAT, {}),
        ("not delivered " * 500, Channel.EMAIL, {}),
        ("🔥 जलने की बदबू आ रही है 😅", "unknown_channel", "malformed_metadata"),
    ],
)
def test_robustness_edge_inputs(raw_text: str, channel: Any, meta: Any) -> None:
    msg = FakeMessage(raw_text=raw_text, channel=channel, metadata_=meta)
    res = _run_pipeline([msg])
    assert res.priority in set(Priority)
    assert res.explanation
