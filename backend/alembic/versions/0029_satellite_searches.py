"""satellite_searches: where on the map is an uploaded satellite / aerial image

Revision ID: 0029_satellite_searches
Revises: 0028_standalone_image_geo
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0029_satellite_searches"
down_revision = "0028_standalone_image_geo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "satellite_searches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("analyst_image_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(10), server_default="pending", nullable=False),
        sa.Column("place", sa.String(200)),
        sa.Column("lat", sa.Float()),
        sa.Column("lon", sa.Float()),
        sa.Column("radius_km", sa.Float()),
        sa.Column("scene", sa.String(80)),
        sa.Column("scene_date", sa.Date()),
        sa.Column("matches", postgresql.JSONB()),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["analyst_image_id"],
            ["analyst_images.id"],
            name="fk_satellite_searches_analyst_image_id_analyst_images",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("status IN ('pending', 'done', 'failed')", name="ck_satellite_searches_status"),
        sa.CheckConstraint("num_nonnulls(lat, lon, radius_km) IN (0, 3)", name="ck_satellite_searches_region"),
    )
    op.create_index("ix_satellite_searches_analyst_image_id", "satellite_searches", ["analyst_image_id"])


def downgrade() -> None:
    op.drop_table("satellite_searches")
