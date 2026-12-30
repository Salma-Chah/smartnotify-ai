"""Add ml_prediction_logs table for SQLite prediction tracking and delayed ground-truth evaluation."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ml_prediction_logs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("language", sa.String(16), nullable=True),
        sa.Column("model_name", sa.String(80), nullable=False),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("predicted_priority", sa.String(8), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("urgency", sa.String(16), nullable=False),
        sa.Column("action_type", sa.String(16), nullable=False),
        sa.Column("text_length", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("actual_priority", sa.String(8), nullable=True),
        sa.Column("feedback_at", sa.DateTime(), nullable=True),
        sa.Column(
            "is_drift_sample", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.CheckConstraint(
            "predicted_priority IN ('P1', 'P2', 'P3', 'review')",
            name="ck_ml_prediction_logs_predicted_priority",
        ),
        sa.CheckConstraint(
            "actual_priority IS NULL OR actual_priority IN ('P1', 'P2', 'P3', 'review')",
            name="ck_ml_prediction_logs_actual_priority",
        ),
        sa.CheckConstraint(
            "confidence BETWEEN 0 AND 1",
            name="ck_ml_prediction_logs_confidence",
        ),
    )
    op.create_index(
        "ix_ml_prediction_logs_created", "ml_prediction_logs", ["created_at"]
    )
    op.create_index(
        "ix_ml_prediction_logs_model",
        "ml_prediction_logs",
        ["model_name", "model_version"],
    )


def downgrade() -> None:
    op.drop_index("ix_ml_prediction_logs_model", table_name="ml_prediction_logs")
    op.drop_index("ix_ml_prediction_logs_created", table_name="ml_prediction_logs")
    op.drop_table("ml_prediction_logs")
