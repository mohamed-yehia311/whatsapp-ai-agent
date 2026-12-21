"""businesses.wa_phone_number_id -> wa_session (WhatsApp through WAHA)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("businesses", "wa_phone_number_id", new_column_name="wa_session")
    op.execute(
        "ALTER TABLE businesses RENAME CONSTRAINT "
        "uq_businesses_wa_phone_number_id TO uq_businesses_wa_session"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE businesses RENAME CONSTRAINT "
        "uq_businesses_wa_session TO uq_businesses_wa_phone_number_id"
    )
    op.alter_column("businesses", "wa_session", new_column_name="wa_phone_number_id")
