"""area_summaries: AI summary of the reports in one province / district (safety page)

Revision ID: 0030_area_summaries
Revises: 0029_satellite_searches
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0030_area_summaries"
down_revision = "0029_satellite_searches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "area_summaries",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("area_id", sa.Integer(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("content", postgresql.JSONB()),
        sa.Column("evidence", postgresql.JSONB()),
        sa.Column("evidence_hash", sa.String(64)),
        sa.Column("model_version", sa.String(120)),
        sa.Column("prompt_version", sa.String(40)),
        sa.Column("error", sa.String(60)),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["area_id"],
            ["geo_admin_areas.id"],
            name=op.f("fk_area_summaries_area_id_geo_admin_areas"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_area_summaries_requested_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_area_summaries")),
    )
    op.create_index("ix_area_summaries_area", "area_summaries", ["area_id", "days", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_area_summaries_area", table_name="area_summaries")
    op.drop_table("area_summaries")
