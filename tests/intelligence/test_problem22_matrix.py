"""Structured regression matrix for all seven original Problem 22 scenarios."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.enums import CaseCategory, Channel, Priority, RiskType
from queuemind.intelligence.assessment_service import assess_all_cases
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.decision_explainer import build_explanation
from queuemind.intelligence.priority_engine import calculate_priority
from queuemind.intelligence.risk_detector import detect_risks
from queuemind.verification.service import verify_refund_status
from scripts.seed import seed_database


@dataclass
class MatrixMessage:
    raw_text: str
    channel: Channel = Channel.EMAIL
    received_at: datetime = field(default_factory=lambda: datetime(2026, 2, 1, 10, 0, tzinfo=UTC))
    metadata_: dict[str, Any] = field(default_factory=dict)
    attachments: list[dict[str, Any]] = field(default_factory=list)
    id: UUID | None = field(default_factory=uuid4)
    customer_id: UUID | None = None


def _assess_in_memory(
    messages: list[MatrixMessage],
    *,
    order_reference: str | None = None,
    customer_id: UUID | None = None,
):
    classification = classify_complaint(messages)
    risks = detect_risks(
        messages,
        case_order_reference=order_reference,
        case_customer_id=customer_id,
    )
    decision = calculate_priority(
        risks, classification.category, message_count=max(1, len(messages))
    )
    return build_explanation(classification, risks, decision), classification, risks


def test_matrix_lakshmi_product_safety() -> None:
    res, _, _ = _assess_in_memory(
        [
            MatrixMessage(
                channel=Channel.WEBSITE_CHAT,
                raw_text="Geyser making sparking sounds and burning smell; children at home.",
            )
        ]
    )
    assert res.category == CaseCategory.PRODUCT_SAFETY
    assert res.priority == Priority.P0_CRITICAL
    assert RiskType.ELECTRICAL_HAZARD in res.risk_types
    assert RiskType.FIRE_HAZARD in res.risk_types
    assert res.requires_human_review is True
    assert "immediate safety escalation" in res.explanation.lower()
    assert "do not advise continued use" in res.explanation.lower()


def test_matrix_divya_angry_instagram_complaint() -> None:
    res, _, risks = _assess_in_memory(
        [
            MatrixMessage(
                channel=Channel.INSTAGRAM,
                raw_text=(
                    "WORST BRAND EVER!!! Mixer stopped working after two weeks, "
                    "never buying again 😡"
                ),
                metadata_={"follower_count": 12000, "identity_verified": False},
            )
        ]
    )
    assert res.category == CaseCategory.PRODUCT_DEFECT
    assert res.priority == Priority.P2_ELEVATED
    assert RiskType.PUBLIC_REPUTATION in res.risk_types
    assert risks.follower_count == 12000
    assert "order_reference" in res.missing_information
    assert res.priority != Priority.P0_CRITICAL
    assert RiskType.PRODUCT_SAFETY not in res.risk_types


def test_matrix_mohit_refund_discrepancy(db_session: Session) -> None:
    res, _, risks = _assess_in_memory(
        [
            MatrixMessage(
                channel=Channel.EMAIL,
                raw_text="Kindly refund ₹2,499 for the order cancelled on 3rd. It's been 10 days.",
                metadata_={
                    "claimed_refund_amount": 2499,
                    "mock_company_record": {
                        "refund_status": "processed_on_5th",
                        "independently_verified": False,
                    },
                },
                customer_id=uuid4(),
            )
        ]
    )
    assert res.category == CaseCategory.REFUND
    assert RiskType.FINANCIAL_DISPUTE in res.risk_types
    assert res.priority == Priority.P3_NORMAL
    assert risks.verification_required is True
    assert "bank_settlement_verification" in res.missing_information
    assert "verification required" in res.explanation.lower()
    assert "not independently verified" in res.explanation.lower()

    # Also verify backend read-only verification boundary on seeded CASE-0004
    seed_database(db_session)
    assess_all_cases(db_session)
    from queuemind.db.models import Case

    mohit_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0004"))
    assert mohit_case is not None
    finding = verify_refund_status(db_session, mohit_case)
    assert finding.is_mock_source is True
    assert "bank" in " ".join(finding.limitations).lower()


def test_matrix_sam_suspected_installation_fraud() -> None:
    res, _, _ = _assess_in_memory(
        [
            MatrixMessage(
                channel=Channel.X,
                raw_text=(
                    "@brand your installation technician requested ₹500 additional cash "
                    "'for fitting'. Is this official??"
                ),
                metadata_={"identity_verified": False},
            )
        ]
    )
    assert res.category == CaseCategory.FRAUD
    assert res.priority == Priority.P1_HIGH
    assert RiskType.SUSPECTED_FRAUD in res.risk_types
    assert res.requires_human_review is True
    assert "unverified customer allegations" in res.explanation.lower()
    assert "without public accusation" in res.explanation.lower()


def test_matrix_sunita_ordinary_troubleshooting() -> None:
    # Both English (plural "batteries") and Hinglish must route cleanly to GENERAL / P4_LOW
    for text in (
        "AC remote not working after replacing batteries",
        "bhaiya AC ka remote kaam nahi kar raha, battery daali phir bhi",
    ):
        res, _, risks = _assess_in_memory(
            [MatrixMessage(channel=Channel.WEBSITE_CHAT, raw_text=text, customer_id=uuid4())]
        )
        assert res.category == CaseCategory.GENERAL
        assert res.priority == Priority.P4_LOW
        assert risks.is_troubleshooting is True
        assert res.requires_human_review is False
        assert "safe troubleshooting guidance" in res.explanation.lower()


def test_matrix_law_firm_legal_notice() -> None:
    res, _, _ = _assess_in_memory(
        [
            MatrixMessage(
                channel=Channel.EMAIL,
                raw_text=(
                    "On behalf of our client, formal legal notice concerning "
                    "defective washing machine."
                ),
                attachments=[
                    {
                        "type": "legal_notice",
                        "filename": "legal_notice.pdf",
                        "content_supplied": False,
                    }
                ],
                customer_id=uuid4(),
            )
        ]
    )
    assert res.category == CaseCategory.LEGAL
    assert res.priority == Priority.P1_HIGH
    assert RiskType.LEGAL_EXPOSURE in res.risk_types
    assert res.requires_human_review is True
    assert "legal escalation required" in res.explanation.lower()
    assert "do not issue an unauthorised admission" in res.explanation.lower()


def test_matrix_arun_changing_customer_intent(db_session: Session) -> None:
    t0 = datetime(2026, 2, 1, 10, 0, tzinfo=UTC)
    cust_id = uuid4()
    msgs = [
        MatrixMessage(
            channel=Channel.EMAIL,
            raw_text="Order #88213 still not delivered. Very disappointed. Please update.",
            received_at=t0,
            metadata_={"order_reference": "88213"},
            customer_id=cust_id,
        ),
        MatrixMessage(
            channel=Channel.EMAIL,
            raw_text="Forget it. Cancel the order and refund me.",
            received_at=t0 + timedelta(minutes=10),
            metadata_={"order_reference": "88213"},
            customer_id=cust_id,
        ),
    ]
    res, classification, _ = _assess_in_memory(msgs, order_reference="88213", customer_id=cust_id)
    assert res.category == CaseCategory.CANCELLATION
    assert classification.latest_customer_request == "Forget it. Cancel the order and refund me."
    assert len(classification.previous_requests) == 1
    assert "not delivered" in classification.previous_requests[0]
    assert RiskType.DELIVERY_DELAY in res.risk_types
    assert RiskType.FINANCIAL_DISPUTE in res.risk_types
    assert RiskType.REPEATED_UNRESOLVED_COMPLAINT in res.risk_types

    # DB verification: Arun's seeded case has 2 messages preserved and 0 auto-executions
    seed_database(db_session)
    assess_all_cases(db_session)
    from queuemind.db.models import Case, ExternalActionExecution

    arun = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert arun is not None
    assert arun.category == CaseCategory.CANCELLATION
    assert len(arun.case_messages) == 2
    assert db_session.scalars(select(ExternalActionExecution)).all() == []
