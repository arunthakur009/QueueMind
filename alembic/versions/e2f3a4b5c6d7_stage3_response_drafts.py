"""stage3_response_drafts

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-12-13 22:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import queuemind.db.base
from alembic import op
from queuemind.enums import (
    Channel,
    CustomerSentiment,
    DeliveryStatus,
    DraftStatus,
    ResponseType,
)

# revision identifiers, used by Alembic.
revision: str = "e2f3a4b5c6d7"
down_revision: str | Sequence[str] | None = "d1e2f3a4b5c6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create response_drafts and response_delivery_attempts tables for Stage 3."""
    op.create_table(
        "response_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(DraftStatus, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column("channel", sa.Enum(Channel, native_enum=False, length=50), nullable=False),
        sa.Column("detected_language", sa.String(length=32), nullable=True),
        sa.Column("language", sa.String(length=32), nullable=False),
        sa.Column("intent_summary", sa.Text(), nullable=False),
        sa.Column(
            "customer_sentiment",
            sa.Enum(CustomerSentiment, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column(
            "response_type",
            sa.Enum(ResponseType, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("current_text", sa.Text(), nullable=False),
        sa.Column("approved_text", sa.Text(), nullable=True),
        sa.Column("evidence_references", sa.JSON(), nullable=False),
        sa.Column("claims", sa.JSON(), nullable=False),
        sa.Column("resolution_proposal", sa.JSON(), nullable=True),
        sa.Column("policy_validation", sa.JSON(), nullable=False),
        sa.Column("missing_information", sa.JSON(), nullable=False),
        sa.Column("safety_escalation", sa.Boolean(), nullable=False),
        sa.Column("requires_human_review", sa.Boolean(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("stale", sa.Boolean(), nullable=False),
        sa.Column("stale_reason", sa.Text(), nullable=True),
        sa.Column("based_on_last_message_id", sa.Uuid(), nullable=True),
        sa.Column("based_on_last_received_at", queuemind.db.base.UTCDateTime(), nullable=True),
        sa.Column("based_on_latest_request", sa.Text(), nullable=True),
        sa.Column("approval_id", sa.Uuid(), nullable=True),
        sa.Column("model_metadata", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_by", sa.String(length=128), nullable=True),
        sa.Column("reviewed_at", queuemind.db.base.UTCDateTime(), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(), nullable=False),
        sa.Column("updated_at", queuemind.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["approval_id"], ["approvals.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", "version", name="uq_response_drafts_case_version"),
    )
    op.create_index(
        op.f("ix_response_drafts_tenant_id"), "response_drafts", ["tenant_id"], unique=False
    )
    op.create_index(
        op.f("ix_response_drafts_case_id"), "response_drafts", ["case_id"], unique=False
    )
    op.create_index(
        op.f("ix_response_drafts_status"), "response_drafts", ["status"], unique=False
    )
    op.create_index(
        op.f("ix_response_drafts_response_type"),
        "response_drafts",
        ["response_type"],
        unique=False,
    )
    op.create_index(
        op.f("ix_response_drafts_stale"), "response_drafts", ["stale"], unique=False
    )
    op.create_index(
        op.f("ix_response_drafts_approval_id"),
        "response_drafts",
        ["approval_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_response_drafts_created_at"),
        "response_drafts",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_response_drafts_tenant_case_status",
        "response_drafts",
        ["tenant_id", "case_id", "status"],
        unique=False,
    )

    op.create_table(
        "response_delivery_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.Enum(Channel, native_enum=False, length=50), nullable=False),
        sa.Column("adapter_name", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column(
            "status",
            sa.Enum(DeliveryStatus, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column("is_simulated", sa.Boolean(), nullable=False),
        sa.Column("initiated_by", sa.String(length=128), nullable=False),
        sa.Column("delivered_text", sa.Text(), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column("external_reference", sa.String(length=255), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(), nullable=False),
        sa.Column("completed_at", queuemind.db.base.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["draft_id"], ["response_drafts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_response_delivery_tenant_idempotency",
        ),
    )
    op.create_index(
        op.f("ix_response_delivery_attempts_tenant_id"),
        "response_delivery_attempts",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_response_delivery_attempts_case_id"),
        "response_delivery_attempts",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_response_delivery_attempts_draft_id"),
        "response_delivery_attempts",
        ["draft_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_response_delivery_attempts_status"),
        "response_delivery_attempts",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_response_delivery_draft_created",
        "response_delivery_attempts",
        ["draft_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Stage 3 response delivery and response draft tables."""
    op.drop_index("ix_response_delivery_draft_created", table_name="response_delivery_attempts")
    op.drop_index(
        op.f("ix_response_delivery_attempts_status"), table_name="response_delivery_attempts"
    )
    op.drop_index(
        op.f("ix_response_delivery_attempts_draft_id"), table_name="response_delivery_attempts"
    )
    op.drop_index(
        op.f("ix_response_delivery_attempts_case_id"), table_name="response_delivery_attempts"
    )
    op.drop_index(
        op.f("ix_response_delivery_attempts_tenant_id"), table_name="response_delivery_attempts"
    )
    op.drop_table("response_delivery_attempts")

    op.drop_index("ix_response_drafts_tenant_case_status", table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_created_at"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_approval_id"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_stale"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_response_type"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_status"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_case_id"), table_name="response_drafts")
    op.drop_index(op.f("ix_response_drafts_tenant_id"), table_name="response_drafts")
    op.drop_table("response_drafts")
