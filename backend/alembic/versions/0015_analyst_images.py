"""analyst_images + media_geo_analyses.analyst_image_id (analyst-uploaded images for place suggestions)

Revision ID: 0015_analyst_images
Revises: 0014_image_exif
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015_analyst_images"
down_revision = "0014_image_exif"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analyst_images",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("filename", sa.String(200)),
        sa.Column("note", sa.Text()),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("original_sha256", sa.String(64), nullable=False),
        sa.Column("exif", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_analyst_images_event_id", "analyst_images", ["event_id"])
    op.alter_column("media_geo_analyses", "raw_document_id", nullable=True)
    op.add_column(
        "media_geo_analyses",
        sa.Column(
            "analyst_image_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analyst_images.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.create_index("ix_media_geo_analyses_analyst_image_id", "media_geo_analyses", ["analyst_image_id"])
    op.create_check_constraint(
        "ck_media_geo_analyses_one_image", "media_geo_analyses", "num_nonnulls(raw_document_id, analyst_image_id) = 1"
    )


def downgrade() -> None:
    op.drop_constraint("ck_media_geo_analyses_one_image", "media_geo_analyses", type_="check")
    op.drop_index("ix_media_geo_analyses_analyst_image_id", "media_geo_analyses")
    op.drop_column("media_geo_analyses", "analyst_image_id")
    op.alter_column("media_geo_analyses", "raw_document_id", nullable=False)
    op.drop_index("ix_analyst_images_event_id", "analyst_images")
    op.drop_table("analyst_images")
