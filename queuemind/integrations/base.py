"""Typed external integration adapter contracts (non-executing interfaces)."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AdapterError(RuntimeError):
    """Base error raised by an external action adapter."""


class AdapterValidationError(AdapterError):
    """Raised when proposed action payload fails adapter input validation."""


class AdapterTimeoutError(AdapterError):
    """Raised when an external adapter call exceeds its timeout budget."""


class AdapterExecutionRequest(BaseModel):
    """Validated request handed to an external adapter after approval verification."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    case_id: UUID
    approval_id: UUID
    action_type: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    proposed_action: dict[str, Any] = Field(default_factory=dict)
    initiated_by: str = Field(min_length=1, max_length=128)
    timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)


class AdapterExecutionResult(BaseModel):
    """Structured result returned by an external adapter."""

    model_config = ConfigDict(extra="forbid")

    adapter_name: str
    succeeded: bool
    external_reference: str | None = None
    real_side_effect: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None
    executed_at: datetime


class ExternalActionAdapter(ABC):
    """Abstract contract for gated external action providers."""

    adapter_name: str
    supported_action_types: frozenset[str]

    @abstractmethod
    def validate_payload(self, request: AdapterExecutionRequest) -> None:
        """Validate action-specific fields before initiating execution."""

    @abstractmethod
    def execute(self, request: AdapterExecutionRequest) -> AdapterExecutionResult:
        """Execute (or simulate in mock mode) the pre-approved action."""


class PaymentRefundAdapter(ExternalActionAdapter, ABC):
    """Interface for payment/refund gateway providers."""

    adapter_name = "payment_refund"
    supported_action_types = frozenset({"refund", "refund_execution", "process_refund"})


class OrderManagementAdapter(ExternalActionAdapter, ABC):
    """Interface for order management system cancellations/modifications."""

    adapter_name = "order_management"
    supported_action_types = frozenset(
        {"cancel_order", "order_cancellation", "cancellation"}
    )


class SocialResponseAdapter(ExternalActionAdapter, ABC):
    """Interface for public social-media publishing providers."""

    adapter_name = "social_response"
    supported_action_types = frozenset(
        {"public_social_response", "social_response", "public_reply"}
    )
