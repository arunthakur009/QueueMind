"""phase4_hardening

Revision ID: 52256634f0c9
Revises: d8c4f10ab7a3
Create Date: 2026-12-13 01:10:46.333860

"""
from collections.abc import Sequence

import sqlalchemy as sa

import queuemind.db.base
from alembic import op
from queuemind.db.base import (
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_NAME,
    DEFAULT_TENANT_SLUG,
    utc_now,
)

# revision identifiers, used by Alembic.
revision: str = "52256634f0c9"
down_revision: str | Sequence[str] | None = "d8c4f10ab7a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _backfill_tenant_column(table_name: str, fk_name: str) -> None:
    """Non-destructively add tenant_id, backfill existing rows to default tenant, and enforce NOT NULL."""
    with op.batch_alter_table(table_name, schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Uuid(), nullable=True))

    table = sa.table(table_name, sa.column("tenant_id", sa.Uuid()))
    op.execute(table.update().where(table.c.tenant_id.is_(None)).values(tenant_id=DEFAULT_TENANT_ID))

    with op.batch_alter_table(table_name, schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_index(batch_op.f(f"ix_{table_name}_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key(fk_name, "tenants", ["tenant_id"], ["id"], ondelete="RESTRICT")


def upgrade() -> None:
    """Upgrade schema with multi-tenancy, users, indexes, audit hash chain, and external actions."""
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("tenants", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_tenants_slug"), ["slug"], unique=True)

    tenants_table = sa.table(
        "tenants",
        sa.column("id", sa.Uuid()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", queuemind.db.base.UTCDateTime(timezone=True)),
    )
    op.bulk_insert(
        tenants_table,
        [
            {
                "id": DEFAULT_TENANT_ID,
                "slug": DEFAULT_TENANT_SLUG,
                "name": DEFAULT_TENANT_NAME,
                "is_active": True,
                "created_at": utc_now(),
            }
        ],
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum(
                "SUPPORT_AGENT",
                "SUPPORT_MANAGER",
                "OPS_LEAD",
                "ADMIN",
                name="userrole",
                native_enum=False,
                length=50,
            ),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_users_tenant_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "username", name="uq_users_tenant_username"),
    )
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_users_tenant_id"), ["tenant_id"], unique=False)

    op.create_table(
        "external_action_executions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("approval_id", sa.Uuid(), nullable=False),
        sa.Column("adapter_name", sa.String(length=64), nullable=False),
        sa.Column("action_type", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "EXECUTION_INITIATED",
                "EXECUTION_SUCCEEDED",
                "EXECUTION_FAILED",
                name="externalactionstatus",
                native_enum=False,
                length=50,
            ),
            nullable=False,
        ),
        sa.Column("initiated_by", sa.String(length=128), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("completed_at", queuemind.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.id"],
            name="fk_external_exec_approval_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name="fk_external_exec_case_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name="fk_external_exec_tenant_id", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_id", name="uq_external_exec_one_per_approval"),
        sa.UniqueConstraint(
            "tenant_id", "idempotency_key", name="uq_external_exec_tenant_idempotency"
        ),
    )
    with op.batch_alter_table("external_action_executions", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_external_action_executions_approval_id"), ["approval_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_external_action_executions_case_id"), ["case_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_external_action_executions_status"), ["status"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_external_action_executions_tenant_id"), ["tenant_id"], unique=False
        )

    _backfill_tenant_column("approvals", "fk_approvals_tenant_id")
    with op.batch_alter_table("approvals", schema=None) as batch_op:
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))
        batch_op.create_unique_constraint(
            "uq_approvals_tenant_idempotency", ["tenant_id", "idempotency_key"]
        )

    _backfill_tenant_column("audit_logs", "fk_audit_logs_tenant_id")
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("target_type", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("target_id", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("sequence_number", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("prev_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("record_hash", sa.String(length=64), nullable=True))
        batch_op.create_index(batch_op.f("ix_audit_logs_action"), ["action"], unique=False)
        batch_op.create_index(batch_op.f("ix_audit_logs_created_at"), ["created_at"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_audit_logs_record_hash"), ["record_hash"], unique=False
        )
        batch_op.create_index(
            "ix_audit_logs_tenant_seq", ["tenant_id", "sequence_number"], unique=False
        )

    _backfill_tenant_column("cases", "fk_cases_tenant_id")
    with op.batch_alter_table("cases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_cases_case_reference"))
        batch_op.create_index(batch_op.f("ix_cases_case_reference"), ["case_reference"], unique=False)
        batch_op.create_index(batch_op.f("ix_cases_category"), ["category"], unique=False)
        batch_op.create_index(batch_op.f("ix_cases_created_at"), ["created_at"], unique=False)
        batch_op.create_index(
            "ix_cases_tenant_priority_status", ["tenant_id", "priority", "status"], unique=False
        )
        batch_op.create_unique_constraint(
            "uq_cases_tenant_case_reference", ["tenant_id", "case_reference"]
        )

    _backfill_tenant_column("complaint_messages", "fk_complaint_messages_tenant_id")
    with op.batch_alter_table("complaint_messages", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_complaint_channel_external_id"), type_="unique")
        batch_op.create_unique_constraint(
            "uq_complaint_channel_external_id",
            ["tenant_id", "channel", "external_message_id"],
        )

    _backfill_tenant_column("customer_identities", "fk_customer_identities_tenant_id")
    with op.batch_alter_table("customer_identities", schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f("uq_customer_identity_channel_ext"), type_="unique")
        batch_op.create_unique_constraint(
            "uq_customer_identity_channel_ext",
            ["tenant_id", "channel", "external_identifier"],
        )

    _backfill_tenant_column("customers", "fk_customers_tenant_id")
    _backfill_tenant_column("risk_assessments", "fk_risk_assessments_tenant_id")


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("risk_assessments", schema=None) as batch_op:
        batch_op.drop_constraint("fk_risk_assessments_tenant_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_risk_assessments_tenant_id"))
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("customers", schema=None) as batch_op:
        batch_op.drop_constraint("fk_customers_tenant_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_customers_tenant_id"))
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("customer_identities", schema=None) as batch_op:
        batch_op.drop_constraint("fk_customer_identities_tenant_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_customer_identities_tenant_id"))
        batch_op.drop_constraint("uq_customer_identity_channel_ext", type_="unique")
        batch_op.create_unique_constraint(
            batch_op.f("uq_customer_identity_channel_ext"), ["channel", "external_identifier"]
        )
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("complaint_messages", schema=None) as batch_op:
        batch_op.drop_constraint("fk_complaint_messages_tenant_id", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_complaint_messages_tenant_id"))
        batch_op.drop_constraint("uq_complaint_channel_external_id", type_="unique")
        batch_op.create_unique_constraint(
            batch_op.f("uq_complaint_channel_external_id"), ["channel", "external_message_id"]
        )
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("cases", schema=None) as batch_op:
        batch_op.drop_constraint("fk_cases_tenant_id", type_="foreignkey")
        batch_op.drop_constraint("uq_cases_tenant_case_reference", type_="unique")
        batch_op.drop_index("ix_cases_tenant_priority_status")
        batch_op.drop_index(batch_op.f("ix_cases_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_cases_created_at"))
        batch_op.drop_index(batch_op.f("ix_cases_category"))
        batch_op.drop_index(batch_op.f("ix_cases_case_reference"))
        batch_op.create_index(batch_op.f("ix_cases_case_reference"), ["case_reference"], unique=True)
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.drop_constraint("fk_audit_logs_tenant_id", type_="foreignkey")
        batch_op.drop_index("ix_audit_logs_tenant_seq")
        batch_op.drop_index(batch_op.f("ix_audit_logs_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_record_hash"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_created_at"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_action"))
        batch_op.drop_column("record_hash")
        batch_op.drop_column("prev_hash")
        batch_op.drop_column("sequence_number")
        batch_op.drop_column("target_id")
        batch_op.drop_column("target_type")
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("approvals", schema=None) as batch_op:
        batch_op.drop_constraint("fk_approvals_tenant_id", type_="foreignkey")
        batch_op.drop_constraint("uq_approvals_tenant_idempotency", type_="unique")
        batch_op.drop_index(batch_op.f("ix_approvals_tenant_id"))
        batch_op.drop_column("idempotency_key")
        batch_op.drop_column("tenant_id")

    with op.batch_alter_table("external_action_executions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_external_action_executions_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_external_action_executions_status"))
        batch_op.drop_index(batch_op.f("ix_external_action_executions_case_id"))
        batch_op.drop_index(batch_op.f("ix_external_action_executions_approval_id"))

    op.drop_table("external_action_executions")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_users_tenant_id"))

    op.drop_table("users")
    with op.batch_alter_table("tenants", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_tenants_slug"))

    op.drop_table("tenants")
