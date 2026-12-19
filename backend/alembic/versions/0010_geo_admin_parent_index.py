"""geo_admin_areas.parent_id index (self-referencing FK: deleting areas scanned the whole table per row)

Revision ID: 0010_geo_admin_parent_index
Revises: 0009_geocoding
"""

from alembic import op

revision = "0010_geo_admin_parent_index"
down_revision = "0009_geocoding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_geo_admin_areas_parent_id", "geo_admin_areas", ["parent_id"])


def downgrade() -> None:
    op.drop_index("ix_geo_admin_areas_parent_id", table_name="geo_admin_areas")
