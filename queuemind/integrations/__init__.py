"""Safe external action adapter boundaries and mock implementations."""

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
from queuemind.integrations.mocks import (
    DEFAULT_ADAPTER_REGISTRY,
    MockOrderManagementAdapter,
    MockPaymentRefundAdapter,
    MockSocialResponseAdapter,
)
from queuemind.integrations.service import (
    ActionConflictError,
    ActionForbiddenError,
    ActionNotFoundError,
    ActionValidationError,
    ExecutionOutcome,
    execute_approved_action,
    list_case_executions,
)

__all__ = [
    "ActionConflictError",
    "ActionForbiddenError",
    "ActionNotFoundError",
    "ActionValidationError",
    "AdapterError",
    "AdapterExecutionRequest",
    "AdapterExecutionResult",
    "AdapterTimeoutError",
    "AdapterValidationError",
    "DEFAULT_ADAPTER_REGISTRY",
    "ExecutionOutcome",
    "ExternalActionAdapter",
    "MockOrderManagementAdapter",
    "MockPaymentRefundAdapter",
    "MockSocialResponseAdapter",
    "OrderManagementAdapter",
    "PaymentRefundAdapter",
    "SocialResponseAdapter",
    "execute_approved_action",
    "list_case_executions",
]
