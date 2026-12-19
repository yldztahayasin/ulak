"""media_geo_analyses.input_tokens / output_tokens (token usage on the admin capacity panel)

Revision ID: 0017_media_geo_tokens
Revises: 0016_media_geo_country_hints
"""

import sqlalchemy as sa
from alembic import op

revision = "0017_media_geo_tokens"
down_revision = "0016_media_geo_country_hints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media_geo_analyses", sa.Column("input_tokens", sa.Integer()))
    op.add_column("media_geo_analyses", sa.Column("output_tokens", sa.Integer()))


def downgrade() -> None:
    op.drop_column("media_geo_analyses", "output_tokens")
    op.drop_column("media_geo_analyses", "input_tokens")
