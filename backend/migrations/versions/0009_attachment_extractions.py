"""Add encrypted attachment storage and multimodal extraction results."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attachments", sa.Column("blob_ciphertext", sa.LargeBinary()))
    op.add_column("attachments", sa.Column("content_sha256", sa.String(64)))
    op.create_index(
        "uq_attachments_user_id", "attachments", ["user_id", "id"], unique=True
    )

    op.create_table(
        "attachment_extractions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("attachment_id", sa.String(32), nullable=False),
        sa.Column("message_id", sa.String(32), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("extractor_version", sa.String(32), nullable=False),
        sa.Column("modality", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("extracted_ciphertext", sa.LargeBinary()),
        sa.Column("confidence", sa.Float()),
        sa.Column("page_count", sa.Integer()),
        sa.Column("duration_seconds", sa.Float()),
        sa.Column("error_code", sa.String(160)),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id", "attachment_id"],
            ["attachments.user_id", "attachments.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "message_id"],
            ["messages.user_id", "messages.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "user_id", "attachment_id", "content_sha256", "extractor_version"
        ),
        sa.CheckConstraint(
            "modality IN ('pdf', 'image', 'audio', 'text')", name="modality"
        ),
        sa.CheckConstraint(
            "state IN ('pending', 'processing', 'extracted', 'partial', 'missing', 'failed', 'unsupported')",
            name="state",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence",
        ),
    )
    op.create_index(
        "ix_attachment_extractions_owner_message",
        "attachment_extractions",
        ["user_id", "message_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_attachment_extractions_owner_message",
        table_name="attachment_extractions",
    )
    op.drop_table("attachment_extractions")
    op.drop_index("uq_attachments_user_id", table_name="attachments")
    op.drop_column("attachments", "content_sha256")
    op.drop_column("attachments", "blob_ciphertext")
