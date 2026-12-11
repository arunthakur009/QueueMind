"""Pydantic v2 schemas for RiskAssessment."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import CaseCategory, EvidenceSource, Priority, RiskType


class EvidenceItem(BaseModel):
    """Structured evidence item with explicit source attribution."""

    text: str
    risk_type: RiskType | None = None
    category: CaseCategory | None = None
    source: EvidenceSource = EvidenceSource.CUSTOMER_MESSAGE
    message_id: UUID | None = None


class ScoreBreakdown(BaseModel):
    """Normalized 0-100 factor scores used when no hard override applies."""

    risk_severity: float = Field(ge=0.0, le=100.0)
    customer_impact: float = Field(ge=0.0, le=100.0)
    time_sensitivity: float = Field(ge=0.0, le=100.0)
    unresolved_history: float = Field(ge=0.0, le=100.0)
    public_exposure: float = Field(ge=0.0, le=100.0)
    weighted_score: float = Field(ge=0.0, le=100.0)


class CaseAssessmentResult(BaseModel):
    """Full structured output produced by the intelligence engine."""

    category: CaseCategory
    priority: Priority
    risk_score: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float = Field(ge=0.0, le=1.0)
    risk_types: list[RiskType] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    applied_override: str | None = None
    score_breakdown: ScoreBreakdown | None = None
    explanation: str = Field(min_length=1)
    requires_human_review: bool = False


class RiskAssessmentCreate(BaseModel):
    """Input schema for storing a structured RiskAssessment."""

    case_id: UUID
    priority: Priority
    risk_score: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_types: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    explanation: str = Field(min_length=1)
    requires_human_review: bool = False
    assessed_at: datetime


class RiskAssessmentRead(BaseModel):
    """Read schema for RiskAssessment."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    case_id: UUID
    priority: Priority
    risk_score: float | None
    confidence: float | None
    risk_types: list[str]
    evidence: list[dict[str, Any]]
    missing_information: list[str]
    explanation: str
    requires_human_review: bool
    assessed_at: datetime
