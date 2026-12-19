"""document_images.exif: EXIF summary (capture time, camera, software, has_gps; never coordinates)

Revision ID: 0014_image_exif
Revises: 0013_media_geo
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_image_exif"
down_revision = "0013_media_geo"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_images", sa.Column("exif", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("document_images", "exif")
