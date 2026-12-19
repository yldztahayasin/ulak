"""geo_admin_area_names: other names of provinces / districts (from GeoNames admin names)

Revision ID: 0011_geo_admin_area_names
Revises: 0010_geo_admin_parent_index
"""

import sqlalchemy as sa
from alembic import op

revision = "0011_geo_admin_area_names"
down_revision = "0010_geo_admin_parent_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "geo_admin_area_names",
        sa.Column("name_norm", sa.String(200), primary_key=True),
        sa.Column(
            "area_id", sa.Integer(), sa.ForeignKey("geo_admin_areas.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("ix_geo_admin_area_names_area_id", "geo_admin_area_names", ["area_id"])


def downgrade() -> None:
    op.drop_table("geo_admin_area_names")
