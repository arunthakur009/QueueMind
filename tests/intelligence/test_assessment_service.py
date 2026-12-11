"""Integration tests for AssessmentService and database persistence."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from queuemind.db.models import AuditLog, Case, ComplaintMessage, RiskAssessment
from queuemind.enums import CaseCategory, Priority
from queuemind.intelligence.assessment_service import (
    CaseNotFoundError,
    assess_all_cases,
    assess_case,
)
from scripts.seed import seed_database


def test_assess_case_persists_and_is_idempotent_when_unchanged(db_session: Session) -> None:
    seed_database(db_session)
    lakshmi_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0003"))
    assert lakshmi_case is not None

    initial_count = db_session.scalar(
        select(func.count(RiskAssessment.id)).where(RiskAssessment.case_id == lakshmi_case.id)
    )
    assert initial_count == 1  # seed fixture assessment

    first = assess_case(db_session, lakshmi_case.id)
    assert first.priority == Priority.P0_CRITICAL
    assert first.requires_human_review is True
    assert "P0_SAFETY_OVERRIDE" in first.explanation

    after_first = db_session.scalar(
        select(func.count(RiskAssessment.id)).where(RiskAssessment.case_id == lakshmi_case.id)
    )
    assert after_first == 2

    # Running assess_case again without changes should not create a duplicate row
    second = assess_case(db_session, lakshmi_case.id)
    assert second.id == first.id
    after_second = db_session.scalar(
        select(func.count(RiskAssessment.id)).where(RiskAssessment.case_id == lakshmi_case.id)
    )
    assert after_second == 2

    # Audit log recorded
    audit_count = db_session.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.case_id == lakshmi_case.id, AuditLog.action == "CASE_ASSESSED"
        )
    )
    assert audit_count == 1


def test_assess_case_preserves_original_messages_and_handles_missing_case(
    db_session: Session,
) -> None:
    seed_database(db_session)
    assessments = assess_all_cases(db_session)
    assert len(assessments) == 7

    # All 8 original complaint messages remain untouched
    assert db_session.scalar(select(func.count(ComplaintMessage.id))) == 8

    arun_case = db_session.scalar(select(Case).where(Case.case_reference == "CASE-0001"))
    assert arun_case is not None
    assert arun_case.category == CaseCategory.CANCELLATION
    assert arun_case.latest_customer_request == "Forget it. Cancel the order and refund me."

    from uuid import uuid4

    with pytest.raises(CaseNotFoundError):
        assess_case(db_session, uuid4())
