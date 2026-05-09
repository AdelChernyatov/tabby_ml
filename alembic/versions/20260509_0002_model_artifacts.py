"""add model artifacts

Revision ID: 20260509_0002
Revises: 20260509_0001
Create Date: 2026-05-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260509_0002"
down_revision: str | None = "20260509_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_artifacts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("training_job_id", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(length=1024), nullable=False),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=False),
        sa.Column("artifact_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["training_job_id"], ["training_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("training_job_id", "artifact_type", name="uq_model_artifacts_job_type"),
    )
    op.create_index(op.f("ix_model_artifacts_id"), "model_artifacts", ["id"], unique=False)
    op.create_index(op.f("ix_model_artifacts_user_id"), "model_artifacts", ["user_id"], unique=False)
    op.create_index(op.f("ix_model_artifacts_training_job_id"), "model_artifacts", ["training_job_id"], unique=False)
    op.create_index(op.f("ix_model_artifacts_object_key"), "model_artifacts", ["object_key"], unique=True)
    op.create_index(op.f("ix_model_artifacts_artifact_type"), "model_artifacts", ["artifact_type"], unique=False)
    op.create_index(op.f("ix_model_artifacts_status"), "model_artifacts", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_model_artifacts_status"), table_name="model_artifacts")
    op.drop_index(op.f("ix_model_artifacts_artifact_type"), table_name="model_artifacts")
    op.drop_index(op.f("ix_model_artifacts_object_key"), table_name="model_artifacts")
    op.drop_index(op.f("ix_model_artifacts_training_job_id"), table_name="model_artifacts")
    op.drop_index(op.f("ix_model_artifacts_user_id"), table_name="model_artifacts")
    op.drop_index(op.f("ix_model_artifacts_id"), table_name="model_artifacts")
    op.drop_table("model_artifacts")
