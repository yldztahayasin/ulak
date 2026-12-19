"""country_assessments: AI assessments of how two countries may act, with the evidence they rest on

Revision ID: 0027_country_assessments
Revises: 0026_document_acts
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0027_country_assessments"
down_revision = "0026_document_acts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "country_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("country_a", sa.String(2), nullable=False),
        sa.Column("country_b", sa.String(2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("content", postgresql.JSONB()),
        sa.Column("evidence", postgresql.JSONB()),
        sa.Column("evidence_hash", sa.String(64)),
        sa.Column("confidence", sa.String(10)),
        sa.Column("model_version", sa.String(120)),
        sa.Column("prompt_version", sa.String(40)),
        sa.Column("error", sa.String(60)),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("review", sa.String(20)),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True)),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_country_assessments_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"], ["users.id"], name=op.f("fk_country_assessments_reviewed_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_country_assessments")),
    )
    op.create_index("ix_country_assessments_pair", "country_assessments", ["country_a", "country_b", "created_at"])


def downgrade() -> None:
    op.drop_table("country_assessments")
