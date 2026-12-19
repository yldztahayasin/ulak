"""media_geo_analyses: place-name suggestions for event images (Phase 3; analyst approval required)

Revision ID: 0013_media_geo
Revises: 0012_watch_zones
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_media_geo"
down_revision = "0012_watch_zones"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "media_geo_analyses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "raw_document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_images.raw_document_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("events.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending", "done", "refused", "failed",
                name="media_geo_status", native_enum=False, create_constraint=True, length=40,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("model", sa.String(80)),
        sa.Column("prompt_version", sa.String(30)),
        sa.Column("flags", postgresql.JSONB()),
        sa.Column("refused_reason", sa.Text()),
        sa.Column("visible_text", postgresql.JSONB()),
        sa.Column("scene", sa.Text()),
        sa.Column("candidates", postgresql.JSONB()),
        sa.Column("error", sa.Text()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "decision",
            sa.Enum(
                "approved", "rejected", name="media_geo_decision", native_enum=False, create_constraint=True, length=40
            ),
        ),
        sa.Column("decided_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("approved_index", sa.SmallInteger()),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("event_locations.id", ondelete="SET NULL")),
    )
    op.create_index("ix_media_geo_analyses_event_image", "media_geo_analyses", ["event_id", "raw_document_id"])


def downgrade() -> None:
    op.drop_table("media_geo_analyses")
