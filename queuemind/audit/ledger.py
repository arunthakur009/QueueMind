"""Tamper-evident hash-chained AuditLog ledger and verification."""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from queuemind.db.base import DEFAULT_TENANT_ID, utc_now
from queuemind.db.models import AuditLog
from queuemind.enums import ActorType

GENESIS_HASH = "GENESIS"

SENSITIVE_KEY_MARKERS = (
    "api_key",
    "password",
    "secret",
    "token",
    "authorization",
    "credential",
)


class AuditImmutabilityError(RuntimeError):
    """Raised when code attempts to modify or delete an immutable AuditLog entry."""


@dataclass
class AuditVerificationResult:
    """Result of verifying the tamper-evident audit hash chain."""

    valid: bool
    checked_count: int
    errors: list[str] = field(default_factory=list)


def redact_sensitive_data(value: Any) -> Any:
    """Recursively redact secrets, tokens, and passwords from audit payloads."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(marker in key_lower for marker in SENSITIVE_KEY_MARKERS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_sensitive_data(v)
        return cleaned
    if isinstance(value, list):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, str) and value.startswith("sk-or-"):
        return "[REDACTED]"
    return value


def _canonical_timestamp(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def compute_audit_hash(entry: AuditLog) -> str:
    """Compute SHA-256 digest over canonical audit record fields."""
    payload = {
        "id": str(entry.id),
        "tenant_id": str(entry.tenant_id),
        "sequence_number": entry.sequence_number,
        "created_at": _canonical_timestamp(entry.created_at),
        "actor_type": entry.actor_type.value
        if hasattr(entry.actor_type, "value")
        else str(entry.actor_type),
        "actor_id": entry.actor_id,
        "action": entry.action,
        "target_type": entry.target_type,
        "target_id": entry.target_id,
        "case_id": str(entry.case_id) if entry.case_id is not None else None,
        "details": entry.details,
        "prev_hash": entry.prev_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def record_audit_event(
    session: Session,
    *,
    action: str,
    actor_type: ActorType,
    actor_id: str | None = None,
    tenant_id: uuid.UUID = DEFAULT_TENANT_ID,
    case_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
    entry_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
) -> AuditLog:
    """Append a tamper-evident, hash-chained AuditLog entry within the active session."""
    # Check both session.new (unflushed pending rows in same transaction) and persisted DB rows
    pending_for_tenant = [
        obj
        for obj in session.new
        if isinstance(obj, AuditLog)
        and obj.tenant_id == tenant_id
        and obj.sequence_number is not None
    ]

    stmt = (
        select(AuditLog)
        .where(AuditLog.tenant_id == tenant_id, AuditLog.sequence_number.is_not(None))
        .order_by(AuditLog.sequence_number.desc())
        .limit(1)
    )
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    latest_db = session.scalar(stmt)

    candidates = [x for x in [latest_db, *pending_for_tenant] if x is not None]
    if candidates:
        latest = max(candidates, key=lambda r: int(r.sequence_number or 0))
        next_seq = int(latest.sequence_number or 0) + 1
        prev_hash = latest.record_hash or GENESIS_HASH
    else:
        next_seq = 1
        prev_hash = GENESIS_HASH

    sanitized_details = redact_sensitive_data(details or {})
    ts = created_at or utc_now()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)

    entry = AuditLog(
        id=entry_id or uuid.uuid4(),
        tenant_id=tenant_id,
        case_id=case_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=sanitized_details,
        sequence_number=next_seq,
        prev_hash=prev_hash,
        created_at=ts,
    )
    entry.record_hash = compute_audit_hash(entry)
    session.add(entry)
    return entry


def verify_audit_chain(
    session: Session,
    tenant_id: uuid.UUID | None = None,
) -> AuditVerificationResult:
    """Verify hash chain continuity, sequence monotonicity, and record digests."""
    stmt = select(AuditLog).order_by(
        AuditLog.tenant_id.asc(),
        AuditLog.created_at.asc(),
        AuditLog.sequence_number.asc(),
        AuditLog.id.asc(),
    )
    if tenant_id is not None:
        stmt = stmt.where(AuditLog.tenant_id == tenant_id)

    rows = session.scalars(stmt).all()
    errors: list[str] = []
    by_tenant: dict[uuid.UUID, list[AuditLog]] = {}
    for row in rows:
        by_tenant.setdefault(row.tenant_id, []).append(row)

    for tid, tenant_rows in by_tenant.items():
        # Verify chronological order matches sequence order (catches reordering attacks)
        expected_seq = 1
        prev_hash = GENESIS_HASH

        for row in tenant_rows:
            if row.sequence_number is None or row.record_hash is None or row.prev_hash is None:
                errors.append(
                    f"Tenant {tid} audit {row.id} is missing sequence_number/prev_hash/record_hash."
                )
                continue

            if row.sequence_number != expected_seq:
                errors.append(
                    f"Tenant {tid} sequence break at audit {row.id}: "
                    f"expected sequence {expected_seq}, got {row.sequence_number} "
                    "(possible deletion or reordering)."
                )
            if row.prev_hash != prev_hash:
                errors.append(
                    f"Tenant {tid} prev_hash mismatch at seq {row.sequence_number} ({row.id}): "
                    f"expected {prev_hash[:12]}..., got {row.prev_hash[:12]}..."
                )
            expected_digest = compute_audit_hash(row)
            if row.record_hash != expected_digest:
                errors.append(
                    f"Tenant {tid} record_hash mismatch at seq {row.sequence_number} ({row.id}): "
                    "record contents appear modified."
                )

            expected_seq = row.sequence_number + 1
            prev_hash = row.record_hash

    return AuditVerificationResult(
        valid=len(errors) == 0,
        checked_count=len(rows),
        errors=errors,
    )


@event.listens_for(Session, "before_flush")
def _enforce_audit_immutability(session: Session, _flush_context: Any, _instances: Any) -> None:
    """Prevent application-level UPDATE or DELETE of AuditLog records."""
    if session.info.get("allow_audit_mutation_for_test"):
        return
    for obj in session.dirty:
        if isinstance(obj, AuditLog) and session.is_modified(obj):
            raise AuditImmutabilityError("AuditLog records are append-only and cannot be modified.")
    for obj in session.deleted:
        if isinstance(obj, AuditLog):
            raise AuditImmutabilityError("AuditLog records are append-only and cannot be deleted.")
