"""FastAPI backend exposing QueueMind complaint data and deterministic intelligence."""

from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, joinedload

from queuemind.db.base import utc_now
from queuemind.db.models import (
    Approval,
    AuditLog,
    Case,
    CaseMessage,
    ComplaintMessage,
    Customer,
)
from queuemind.db.session import get_db
from queuemind.enums import ActorType, ApprovalStatus, CaseCategory, CaseStatus, Priority
from queuemind.intelligence.assessment_service import (
    CaseNotFoundError,
    assess_case,
    evaluate_case_messages,
)
from queuemind.schemas.api import (
    ApprovalDecisionRequest,
    ApprovalRequestCreate,
    AssessCaseResponse,
    CaseDetailResponse,
    CaseMessageDetail,
    HealthResponse,
    QueueItemResponse,
    QueueSummaryResponse,
)
from queuemind.schemas.case import CaseRead
from queuemind.schemas.complaint import ComplaintMessageRead
from queuemind.schemas.customer import CustomerRead
from queuemind.schemas.governance import ApprovalRead
from queuemind.schemas.risk import RiskAssessmentRead

PRIORITY_ORDER: dict[Priority, int] = {
    Priority.P0_CRITICAL: 0,
    Priority.P1_HIGH: 1,
    Priority.P2_ELEVATED: 2,
    Priority.P3_NORMAL: 3,
    Priority.P4_LOW: 4,
    Priority.UNCLASSIFIED: 5,
}


DbSession = Annotated[Session, Depends(get_db)]


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    yield


def create_app() -> FastAPI:
    """Create and configure the QueueMind FastAPI application."""
    application = FastAPI(
        title="QueueMind AI Backend",
        description=(
            "Deterministic complaint intelligence, case management, and human-in-the-loop "
            "approval persistence API for Problem 22: The Angry Customer Queue."
        ),
        version="0.2.0",
        lifespan=_lifespan,
    )

    def _resolve_case(session: Session, case_id_or_ref: str) -> Case:
        query = (
            select(Case)
            .options(
                joinedload(Case.customer).joinedload(Customer.identities),
                joinedload(Case.case_messages).joinedload(CaseMessage.message),
                joinedload(Case.risk_assessments),
                joinedload(Case.approvals),
            )
        )
        parsed_uuid: UUID | None = None
        try:
            parsed_uuid = UUID(case_id_or_ref)
        except ValueError:
            parsed_uuid = None

        if parsed_uuid is not None:
            case = session.scalar(query.where(Case.id == parsed_uuid))
        else:
            case = session.scalar(query.where(Case.case_reference == case_id_or_ref))

        if case is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Case '{case_id_or_ref}' not found.",
            )
        return case

    def _ordered_case_messages(case: Case) -> list[CaseMessageDetail]:
        links = sorted(
            case.case_messages,
            key=lambda link: (link.message.received_at, link.linked_at),
        )
        return [
            CaseMessageDetail(
                relationship_type=link.relationship_type,
                linked_at=link.linked_at,
                message=ComplaintMessageRead.model_validate(link.message),
            )
            for link in links
        ]

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(session: DbSession) -> HealthResponse:
        session.execute(text("SELECT 1"))
        return HealthResponse(status="ok", service="queuemind-api", database_connected=True)

    @application.get("/cases", response_model=list[CaseRead], tags=["cases"])
    def list_cases(
        session: DbSession,
        priority: Annotated[Priority | None, Query()] = None,
        case_status: Annotated[CaseStatus | None, Query(alias="status")] = None,
        category: Annotated[CaseCategory | None, Query()] = None,
        assigned_team: Annotated[str | None, Query()] = None,
    ) -> list[CaseRead]:
        stmt = (
            select(Case)
            .options(joinedload(Case.case_messages))
            .order_by(Case.first_received_at.asc(), Case.case_reference.asc())
        )
        if priority is not None:
            stmt = stmt.where(Case.priority == priority)
        if case_status is not None:
            stmt = stmt.where(Case.status == case_status)
        if category is not None:
            stmt = stmt.where(Case.category == category)
        if assigned_team is not None:
            stmt = stmt.where(Case.assigned_team == assigned_team)

        cases = session.scalars(stmt).unique().all()
        return [CaseRead.model_validate(c) for c in cases]

    @application.get("/cases/{case_id}", response_model=CaseDetailResponse, tags=["cases"])
    def get_case_details(
        case_id: str,
        session: DbSession,
    ) -> CaseDetailResponse:
        case = _resolve_case(session, case_id)
        assessments = sorted(case.risk_assessments, key=lambda a: a.assessed_at, reverse=True)
        approvals = sorted(case.approvals, key=lambda a: a.created_at, reverse=True)
        return CaseDetailResponse(
            case=CaseRead.model_validate(case),
            customer=CustomerRead.model_validate(case.customer) if case.customer else None,
            messages=_ordered_case_messages(case),
            assessments=[RiskAssessmentRead.model_validate(a) for a in assessments],
            approvals=[ApprovalRead.model_validate(a) for a in approvals],
        )

    @application.get(
        "/cases/{case_id}/messages",
        response_model=list[CaseMessageDetail],
        tags=["cases"],
    )
    def get_case_messages(
        case_id: str,
        session: DbSession,
    ) -> list[CaseMessageDetail]:
        case = _resolve_case(session, case_id)
        return _ordered_case_messages(case)

    @application.post(
        "/cases/{case_id}/assess",
        response_model=AssessCaseResponse,
        tags=["intelligence"],
    )
    def assess_case_endpoint(
        case_id: str,
        session: DbSession,
    ) -> AssessCaseResponse:
        case = _resolve_case(session, case_id)
        try:
            assessment = assess_case(session, case.id)
        except CaseNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

        refreshed = _resolve_case(session, str(case.id))
        computed = evaluate_case_messages(refreshed)
        return AssessCaseResponse(
            case=CaseRead.model_validate(refreshed),
            assessment=RiskAssessmentRead.model_validate(assessment),
            category=computed.category,
            applied_override=computed.applied_override,
            score_breakdown=computed.score_breakdown,
        )

    @application.get(
        "/cases/{case_id}/assessments",
        response_model=list[RiskAssessmentRead],
        tags=["intelligence"],
    )
    def get_case_assessments(
        case_id: str,
        session: DbSession,
    ) -> list[RiskAssessmentRead]:
        case = _resolve_case(session, case_id)
        assessments = sorted(case.risk_assessments, key=lambda a: a.assessed_at, reverse=True)
        return [RiskAssessmentRead.model_validate(a) for a in assessments]

    @application.get("/queue", response_model=list[QueueItemResponse], tags=["queue"])
    def get_priority_queue(
        session: DbSession,
    ) -> list[QueueItemResponse]:
        cases = (
            session.scalars(
                select(Case).options(
                    joinedload(Case.customer),
                    joinedload(Case.case_messages),
                    joinedload(Case.risk_assessments),
                )
            )
            .unique()
            .all()
        )
        sorted_cases = sorted(
            cases,
            key=lambda c: (
                PRIORITY_ORDER.get(c.priority, 99),
                c.first_received_at,
                c.case_reference,
            ),
        )
        items: list[QueueItemResponse] = []
        for c in sorted_cases:
            latest = (
                max(c.risk_assessments, key=lambda a: a.assessed_at)
                if c.risk_assessments
                else None
            )
            items.append(
                QueueItemResponse(
                    case=CaseRead.model_validate(c),
                    customer_name=c.customer.display_name if c.customer else None,
                    message_count=len(c.case_messages),
                    latest_assessment=(
                        RiskAssessmentRead.model_validate(latest) if latest else None
                    ),
                )
            )
        return items

    @application.get(
        "/analytics/summary",
        response_model=QueueSummaryResponse,
        tags=["analytics"],
    )
    def get_queue_summary(session: DbSession) -> QueueSummaryResponse:
        cases = (
            session.scalars(select(Case).options(joinedload(Case.risk_assessments)))
            .unique()
            .all()
        )
        total_messages = session.scalar(select(func.count(ComplaintMessage.id))) or 0
        pending_approvals = (
            session.scalar(
                select(func.count(Approval.id)).where(Approval.status == ApprovalStatus.PENDING)
            )
            or 0
        )

        by_priority = Counter(c.priority.value for c in cases)
        by_category = Counter(c.category.value for c in cases)
        by_status = Counter(c.status.value for c in cases)

        human_review_count = 0
        for c in cases:
            if c.risk_assessments:
                latest = max(c.risk_assessments, key=lambda a: a.assessed_at)
                if latest.requires_human_review:
                    human_review_count += 1

        return QueueSummaryResponse(
            total_cases=len(cases),
            total_messages=total_messages,
            by_priority=dict(sorted(by_priority.items())),
            by_category=dict(sorted(by_category.items())),
            by_status=dict(sorted(by_status.items())),
            requires_human_review_count=human_review_count,
            pending_approvals_count=pending_approvals,
        )

    @application.post(
        "/cases/{case_id}/approvals",
        response_model=ApprovalRead,
        status_code=status.HTTP_201_CREATED,
        tags=["approvals"],
    )
    def create_approval_request(
        case_id: str,
        payload: ApprovalRequestCreate,
        session: DbSession,
    ) -> ApprovalRead:
        case = _resolve_case(session, case_id)
        proposed_action = dict(payload.proposed_action)
        if payload.expires_at is not None:
            exp_utc = (
                payload.expires_at.replace(tzinfo=UTC)
                if payload.expires_at.tzinfo is None
                else payload.expires_at.astimezone(UTC)
            )
            proposed_action["expires_at"] = exp_utc.isoformat()

        approval = Approval(
            case_id=case.id,
            action_type=payload.action_type,
            proposed_action=proposed_action,
            status=ApprovalStatus.PENDING,
            requested_by=payload.requested_by,
        )
        session.add(approval)
        session.flush()
        session.add(
            AuditLog(
                case_id=case.id,
                actor_type=ActorType.AGENT,
                actor_id=payload.requested_by,
                action="APPROVAL_REQUESTED",
                details={
                    "approval_id": str(approval.id),
                    "action_type": payload.action_type,
                    "proposed_action": proposed_action,
                },
            )
        )
        session.commit()
        session.refresh(approval)
        return ApprovalRead.model_validate(approval)

    @application.get(
        "/cases/{case_id}/approvals",
        response_model=list[ApprovalRead],
        tags=["approvals"],
    )
    def list_case_approvals(
        case_id: str,
        session: DbSession,
    ) -> list[ApprovalRead]:
        case = _resolve_case(session, case_id)
        approvals = sorted(case.approvals, key=lambda a: a.created_at, reverse=True)
        return [ApprovalRead.model_validate(a) for a in approvals]

    AUTHORIZED_REVIEWER_ROLES = frozenset(
        {"ops_lead", "human_reviewer", "support_manager", "supervisor", "admin"}
    )

    @application.post(
        "/approvals/{approval_id}/decision",
        response_model=ApprovalRead,
        tags=["approvals"],
    )
    def decide_approval(
        approval_id: UUID,
        payload: ApprovalDecisionRequest,
        session: DbSession,
    ) -> ApprovalRead:
        approval = session.get(Approval, approval_id)
        if approval is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Approval '{approval_id}' not found.",
            )

        # Reject unauthorized / self-approval attempts before changing state
        role_lower = payload.reviewer_role.strip().lower() if payload.reviewer_role else None
        is_unauthorized = (
            payload.reviewed_by == approval.requested_by
            or payload.reviewed_by.lower().startswith(("agent:", "bot:", "eve:"))
            or (role_lower is not None and role_lower not in AUTHORIZED_REVIEWER_ROLES)
        )
        if is_unauthorized:
            session.add(
                AuditLog(
                    case_id=approval.case_id,
                    actor_type=ActorType.SYSTEM,
                    actor_id=payload.reviewed_by,
                    action="APPROVAL_UNAUTHORIZED_ATTEMPT",
                    details={
                        "approval_id": str(approval.id),
                        "reviewer_role": payload.reviewer_role,
                        "attempted_decision": payload.decision,
                    },
                )
            )
            session.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Unauthorized or self-approval attempt rejected.",
            )

        if approval.status != ApprovalStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval '{approval_id}' is already {approval.status.value}.",
            )

        # Enforce expiration if expires_at was configured in proposed_action
        raw_expires = approval.proposed_action.get("expires_at")
        if isinstance(raw_expires, str) and raw_expires:
            expires_dt = datetime.fromisoformat(raw_expires)
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=UTC)
            now = utc_now()
            if now > expires_dt:
                approval.status = ApprovalStatus.CANCELLED
                approval.reviewed_at = now
                session.add(
                    AuditLog(
                        case_id=approval.case_id,
                        actor_type=ActorType.SYSTEM,
                        actor_id="governance.expiration",
                        action="APPROVAL_EXPIRED",
                        details={
                            "approval_id": str(approval.id),
                            "expired_at": expires_dt.isoformat(),
                        },
                    )
                )
                session.commit()
                raise HTTPException(
                    status_code=status.HTTP_410_GONE,
                    detail=f"Approval '{approval_id}' has expired and was cancelled.",
                )

        approval.status = ApprovalStatus(payload.decision)
        approval.reviewed_by = payload.reviewed_by
        approval.reviewer_comment = payload.reviewer_comment
        approval.reviewed_at = utc_now()

        session.add(
            AuditLog(
                case_id=approval.case_id,
                actor_type=ActorType.HUMAN,
                actor_id=payload.reviewed_by,
                action="APPROVAL_DECIDED",
                details={
                    "approval_id": str(approval.id),
                    "decision": payload.decision,
                    "action_type": approval.action_type,
                    "reviewer_role": payload.reviewer_role,
                    "reviewer_comment": payload.reviewer_comment,
                },
            )
        )
        session.commit()
        session.refresh(approval)
        return ApprovalRead.model_validate(approval)

    return application


app = create_app()
