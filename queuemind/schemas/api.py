"""Pydantic v2 request and response schemas for the QueueMind FastAPI layer."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import (
    ActorType,
    CaseCategory,
    CaseStatus,
    Channel,
    ExternalActionStatus,
    Priority,
    RelationshipType,
    SupportTeam,
    UserRole,
    VerificationStatus,
    VerificationType,
)
from queuemind.schemas.case import CaseRead
from queuemind.schemas.complaint import ComplaintMessageRead
from queuemind.schemas.customer import CustomerRead
from queuemind.schemas.governance import ApprovalRead
from queuemind.schemas.risk import RiskAssessmentRead, ScoreBreakdown


class HealthResponse(BaseModel):
    """Liveness health check response."""

    status: str
    service: str
    database_connected: bool


class ReadyResponse(BaseModel):
    """Readiness probe response verifying configuration and database connectivity."""

    status: str
    service: str
    env: str
    database_connected: bool
    checks: dict[str, str] = Field(default_factory=dict)


class UserRead(BaseModel):
    """Public user metadata (never exposes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    username: str
    display_name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreateRequest(BaseModel):
    """Admin-only request body for provisioning a user within the admin's tenant."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=2, max_length=128)
    display_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=256)
    role: UserRole = UserRole.SUPPORT_AGENT


class AuthTokenRequest(BaseModel):
    """Username and password credential payload for issuing a bearer token."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)
    tenant_slug: str | None = Field(default=None, min_length=1, max_length=64)


class AuthTokenResponse(BaseModel):
    """Signed JWT bearer token response."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserRead


class PrincipalResponse(BaseModel):
    """Currently authenticated principal summary."""

    user_id: UUID
    tenant_id: UUID
    tenant_slug: str
    username: str
    display_name: str
    role: UserRole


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
    channels: list[Channel] = Field(default_factory=list)
    latest_channel: Channel | None = None
    conversation_ref: str | None = None
    customer_identity_verified: bool | None = None
    has_attachments: bool = False
    attachment_count: int = 0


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

    model_config = ConfigDict(extra="forbid")

    action_type: str = Field(min_length=1, max_length=128)
    proposed_action: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(default="queuemind-operations-agent", min_length=1, max_length=128)
    expires_at: datetime | None = None


class ApprovalDecisionRequest(BaseModel):
    """Request body for recording a human approval or rejection decision."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    reviewed_by: str | None = Field(default=None, min_length=1, max_length=128)
    reviewer_role: str | None = Field(default=None, max_length=64)
    reviewer_comment: str | None = Field(default=None, max_length=2000)


class ExternalActionExecuteRequest(BaseModel):
    """Optional parameters for triggering an approved external action adapter."""

    model_config = ConfigDict(extra="forbid")

    timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)


class ExternalActionExecutionRead(BaseModel):
    """Read schema for an external action adapter execution attempt."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    case_id: UUID
    approval_id: UUID
    adapter_name: str
    action_type: str
    idempotency_key: str
    status: ExternalActionStatus
    initiated_by: str
    request_payload: dict[str, Any]
    response_payload: dict[str, Any]
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None
    deduplicated: bool = False


class AuditVerificationResponse(BaseModel):
    """Hash-chain audit integrity verification result."""

    valid: bool
    checked_count: int
    errors: list[str] = Field(default_factory=list)


class ApprovalQueueItem(BaseModel):
    """Tenant-scoped approval entry enriched with case and execution summary."""

    approval: ApprovalRead
    case_reference: str
    case_title: str
    case_priority: Priority
    case_category: CaseCategory
    execution: ExternalActionExecutionRead | None = None


class AuditLogDetailRead(BaseModel):
    """Extended read schema for hash-chained AuditLog inspection."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    case_id: UUID | None
    actor_type: ActorType
    actor_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    sequence_number: int | None
    prev_hash: str | None
    record_hash: str | None
    created_at: datetime


class AuditLogListResponse(BaseModel):
    """Paginated global AuditLog response."""

    items: list[AuditLogDetailRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class CaseAssignRequest(BaseModel):
    """Request body for assigning a case to a supported team and/or tenant operator."""

    model_config = ConfigDict(extra="forbid")

    assigned_team: SupportTeam | None = None
    assigned_agent: str | None = Field(default=None, min_length=1, max_length=128)


class CaseStatusUpdateRequest(BaseModel):
    """Request body for transitioning a case's workflow status."""

    model_config = ConfigDict(extra="forbid")

    status: CaseStatus
    reason: str | None = Field(default=None, max_length=1000)
    expected_status: CaseStatus | None = None


class VerificationFindingResponse(BaseModel):
    """Structured read-only verification finding against stored company records."""

    status: VerificationStatus
    verification_type: VerificationType
    case_reference: str
    evidence_summary: str
    evidence_source: str
    evidence_timestamp: datetime | None = None
    is_mock_source: bool
    source_mode: Literal["mock_adapter", "internal_case_database", "unavailable"]
    customer_claim_summary: str | None = None
    company_record_summary: dict[str, Any] | None = None
    limitations: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class ChannelStatusRead(BaseModel):
    """Configuration readiness report for an inbound complaint channel."""

    channel: Channel
    provider_name: str
    configured: bool
    status: Literal["operational", "unconfigured"]


class WebChatSessionResponse(BaseModel):
    """Issued signed web chat conversation token metadata."""

    token: str
    token_type: Literal["WebChat"] = "WebChat"
    expires_in: int
    conversation_id: str
    tenant_id: UUID
    mode: Literal["anonymous", "authenticated"]


class IntakeReceiptItem(BaseModel):
    """Sanitized processing outcome for one accepted inbound channel message."""

    channel: Channel
    external_event_id: str
    external_message_id: str
    conversation_id: str | None = None
    case_reference: str
    message_id: UUID
    priority: Priority
    relationship_type: RelationshipType
    identity_verified: bool
    idempotent_replay: bool


class WebhookIntakeResponse(BaseModel):
    """Durable acknowledgement returned to inbound webhook callers."""

    accepted: bool = True
    processed_count: int
    items: list[IntakeReceiptItem] = Field(default_factory=list)
