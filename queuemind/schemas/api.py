"""Pydantic v2 request and response schemas for the QueueMind FastAPI layer."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from queuemind.enums import CaseCategory, RelationshipType
from queuemind.schemas.case import CaseRead
from queuemind.schemas.complaint import ComplaintMessageRead
from queuemind.schemas.customer import CustomerRead
from queuemind.schemas.governance import ApprovalRead
from queuemind.schemas.risk import RiskAssessmentRead, ScoreBreakdown


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    service: str
    database_connected: bool


class CaseMessageDetail(BaseModel):
    """Chronological message entry within a consolidated case."""

    relationship_type: RelationshipType
    linked_at: datetime
    message: ComplaintMessageRead


class CaseDetailResponse(BaseModel):
    """Full case detail including customer, chronological messages, assessments, and approvals."""

    case: CaseRead
    customer: CustomerRead | None = None
    messages: list[CaseMessageDetail] = Field(default_factory=list)
    assessments: list[RiskAssessmentRead] = Field(default_factory=list)
    approvals: list[ApprovalRead] = Field(default_factory=list)


class AssessCaseResponse(BaseModel):
    """Response returned when running the deterministic intelligence engine on a case."""

    case: CaseRead
    assessment: RiskAssessmentRead
    category: CaseCategory
    applied_override: str | None = None
    score_breakdown: ScoreBreakdown | None = None


class QueueItemResponse(BaseModel):
    """Prioritised complaint queue entry."""

    case: CaseRead
    customer_name: str | None = None
    message_count: int
    latest_assessment: RiskAssessmentRead | None = None


class QueueSummaryResponse(BaseModel):
    """Aggregated queue counts grouped by priority, category, and status."""

    total_cases: int
    total_messages: int
    by_priority: dict[str, int]
    by_category: dict[str, int]
    by_status: dict[str, int]
    requires_human_review_count: int
    pending_approvals_count: int


class ApprovalRequestCreate(BaseModel):
    """Request body for proposing a consequential action requiring human approval."""

    action_type: str = Field(min_length=1, max_length=128)
    proposed_action: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(default="queuemind-operations-agent", min_length=1, max_length=128)
    expires_at: datetime | None = None


class ApprovalDecisionRequest(BaseModel):
    """Request body for recording a human approval or rejection decision."""

    decision: Literal["APPROVED", "REJECTED"]
    reviewed_by: str = Field(min_length=1, max_length=128)
    reviewer_role: str | None = Field(default=None, max_length=64)
    reviewer_comment: str | None = None
