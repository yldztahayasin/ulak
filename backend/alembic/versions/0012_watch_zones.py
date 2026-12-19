"""watch_zones + watch_zone_hits (Phase 2 safety: user areas of interest -> in-app notifications)

Revision ID: 0012_watch_zones
Revises: 0011_geo_admin_area_names
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_watch_zones"
down_revision = "0011_geo_admin_area_names"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "watch_zones",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("area_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="CASCADE")),
        sa.Column("place_id", sa.Integer(), sa.ForeignKey("geo_places.geonameid", ondelete="CASCADE")),
        sa.Column("radius_km", sa.SmallInteger()),
        sa.Column("category_slugs", postgresql.JSONB()),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "(area_id IS NOT NULL AND place_id IS NULL AND radius_km IS NULL) OR "
            "(area_id IS NULL AND place_id IS NOT NULL AND radius_km BETWEEN 1 AND 200)",
            name=op.f("ck_watch_zones_kind"),
        ),
    )
    op.create_index("ix_watch_zones_user_id", "watch_zones", ["user_id"])
    op.create_table(
        "watch_zone_hits",
        sa.Column(
            "zone_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("watch_zones.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("events.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_watch_zone_hits_event_id", "watch_zone_hits", ["event_id"])
    # prefix search for the trip check / zone picker ("ank" -> Ankara)
    for table, name in (
        ("geo_place_names", "ix_geo_place_names_prefix"),
        ("geo_admin_areas", "ix_geo_admin_areas_name_prefix"),
        ("geo_admin_area_names", "ix_geo_admin_area_names_prefix"),
    ):
        op.create_index(name, table, ["name_norm"], postgresql_ops={"name_norm": "varchar_pattern_ops"})


def downgrade() -> None:
    op.drop_index("ix_geo_admin_area_names_prefix", table_name="geo_admin_area_names")
    op.drop_index("ix_geo_admin_areas_name_prefix", table_name="geo_admin_areas")
    op.drop_index("ix_geo_place_names_prefix", table_name="geo_place_names")
    op.drop_table("watch_zone_hits")
    op.drop_table("watch_zones")
