"""Persist background Gmail reminder delivery for safe restarts."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reminders", sa.Column("mobile_state", sa.String(16)))
    op.add_column("reminders", sa.Column("mobile_updated_at", sa.DateTime()))
    op.add_column("reminders", sa.Column("mobile_message_id", sa.String(200)))


def downgrade() -> None:
    for field in ("mobile_message_id", "mobile_updated_at", "mobile_state"):
        op.drop_column("reminders", field)
