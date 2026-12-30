"""Add reminder stable IDs, versioning, sync states, and persistent cloud outbox."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reminders", sa.Column("stable_id", sa.String(64)))
    op.add_column(
        "reminders",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("reminders", sa.Column("delivery_key", sa.String(128)))
    op.add_column(
        "reminders",
        sa.Column(
            "sync_state", sa.String(24), nullable=False, server_default="local_only"
        ),
    )
    op.add_column(
        "reminders",
        sa.Column("synced_version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("reminders", sa.Column("cloud_state", sa.String(24)))
    op.add_column("reminders", sa.Column("sync_updated_at", sa.DateTime()))
    op.create_index(
        "ix_reminders_owner_stable", "reminders", ["user_id", "stable_id"]
    )

    op.create_table(
        "reminder_sync_outbox",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("task_id", sa.String(32), nullable=False),
        sa.Column("reminder_id", sa.String(32)),
        sa.Column("stable_id", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(16), nullable=False),
        sa.Column("payload_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_retry_at", sa.DateTime()),
        sa.Column("acked_at", sa.DateTime()),
        sa.Column("last_error", sa.String(200)),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id", "task_id"], ["tasks.user_id", "tasks.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("user_id", "stable_id", "version"),
        sa.CheckConstraint("version >= 1", name="version"),
        sa.CheckConstraint(
            "operation IN ('upsert', 'cancel', 'dismiss')", name="operation"
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'in_flight', 'acked', 'failed', 'unknown', 'superseded')",
            name="state",
        ),
        sa.CheckConstraint("attempts >= 0", name="attempts"),
    )
    op.create_index(
        "ix_reminder_sync_outbox_owner_state",
        "reminder_sync_outbox",
        ["user_id", "state", "next_retry_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_reminder_sync_outbox_owner_state", table_name="reminder_sync_outbox"
    )
    op.drop_table("reminder_sync_outbox")
    op.drop_index("ix_reminders_owner_stable", table_name="reminders")
    for field in (
        "sync_updated_at",
        "cloud_state",
        "synced_version",
        "sync_state",
        "delivery_key",
        "version",
        "stable_id",
    ):
        op.drop_column("reminders", field)
