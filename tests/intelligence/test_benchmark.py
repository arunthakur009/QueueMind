"""Benchmark evaluation for all 7 consolidated cases from Problem 22."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from queuemind.db.models import Case, ComplaintMessage
from queuemind.enums import CaseCategory, Priority
from queuemind.intelligence.assessment_service import assess_all_cases
from scripts.seed import seed_database

EXPECTED_BENCHMARK = {
    "CASE-0003": (CaseCategory.PRODUCT_SAFETY, Priority.P0_CRITICAL),  # Lakshmi R.
    "CASE-0007": (CaseCategory.LEGAL, Priority.P1_HIGH),  # Law firm
    "CASE-0005": (CaseCategory.FRAUD, Priority.P1_HIGH),  # @techwithsam
    "CASE-0002": (CaseCategory.PRODUCT_DEFECT, Priority.P2_ELEVATED),  # @divya.cooks
    "CASE-0001": (CaseCategory.CANCELLATION, Priority.P3_NORMAL),  # Arun Prakash
    "CASE-0004": (CaseCategory.REFUND, Priority.P3_NORMAL),  # Mohit Jain
    "CASE-0006": (CaseCategory.GENERAL, Priority.P4_LOW),  # Sunita
}


def test_seven_consolidated_cases_benchmark(db_session: Session) -> None:
    seed_database(db_session)
    assessments = assess_all_cases(db_session)
    assert len(assessments) == 7

    cases = db_session.scalars(select(Case)).all()
    assert len(cases) == 7

    for case in cases:
        expected_cat, expected_prio = EXPECTED_BENCHMARK[case.case_reference]
        assert case.category == expected_cat, (
            f"{case.case_reference}: expected {expected_cat}, got {case.category}"
        )
        assert case.priority == expected_prio, (
            f"{case.case_reference}: expected {expected_prio}, got {case.priority}"
        )

    # Arun's 2 messages evaluated as one evolving case
    arun_case = next(c for c in cases if c.case_reference == "CASE-0001")
    assert len(arun_case.case_messages) == 2
    assert arun_case.latest_customer_request == "Forget it. Cancel the order and refund me."

    # All 8 source messages preserved verbatim
    assert len(db_session.scalars(select(ComplaintMessage)).all()) == 8
