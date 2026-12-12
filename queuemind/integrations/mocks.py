"""Deterministic non-executing mock adapters for tests and staging."""

from collections.abc import Callable
from typing import Any

from queuemind.db.base import utc_now
from queuemind.integrations.base import (
    AdapterError,
    AdapterExecutionRequest,
    AdapterExecutionResult,
    AdapterTimeoutError,
    AdapterValidationError,
    ExternalActionAdapter,
    OrderManagementAdapter,
    PaymentRefundAdapter,
    SocialResponseAdapter,
)


class _ConfigurableMockMixin:
    """Shared mock execution behavior: strictly no live external calls."""

    def __init__(
        self,
        *,
        fail_with: str | None = None,
        simulate_timeout: bool = False,
        hook: Callable[[AdapterExecutionRequest], None] | None = None,
    ) -> None:
        self.fail_with = fail_with
        self.simulate_timeout = simulate_timeout
        self.hook = hook
        self.recorded_calls: list[AdapterExecutionRequest] = []

    def _run_mock(
        self,
        adapter_name: str,
        request: AdapterExecutionRequest,
        extra_payload: dict[str, Any],
    ) -> AdapterExecutionResult:
        if self.hook is not None:
            self.hook(request)
        if self.simulate_timeout:
            raise AdapterTimeoutError(
                f"Mock timeout after {request.timeout_seconds}s in adapter '{adapter_name}'."
            )
        if self.fail_with:
            raise AdapterError(self.fail_with)
        self.recorded_calls.append(request)
        return AdapterExecutionResult(
            adapter_name=adapter_name,
            succeeded=True,
            external_reference=f"MOCK-{adapter_name.upper()}-{str(request.approval_id)[:8]}",
            real_side_effect=False,
            payload={
                "mock_mode": True,
                "real_side_effect": False,
                "idempotency_key": request.idempotency_key,
                **extra_payload,
            },
            executed_at=utc_now(),
        )


class MockPaymentRefundAdapter(_ConfigurableMockMixin, PaymentRefundAdapter):
    """Safe mock payment/refund adapter (never moves real money)."""

    def validate_payload(self, request: AdapterExecutionRequest) -> None:
        amount = request.proposed_action.get("amount")
        if amount is not None:
            if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
                raise AdapterValidationError("Refund 'amount' must be a positive number.")

    def execute(self, request: AdapterExecutionRequest) -> AdapterExecutionResult:
        self.validate_payload(request)
        return self._run_mock(
            self.adapter_name,
            request,
            {
                "order_reference": request.proposed_action.get("order_reference"),
                "amount": request.proposed_action.get("amount"),
                "currency": request.proposed_action.get("currency", "INR"),
                "simulated_status": "MOCK_REFUND_RECORDED_NO_PAYMENT_SENT",
            },
        )


class MockOrderManagementAdapter(_ConfigurableMockMixin, OrderManagementAdapter):
    """Safe mock OMS adapter (never cancels real orders)."""

    def validate_payload(self, request: AdapterExecutionRequest) -> None:
        order_ref = request.proposed_action.get("order_reference")
        if order_ref is not None and not str(order_ref).strip():
            raise AdapterValidationError("Order reference cannot be blank when supplied.")

    def execute(self, request: AdapterExecutionRequest) -> AdapterExecutionResult:
        self.validate_payload(request)
        return self._run_mock(
            self.adapter_name,
            request,
            {
                "order_reference": request.proposed_action.get("order_reference"),
                "simulated_status": "MOCK_ORDER_CANCEL_RECORDED_NO_OMS_CALL",
            },
        )


class MockSocialResponseAdapter(_ConfigurableMockMixin, SocialResponseAdapter):
    """Safe mock social publishing adapter (never posts to public channels)."""

    def validate_payload(self, request: AdapterExecutionRequest) -> None:
        message = (
            request.proposed_action.get("message")
            or request.proposed_action.get("draft_reply")
        )
        if message is not None and len(str(message)) > 2000:
            raise AdapterValidationError("Social response text exceeds 2000 characters.")

    def execute(self, request: AdapterExecutionRequest) -> AdapterExecutionResult:
        self.validate_payload(request)
        return self._run_mock(
            self.adapter_name,
            request,
            {
                "channel": request.proposed_action.get("channel"),
                "simulated_status": "MOCK_SOCIAL_REPLY_RECORDED_NOT_PUBLISHED",
            },
        )


def build_default_adapter_registry() -> dict[str, ExternalActionAdapter]:
    """Build fresh non-executing mock adapter mappings keyed by action_type."""
    payment = MockPaymentRefundAdapter()
    oms = MockOrderManagementAdapter()
    social = MockSocialResponseAdapter()
    registry: dict[str, ExternalActionAdapter] = {}
    for adapter in (payment, oms, social):
        for action_type in adapter.supported_action_types:
            registry[action_type] = adapter
    return registry


DEFAULT_ADAPTER_REGISTRY: dict[str, ExternalActionAdapter] = build_default_adapter_registry()
