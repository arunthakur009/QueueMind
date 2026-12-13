"""Approved external action execution service with idempotency, RBAC, and audit logging."""

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from queuemind.audit.ledger import record_audit_event
from queuemind.db.base import utc_now
from queuemind.db.models import Approval, Case, CaseMessage, ExternalActionExecution
from queuemind.enums import ActorType, ApprovalStatus, ExternalActionStatus, UserRole
from queuemind.integrations.base import (
    AdapterError,
    AdapterExecutionRequest,
    AdapterValidationError,
    ExternalActionAdapter,
)
from queuemind.integrations.mocks import DEFAULT_ADAPTER_REGISTRY
from queuemind.intelligence.intent_guard import evaluate_fulfillment_action_guard

EXECUTION_ALLOWED_ROLES = frozenset(
    {UserRole.SUPPORT_MANAGER, UserRole.OPS_LEAD, UserRole.ADMIN}
)


class ActionForbiddenError(PermissionError):
    """Raised when actor lacks permission to execute an approved action."""


class ActionNotFoundError(LookupError):
    """Raised when the target approval or case cannot be found in tenant scope."""


class ActionConflictError(RuntimeError):
    """Raised when execution violates approval status or idempotency state."""


class ActionValidationError(ValueError):
    """Raised when the action type or payload is invalid."""


@dataclass
class ExecutionOutcome:
    """Outcome wrapper distinguishing fresh execution vs idempotent replay."""

    execution: ExternalActionExecution
    deduplicated: bool


def _resolve_adapter(
    action_type: str,
    registry: Mapping[str, ExternalActionAdapter] | None,
) -> ExternalActionAdapter:
    adapters = registry if registry is not None else DEFAULT_ADAPTER_REGISTRY
    normalized = action_type.strip().lower()
    adapter = adapters.get(normalized)
    if adapter is None:
        raise ActionValidationError(
            f"Unsupported external action_type '{action_type}'. No registered adapter."
        )
    return adapter


def execute_approved_action(
    session: Session,
    *,
    tenant_id: UUID,
    approval_id: UUID,
    actor_username: str,
    actor_role: UserRole,
    idempotency_key: str,
    timeout_seconds: float = 5.0,
    adapter_registry: Mapping[str, ExternalActionAdapter] | None = None,
) -> ExecutionOutcome:
    """Execute a pre-approved external action through a safe typed adapter.

    Enforces:
    - Manager/ops/admin role check
    - Tenant scoping
    - Strict APPROVED state check (approval != execution; pending/rejected/expired blocked)
    - Idempotency deduplication and single-execution-per-approval lock
    - Explicit EXECUTION_INITIATED -> EXECUTION_SUCCEEDED / EXECUTION_FAILED audit trail
    """
    if actor_role not in EXECUTION_ALLOWED_ROLES:
        raise ActionForbiddenError(
            f"Role '{actor_role.value}' is not authorized to initiate external executions."
        )

    cleaned_key = idempotency_key.strip()
    if not cleaned_key:
        raise ActionValidationError("Idempotency-Key must not be empty.")

    approval_stmt = select(Approval).where(
        Approval.id == approval_id,
        Approval.tenant_id == tenant_id,
    )
    if session.bind is not None and session.bind.dialect.name != "sqlite":
        approval_stmt = approval_stmt.with_for_update()
    approval = session.scalar(approval_stmt)
    if approval is None:
        raise ActionNotFoundError(f"Approval '{approval_id}' not found.")

    existing_by_key = session.scalar(
        select(ExternalActionExecution).where(
            ExternalActionExecution.tenant_id == tenant_id,
            ExternalActionExecution.idempotency_key == cleaned_key,
        )
    )
    if existing_by_key is not None:
        if existing_by_key.approval_id != approval.id:
            raise ActionConflictError(
                "Idempotency-Key has already been used for a different approval."
            )
        return ExecutionOutcome(execution=existing_by_key, deduplicated=True)

    existing_for_approval = session.scalar(
        select(ExternalActionExecution).where(
            ExternalActionExecution.approval_id == approval.id,
        )
    )
    if existing_for_approval is not None:
        raise ActionConflictError(
            f"Approval '{approval.id}' already has an execution record "
            f"({existing_for_approval.status.value})."
        )

    if approval.status != ApprovalStatus.APPROVED:
        raise ActionConflictError(
            f"Cannot execute action for approval in status '{approval.status.value}'. "
            "Explicit APPROVED decision is required first."
        )
    if approval.reviewed_by and approval.reviewed_by == approval.requested_by:
        raise ActionForbiddenError(
            "Self-approved actions cannot be executed."
        )

    case_stmt = select(Case).where(Case.id == approval.case_id, Case.tenant_id == tenant_id)
    if session.bind is not None and session.bind.dialect.name != "sqlite":
        case_stmt = case_stmt.with_for_update()
    case = session.scalar(case_stmt)
    if case is not None:
        # Re-load fresh links under the row lock without outer-join FOR UPDATE restrictions
        session.expire(case, ["case_messages"])
        case.case_messages = list(
            session.scalars(
                select(CaseMessage)
                .options(joinedload(CaseMessage.message))
                .where(CaseMessage.case_id == case.id)
            ).all()
        )
        allowed, block_code, block_reason = evaluate_fulfillment_action_guard(
            case,
            approval.action_type,
            approval_created_at=approval.created_at,
        )
        if not allowed:
            record_audit_event(
                session,
                tenant_id=tenant_id,
                case_id=approval.case_id,
                actor_type=ActorType.SYSTEM,
                actor_id="integrations.intent_guard",
                action="EXECUTION_BLOCKED_INTENT_SUPERSEDED",
                target_type="approval",
                target_id=str(approval.id),
                details={
                    "approval_id": str(approval.id),
                    "action_type": approval.action_type,
                    "block_code": block_code,
                    "reason": block_reason,
                    "initiated_by": actor_username,
                },
            )
            session.commit()
            raise ActionConflictError(
                block_reason
                or f"Execution blocked: customer intent superseded approval '{approval.id}'."
            )

    adapter = _resolve_adapter(approval.action_type, adapter_registry)
    request = AdapterExecutionRequest(
        tenant_id=tenant_id,
        case_id=approval.case_id,
        approval_id=approval.id,
        action_type=approval.action_type,
        idempotency_key=cleaned_key,
        proposed_action=dict(approval.proposed_action or {}),
        initiated_by=actor_username,
        timeout_seconds=timeout_seconds,
    )

    try:
        adapter.validate_payload(request)
    except AdapterValidationError as exc:
        raise ActionValidationError(str(exc)) from exc

    execution = ExternalActionExecution(
        tenant_id=tenant_id,
        case_id=approval.case_id,
        approval_id=approval.id,
        adapter_name=adapter.adapter_name,
        action_type=approval.action_type,
        idempotency_key=cleaned_key,
        status=ExternalActionStatus.EXECUTION_INITIATED,
        initiated_by=actor_username,
        request_payload=request.proposed_action,
        response_payload={},
    )
    session.add(execution)
    session.flush()

    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=approval.case_id,
        actor_type=ActorType.HUMAN,
        actor_id=actor_username,
        action="external_action_initiated",
        target_type="external_action_execution",
        target_id=str(execution.id),
        details={
            "approval_id": str(approval.id),
            "adapter_name": adapter.adapter_name,
            "action_type": approval.action_type,
            "idempotency_key": cleaned_key,
        },
    )

    try:
        result = adapter.execute(request)
    except AdapterError as exc:
        execution.status = ExternalActionStatus.EXECUTION_FAILED
        execution.error_message = str(exc)
        execution.completed_at = utc_now()
        execution.response_payload = {"real_side_effect": False, "error": str(exc)}
        record_audit_event(
            session,
            tenant_id=tenant_id,
            case_id=approval.case_id,
            actor_type=ActorType.SYSTEM,
            actor_id=f"integration.{adapter.adapter_name}",
            action="external_action_failed",
            target_type="external_action_execution",
            target_id=str(execution.id),
            details={
                "approval_id": str(approval.id),
                "error": str(exc),
            },
        )
        session.commit()
        session.refresh(execution)
        return ExecutionOutcome(execution=execution, deduplicated=False)

    execution.status = (
        ExternalActionStatus.EXECUTION_SUCCEEDED
        if result.succeeded
        else ExternalActionStatus.EXECUTION_FAILED
    )
    execution.response_payload = {
        "external_reference": result.external_reference,
        "real_side_effect": result.real_side_effect,
        **result.payload,
    }
    execution.error_message = result.error_message
    execution.completed_at = result.executed_at
    record_audit_event(
        session,
        tenant_id=tenant_id,
        case_id=approval.case_id,
        actor_type=ActorType.SYSTEM,
        actor_id=f"integration.{adapter.adapter_name}",
        action=(
            "external_action_succeeded"
            if execution.status == ExternalActionStatus.EXECUTION_SUCCEEDED
            else "external_action_failed"
        ),
        target_type="external_action_execution",
        target_id=str(execution.id),
        details={
            "approval_id": str(approval.id),
            "external_reference": result.external_reference,
            "real_side_effect": result.real_side_effect,
        },
    )
    session.commit()
    session.refresh(execution)
    return ExecutionOutcome(execution=execution, deduplicated=False)


def list_case_executions(
    session: Session,
    *,
    tenant_id: UUID,
    case_id: UUID,
) -> list[ExternalActionExecution]:
    """List external action execution records for a case in tenant scope."""
    return list(
        session.scalars(
            select(ExternalActionExecution)
            .where(
                ExternalActionExecution.tenant_id == tenant_id,
                ExternalActionExecution.case_id == case_id,
            )
            .order_by(ExternalActionExecution.created_at)
        )
    )
