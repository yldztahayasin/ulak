"""history_records: past ties between countries from open datasets, kept apart from news

Revision ID: 0025_history_records
Revises: 0024_relation_summary
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0025_history_records"
down_revision = "0024_relation_summary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "history_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dataset", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(80), nullable=False),
        sa.Column("country_a", sa.String(2), nullable=False),
        sa.Column("country_b", sa.String(2), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date()),
        sa.Column("subtype", sa.String(40)),
        sa.Column("certainty", sa.String(20), nullable=False),
        sa.Column("title", sa.Text()),
        sa.Column("value_usd", sa.BigInteger()),
        sa.Column("url", sa.Text()),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_history_records")),
        sa.UniqueConstraint("dataset", "external_id", "country_b", name="uq_history_records_dataset_external"),
    )
    op.create_index(op.f("ix_history_records_country_a"), "history_records", ["country_a"])
    op.create_index(op.f("ix_history_records_country_b"), "history_records", ["country_b"])


def downgrade() -> None:
    op.drop_table("history_records")
