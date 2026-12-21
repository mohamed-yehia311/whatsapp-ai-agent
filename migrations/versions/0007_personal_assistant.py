"""one person instead of many businesses; drop booking and admin tables

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("appointments", "services", "admin_users"):
        op.drop_table(table)
    # The old knowledge base described a business; load_profile fills it again.
    op.execute("DELETE FROM kb_documents")
    # Dropping the column also drops the constraints and indexes that use it.
    for table in ("customers", "conversations", "kb_documents", "kb_chunks"):
        op.drop_column(table, "business_id")
    op.drop_table("businesses")
    op.create_unique_constraint("uq_customers_wa_id", "customers", ["wa_id"])
    # Old chats must not leak into the new assistant's context: everybody starts fresh.
    op.drop_constraint("ck_conversations_status", "conversations", type_="check")
    op.execute("UPDATE conversations SET status = 'closed'")
    op.execute("ALTER TABLE conversations ADD CONSTRAINT ck_conversations_status "
               "CHECK (status IN ('bot', 'closed'))")
    op.drop_column("conversations", "handoff_reason")


def downgrade() -> None:
    raise NotImplementedError("0007 deletes data: restore a backup instead")
