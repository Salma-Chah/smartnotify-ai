"""Track manual priorities and classification details."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "priority_manual", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.execute(
        """UPDATE messages SET priority_manual = TRUE WHERE EXISTS (
            SELECT 1 FROM audit_events WHERE audit_events.user_id = messages.user_id
            AND audit_events.resource_id = messages.id AND audit_events.action = 'message.priority'
        )"""
    )
    for name, limit in (
        ("urgency", 10),
        ("action_type", 12),
        ("reason", 160),
        ("language", 8),
    ):
        op.add_column(
            "classifications", sa.Column(name, sa.String(limit), nullable=True)
        )


def downgrade() -> None:
    for name in ("language", "reason", "action_type", "urgency"):
        op.drop_column("classifications", name)
    op.drop_column("messages", "priority_manual")
