"""document_videos: reports that carry a video (metadata + external link only)

Revision ID: 0007_document_videos
Revises: 0006_document_images
"""

import sqlalchemy as sa

from alembic import op

revision = "0007_document_videos"
down_revision = "0006_document_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_videos",
        sa.Column("raw_document_id", sa.UUID(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=True),
        sa.Column(
            "detected_by",
            sa.Enum(
                "media_content", "enclosure", "media_player", "embed", "og_video", "url_path", "api",
                name="video_detection", native_enum=False, create_constraint=True, length=40,
            ),
            nullable=False,
        ),
        sa.Column("mime", sa.String(length=60), nullable=True),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("external_id", sa.String(length=120), nullable=True),
        sa.Column("license", sa.String(length=80), nullable=True),
        sa.Column("credit", sa.String(length=200), nullable=True),
        sa.Column(
            "status",
            sa.Enum("active", "removed", name="video_status", native_enum=False, create_constraint=True, length=40),
            server_default="active",
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["raw_document_id"],
            ["raw_documents.id"],
            name=op.f("fk_document_videos_raw_document_id_raw_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("raw_document_id", name=op.f("pk_document_videos")),
    )
    op.create_index(op.f("ix_document_videos_status"), "document_videos", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_document_videos_status"), table_name="document_videos")
    op.drop_table("document_videos")
