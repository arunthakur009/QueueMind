"""Strict Pydantic schemas for Stage 3 evidence-grounded response drafting & delivery."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from queuemind.enums import (
    ApprovalStatus,
    Channel,
    CustomerSentiment,
    DeliveryStatus,
    DraftStatus,
    EvidenceProvenance,
    ResolutionActionType,
    ResponseType,
    UserRole,
)


class EvidenceReferenceItem(BaseModel):
    """Reference to an actual backend record, message, assessment, or missing item."""

    model_config = ConfigDict(extra="forbid")

    ref_id: str = Field(min_length=1, max_length=255)
    provenance: EvidenceProvenance
    source_label: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=1000)
    is_mock_source: bool = False
    timestamp: datetime | None = None


class GroundedClaim(BaseModel):
    """Material factual claim bound to explicit provenance and evidence references."""

    model_config = ConfigDict(extra="forbid")

    statement: str = Field(min_length=1, max_length=1000)
    provenance: EvidenceProvenance
    evidence_ref_ids: list[str] = Field(default_factory=list, max_length=25)
    verified: bool = False


class ResolutionProposalSchema(BaseModel):
    """Structured non-executing action proposal attached to a customer response draft."""

    model_config = ConfigDict(extra="forbid")

    proposed_action: ResolutionActionType
    reason: str = Field(min_length=1, max_length=1000)
    relevant_evidence: list[str] = Field(default_factory=list, max_length=25)
    preconditions: list[str] = Field(default_factory=list, max_length=25)
    customer_intent: str = Field(min_length=1, max_length=500)
    expected_operator_role: UserRole = UserRole.SUPPORT_MANAGER
    requires_approval: bool = True
    unresolved_uncertainty: list[str] = Field(default_factory=list, max_length=25)
    proposed_payload: dict[str, Any] = Field(default_factory=dict)


class DraftPolicyValidationResult(BaseModel):
    """Deterministic backend validation output for a customer response draft."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    violations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    requires_human_review: bool = True
    requires_approval: bool = True
    required_role: UserRole | None = UserRole.SUPPORT_MANAGER
    initial_status: DraftStatus
    reasons: list[str] = Field(default_factory=list)


class StructuredResponseDraftCreate(BaseModel):
    """Structured draft submission produced by the response drafting specialist or operator."""

    model_config = ConfigDict(extra="forbid")

    channel: Channel | None = None
    detected_language: str | None = Field(default=None, max_length=32)
    language: str = Field(default="en", min_length=2, max_length=32)
    intent_summary: str = Field(min_length=1, max_length=1000)
    customer_sentiment: CustomerSentiment = CustomerSentiment.CONCERNED
    response_text: str = Field(min_length=1, max_length=20000)
    response_type: ResponseType
    evidence_references: list[EvidenceReferenceItem] = Field(default_factory=list, max_length=50)
    claims: list[GroundedClaim] = Field(default_factory=list, max_length=50)
    resolution_proposal: ResolutionProposalSchema | None = None
    requires_human_review: bool = True
    requires_approval: bool = True
    safety_escalation: bool = False
    missing_information: list[str] = Field(default_factory=list, max_length=30)
    confidence: float = Field(ge=0.0, le=1.0, default=0.5)
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by: str = Field(default="response_drafting_specialist", min_length=1, max_length=128)


class ResponseDraftEditRequest(BaseModel):
    """Operator edit to an existing draft (preserves original_text and requires re-approval)."""

    model_config = ConfigDict(extra="forbid")

    response_text: str = Field(min_length=1, max_length=20000)
    language: str | None = Field(default=None, min_length=2, max_length=32)
    edit_note: str | None = Field(default=None, max_length=1000)


class ResponseDraftDecisionRequest(BaseModel):
    """Operator approval or rejection of a validated, non-stale response draft."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["APPROVED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=2000)


class ResponseDraftDeliverRequest(BaseModel):
    """Explicit simulated delivery request for an approved, unchanged, non-stale draft."""

    model_config = ConfigDict(extra="forbid")

    timeout_seconds: float = Field(default=5.0, gt=0.0, le=30.0)


class ResponseDeliveryAttemptRead(BaseModel):
    """Persisted outcome of a response delivery simulation or send attempt."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    case_id: UUID
    draft_id: UUID
    channel: Channel
    adapter_name: str
    idempotency_key: str
    status: DeliveryStatus
    is_simulated: bool
    initiated_by: str
    delivered_text: str
    request_payload: dict[str, Any] = Field(default_factory=dict)
    response_payload: dict[str, Any] = Field(default_factory=dict)
    external_reference: str | None = None
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    deduplicated: bool = False


class ResponseDraftRead(BaseModel):
    """Complete structured Stage 3 response draft with provenance, policy, and delivery history."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    draft_id: UUID
    tenant_id: UUID
    case_id: UUID
    case_reference: str
    version: int
    status: DraftStatus
    channel: Channel
    detected_language: str | None = None
    language: str
    intent_summary: str
    customer_sentiment: CustomerSentiment
    response_type: ResponseType
    original_text: str
    response_text: str
    approved_text: str | None = None
    evidence_references: list[EvidenceReferenceItem] = Field(default_factory=list)
    claims: list[GroundedClaim] = Field(default_factory=list)
    resolution_proposal: ResolutionProposalSchema | None = None
    policy_validation: DraftPolicyValidationResult
    missing_information: list[str] = Field(default_factory=list)
    safety_escalation: bool
    requires_human_review: bool
    requires_approval: bool
    confidence: float
    stale: bool
    stale_reason: str | None = None
    approval_id: UUID | None = None
    approval_status: ApprovalStatus | None = None
    model_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by: str
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_comment: str | None = None
    created_at: datetime
    updated_at: datetime
    deliveries: list[ResponseDeliveryAttemptRead] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _map_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        return data
