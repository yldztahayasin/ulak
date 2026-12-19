"""media_geo_analyses.country_hints (OSV-5M country-level hints; never coordinates)

Revision ID: 0016_media_geo_country_hints
Revises: 0015_analyst_images
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016_media_geo_country_hints"
down_revision = "0015_analyst_images"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media_geo_analyses", sa.Column("country_hints", postgresql.JSONB()))


def downgrade() -> None:
    op.drop_column("media_geo_analyses", "country_hints")
