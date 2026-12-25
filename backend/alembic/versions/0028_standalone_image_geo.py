"""analyst_images / media_geo_analyses: event_id optional (images located on their own page, not yet on an event)

Revision ID: 0028_standalone_image_geo
Revises: 0027_country_assessments
"""

import sqlalchemy as sa
from alembic import op

revision = "0028_standalone_image_geo"
down_revision = "0027_country_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("analyst_images", "event_id", nullable=True)
    op.alter_column("media_geo_analyses", "event_id", nullable=True)
    op.create_check_constraint(
        "ck_media_geo_analyses_news_image_has_event",
        "media_geo_analyses",
        "raw_document_id IS NULL OR event_id IS NOT NULL",
    )


def downgrade() -> None:
    # images without an event cannot exist in the old schema (they are temporary: deleted after 7 days anyway)
    op.drop_constraint("ck_media_geo_analyses_news_image_has_event", "media_geo_analyses", type_="check")
    op.execute(sa.text("DELETE FROM media_geo_analyses WHERE event_id IS NULL"))
    op.execute(sa.text("DELETE FROM analyst_images WHERE event_id IS NULL"))
    op.alter_column("media_geo_analyses", "event_id", nullable=False)
    op.alter_column("analyst_images", "event_id", nullable=False)
