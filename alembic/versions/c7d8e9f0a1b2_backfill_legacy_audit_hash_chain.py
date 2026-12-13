"""backfill_legacy_audit_hash_chain

Revision ID: c7d8e9f0a1b2
Revises: 52256634f0c9
Create Date: 2026-12-13 13:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.orm import Session

from alembic import op
from queuemind.audit.ledger import GENESIS_HASH, compute_audit_hash, redact_sensitive_data
from queuemind.db.models import AuditLog

# revision identifiers, used by Alembic.
revision: str = "c7d8e9f0a1b2"
down_revision: str | Sequence[str] | None = "52256634f0c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Seal pre-Phase-4 legacy AuditLog rows that lacked hash-chain fields."""
    bind = op.get_bind()
    session = Session(bind=bind)
    rows = session.scalars(
        sa.select(AuditLog).order_by(
            AuditLog.tenant_id.asc(),
            AuditLog.created_at.asc(),
            AuditLog.id.asc(),
        )
    ).all()

    by_tenant: dict[object, list[AuditLog]] = {}
    for row in rows:
        by_tenant.setdefault(row.tenant_id, []).append(row)

    audit_table = sa.table(
        "audit_logs",
        sa.column("id", sa.Uuid()),
        sa.column("details", sa.JSON()),
        sa.column("sequence_number", sa.Integer()),
        sa.column("prev_hash", sa.String(length=64)),
        sa.column("record_hash", sa.String(length=64)),
    )

    for _tenant_id, tenant_rows in by_tenant.items():
        has_legacy = any(
            r.sequence_number is None or r.prev_hash is None or r.record_hash is None
            for r in tenant_rows
        )
        if not has_legacy:
            continue

        prev_hash = GENESIS_HASH
        for seq, row in enumerate(tenant_rows, start=1):
            clean_details = redact_sensitive_data(row.details or {})
            row.details = clean_details
            row.sequence_number = seq
            row.prev_hash = prev_hash
            digest = compute_audit_hash(row)
            row.record_hash = digest
            op.execute(
                sa.update(audit_table)
                .where(audit_table.c.id == row.id)
                .values(
                    details=clean_details,
                    sequence_number=seq,
                    prev_hash=prev_hash,
                    record_hash=digest,
                )
            )
            prev_hash = digest

    session.expunge_all()


def downgrade() -> None:
    """No-op downgrade; Phase 4 downgrade drops the hash-chain columns directly."""
