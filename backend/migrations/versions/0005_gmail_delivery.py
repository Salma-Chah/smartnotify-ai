"""Store Gmail sending consent and the provider's delivery receipt."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "gmail_sync_states", sa.Column("send_oauth_ciphertext", sa.LargeBinary())
    )
    op.add_column("send_requests", sa.Column("remote_message_id", sa.String(200)))


def downgrade() -> None:
    op.drop_column("send_requests", "remote_message_id")
    op.drop_column("gmail_sync_states", "send_oauth_ciphertext")
