"""core tables: businesses, customers, conversations, messages

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "businesses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("wa_phone_number_id", sa.String(64), nullable=True),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="Africa/Cairo"),
        sa.Column("settings", postgresql.JSONB(), nullable=False, server_default="{}"),
        _ts("created_at"),
        sa.UniqueConstraint("wa_phone_number_id", name="uq_businesses_wa_phone_number_id"),
    )
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "business_id",
            sa.Integer(),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wa_id", sa.String(32), nullable=False),
        sa.Column("name", sa.String(200), nullable=True),
        _ts("created_at"),
        sa.UniqueConstraint("business_id", "wa_id", name="uq_customers_business_wa"),
    )
    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "business_id",
            sa.Integer(),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Integer(),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(16), nullable=False, server_default="bot"),
        sa.Column("handoff_reason", sa.Text(), nullable=True),
        sa.Column("tokens_used", sa.Integer(), nullable=False, server_default="0"),
        _ts("last_message_at"),
        _ts("created_at"),
        sa.CheckConstraint("status IN ('bot', 'human', 'closed')", name="ck_conversations_status"),
    )
    op.create_index(
        "ix_conversations_business_last", "conversations", ["business_id", "last_message_at"]
    )
    op.create_index("ix_conversations_customer", "conversations", ["customer_id"])
    # At most one open (bot/human) conversation per customer.
    op.create_index(
        "uq_conversations_open_per_customer",
        "conversations",
        ["customer_id"],
        unique=True,
        postgresql_where=sa.text("status <> 'closed'"),
    )
    op.create_table(
        "messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Integer(),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("wa_message_id", sa.String(128), nullable=True),
        sa.Column("direction", sa.String(3), nullable=False),
        sa.Column("sender", sa.String(16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("delivery_status", sa.String(32), nullable=True),
        _ts("created_at"),
        sa.UniqueConstraint("wa_message_id", name="uq_messages_wa_message_id"),
        sa.CheckConstraint("direction IN ('in', 'out')", name="ck_messages_direction"),
        sa.CheckConstraint(
            "sender IN ('customer', 'bot', 'human', 'system')", name="ck_messages_sender"
        ),
    )
    op.create_index(
        "ix_messages_conversation_created", "messages", ["conversation_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("customers")
    op.drop_table("businesses")
