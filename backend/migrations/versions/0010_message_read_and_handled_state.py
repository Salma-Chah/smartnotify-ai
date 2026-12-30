"""Add read_at and handled_at states to messages (existing messages default to unread/unhandled)."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing messages stay NULL (unread and unhandled) so nothing is silently hidden.
    op.add_column("messages", sa.Column("read_at", sa.DateTime(), nullable=True))
    op.add_column("messages", sa.Column("handled_at", sa.DateTime(), nullable=True))
    op.create_index(
        "ix_messages_owner_read", "messages", ["user_id", "read_at"]
    )
    op.create_index(
        "ix_messages_owner_handled", "messages", ["user_id", "handled_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_messages_owner_handled", table_name="messages")
    op.drop_index("ix_messages_owner_read", table_name="messages")
    op.drop_column("messages", "handled_at")
    op.drop_column("messages", "read_at")
