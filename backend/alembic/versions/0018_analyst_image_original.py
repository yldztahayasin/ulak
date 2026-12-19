"""analyst_images.original_data: the uploaded file until content screening is over (GPS read server-side)

Revision ID: 0018_analyst_image_original
Revises: 0017_media_geo_tokens
"""

import sqlalchemy as sa
from alembic import op

revision = "0018_analyst_image_original"
down_revision = "0017_media_geo_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("analyst_images", sa.Column("original_data", sa.LargeBinary()))


def downgrade() -> None:
    op.drop_column("analyst_images", "original_data")
