"""Pydantic v2 schemas for RiskAssessment."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queuemind.enums import Priority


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
