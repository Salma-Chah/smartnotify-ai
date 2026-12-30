"""Associate detected Gmail activities with the existing task and reminder tables."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("detected_kind", sa.String(12), nullable=True))
    op.add_column("tasks", sa.Column("detection_note", sa.String(160), nullable=True))
    op.add_column(
        "tasks",
        sa.Column("date_only", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "uq_tasks_gmail_detection",
        "tasks",
        ["user_id", "message_id", "detected_kind"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_tasks_gmail_detection", table_name="tasks")
    for name in ("date_only", "detection_note", "detected_kind"):
        op.drop_column("tasks", name)
