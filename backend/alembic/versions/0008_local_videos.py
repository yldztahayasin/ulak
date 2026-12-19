"""document_videos: local copies of public-domain (DVIDS) videos

Revision ID: 0008_local_videos
Revises: 0007_document_videos
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_local_videos"
down_revision = "0007_document_videos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_videos",
        sa.Column(
            "local_status",
            sa.Enum(
                "pending", "ok", "failed", "rejected", "evicted", "removed",
                name="local_video_status", native_enum=False, create_constraint=True, length=40,
            ),
            nullable=True,
        ),
    )
    op.add_column("document_videos", sa.Column("local_size", sa.BigInteger(), nullable=True))
    op.add_column("document_videos", sa.Column("local_sha256", sa.String(length=64), nullable=True))
    op.add_column("document_videos", sa.Column("local_width", sa.Integer(), nullable=True))
    op.add_column("document_videos", sa.Column("local_height", sa.Integer(), nullable=True))
    op.add_column("document_videos", sa.Column("local_attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("document_videos", sa.Column("local_error", sa.Text(), nullable=True))
    op.add_column("document_videos", sa.Column("local_fetched_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_document_videos_local_status"), "document_videos", ["local_status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_document_videos_local_status"), table_name="document_videos")
    for col in (
        "local_fetched_at", "local_error", "local_attempts", "local_height", "local_width", "local_sha256",
        "local_size", "local_status",
    ):
        op.drop_column("document_videos", col)
