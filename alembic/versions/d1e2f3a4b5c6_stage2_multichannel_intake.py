"""stage2_multichannel_intake

Revision ID: d1e2f3a4b5c6
Revises: c7d8e9f0a1b2
Create Date: 2026-12-13 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import queuemind.db.base
from alembic import op
from queuemind.enums import Channel, InboundEventStatus

# revision identifiers, used by Alembic.
revision: str = "d1e2f3a4b5c6"
down_revision: str | Sequence[str] | None = "c7d8e9f0a1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create durable inbound_webhook_events table for multi-channel intake."""
    op.create_table(
        "inbound_webhook_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "channel",
            sa.Enum(Channel, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column("provider_name", sa.String(length=64), nullable=False),
        sa.Column("external_event_id", sa.String(length=255), nullable=False),
        sa.Column("conversation_id", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.Enum(InboundEventStatus, native_enum=False, length=50),
            nullable=False,
        ),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("signature_verified", sa.Boolean(), nullable=False),
        sa.Column("complaint_message_id", sa.Uuid(), nullable=True),
        sa.Column("case_id", sa.Uuid(), nullable=True),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("received_at", queuemind.db.base.UTCDateTime(), nullable=False),
        sa.Column("processed_at", queuemind.db.base.UTCDateTime(), nullable=True),
        sa.Column("created_at", queuemind.db.base.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["complaint_message_id"], ["complaint_messages.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "channel",
            "external_event_id",
            name="uq_inbound_webhook_tenant_channel_event",
        ),
    )
    op.create_index(
        op.f("ix_inbound_webhook_events_tenant_id"),
        "inbound_webhook_events",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inbound_webhook_events_channel"),
        "inbound_webhook_events",
        ["channel"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inbound_webhook_events_status"),
        "inbound_webhook_events",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inbound_webhook_events_complaint_message_id"),
        "inbound_webhook_events",
        ["complaint_message_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inbound_webhook_events_case_id"),
        "inbound_webhook_events",
        ["case_id"],
        unique=False,
    )
    op.create_index(
        "ix_inbound_webhook_tenant_status_created",
        "inbound_webhook_events",
        ["tenant_id", "status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop durable inbound_webhook_events table."""
    op.drop_index("ix_inbound_webhook_tenant_status_created", table_name="inbound_webhook_events")
    op.drop_index(
        op.f("ix_inbound_webhook_events_complaint_message_id"),
        table_name="inbound_webhook_events",
    )
    op.drop_index(op.f("ix_inbound_webhook_events_case_id"), table_name="inbound_webhook_events")
    op.drop_index(op.f("ix_inbound_webhook_events_status"), table_name="inbound_webhook_events")
    op.drop_index(op.f("ix_inbound_webhook_events_channel"), table_name="inbound_webhook_events")
    op.drop_index(op.f("ix_inbound_webhook_events_tenant_id"), table_name="inbound_webhook_events")
    op.drop_table("inbound_webhook_events")
