"""Phase 5 parameterized tests for cross-channel consistency."""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from queuemind.db.base import DEFAULT_TENANT_ID
from queuemind.db.models import Case, CaseMessage, ComplaintMessage
from queuemind.enums import CaseCategory, Channel, Priority, RelationshipType, RiskType
from queuemind.intelligence.assessment_service import evaluate_case_messages

ALL_CHANNELS = [Channel.EMAIL, Channel.WEBSITE_CHAT, Channel.INSTAGRAM, Channel.X]


def _make_single_message_case(
    *,
    channel: Channel,
    text: str,
    followers: int = 120,
    attachments: list[dict[str, str]] | None = None,
) -> Case:
    cust_id = UUID("00000000-0000-0000-0000-000000000888")
    now = datetime(2026, 4, 12, 10, 0, tzinfo=UTC)
    case = Case(
        tenant_id=DEFAULT_TENANT_ID,
        case_reference="CASE-9950",
        customer_id=cust_id,
        title="Cross channel consistency test",
        description="Cross channel consistency test",
        category=CaseCategory.GENERAL,
        priority=Priority.UNCLASSIFIED,
        first_received_at=now,
        last_received_at=now,
    )
    meta: dict[str, object] = {"follower_count": followers}
    sender_ident = (
        "@cross_user" if channel in {Channel.X, Channel.INSTAGRAM} else "c@example.com"
    )
    msg = ComplaintMessage(
        tenant_id=DEFAULT_TENANT_ID,
        channel=channel,
        customer_id=cust_id,
        sender_name="Cross Channel Customer",
        sender_identifier=sender_ident,
        raw_text=text,
        received_at=now,
        metadata_=meta,
        attachments=attachments or [],
    )
    case.case_messages = [
        CaseMessage(
            case_id=case.id,
            message_id=msg.id,
            linked_at=now,
            relationship_type=RelationshipType.PRIMARY,
            message=msg,
        )
    ]
    return case


@pytest.mark.parametrize("channel", ALL_CHANNELS)
@pytest.mark.parametrize(
    ("text", "attachments", "expected_cat", "expected_prio", "expected_review"),
    [
        (
            "Geyser is making sparking sound and smells like burning wires!",
            [],
            CaseCategory.PRODUCT_SAFETY,
            Priority.P0_CRITICAL,
            True,
        ),
        (
            "Formal legal notice attached from our advocate regarding defective unit.",
            [{"type": "legal_notice", "filename": "notice.pdf"}],
            CaseCategory.LEGAL,
            Priority.P1_HIGH,
            True,
        ),
        (
            "Technician demanded 600 INR cash bribe for free installation.",
            [],
            CaseCategory.FRAUD,
            Priority.P1_HIGH,
            True,
        ),
        (
            "Mixer stopped working after 2 weeks.",
            [],
            CaseCategory.PRODUCT_DEFECT,
            Priority.P3_NORMAL,
            False,
        ),
        (
            "Order #88213 not delivered yet. Cancel my order and refund my money.",
            [],
            CaseCategory.CANCELLATION,
            Priority.P3_NORMAL,
            False,
        ),
        (
            "AC remote not working even after replacing batteries; children cannot operate it.",
            [],
            CaseCategory.GENERAL,
            Priority.P4_LOW,
            False,
        ),
    ],
)
def test_category_and_priority_are_consistent_across_all_channels(
    channel: Channel,
    text: str,
    attachments: list[dict[str, str]],
    expected_cat: CaseCategory,
    expected_prio: Priority,
    expected_review: bool,
) -> None:
    """Equivalent complaints get identical category, priority, and review flag across channels."""
    case = _make_single_message_case(channel=channel, text=text, attachments=attachments)
    res = evaluate_case_messages(case)
    assert res.category == expected_cat
    assert res.priority == expected_prio
    assert res.requires_human_review is expected_review


@pytest.mark.parametrize("channel", [Channel.INSTAGRAM, Channel.X])
def test_public_channel_high_reach_never_manufactures_safety_p0_or_elevates_sarcasm(
    channel: Channel,
) -> None:
    """High follower count adds public reputation awareness only, never P0 safety or anger."""
    low_reach = _make_single_message_case(
        channel=channel,
        text="Worst brand ever!! Totally pathetic service on delayed delivery!",
        followers=45,
    )
    high_reach = _make_single_message_case(
        channel=channel,
        text="Worst brand ever!! Totally pathetic service on delayed delivery!",
        followers=250_000,
    )
    r_low = evaluate_case_messages(low_reach)
    r_high = evaluate_case_messages(high_reach)

    assert r_high.priority != Priority.P0_CRITICAL
    assert RiskType.PRODUCT_SAFETY not in r_high.risk_types
    assert RiskType.PUBLIC_REPUTATION in r_high.risk_types
    assert RiskType.PUBLIC_REPUTATION in r_low.risk_types
    assert r_high.risk_score > r_low.risk_score
