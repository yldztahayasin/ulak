"""raw_documents.relevance_score / relevance_version: semantic filter before the LLM

Revision ID: 0020_relevance_filter
Revises: 0019_queue_priority
"""

import sqlalchemy as sa
from alembic import op

revision = "0020_relevance_filter"
down_revision = "0019_queue_priority"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("raw_documents", sa.Column("relevance_score", sa.Float()))
    op.add_column("raw_documents", sa.Column("relevance_version", sa.String(20)))


def downgrade() -> None:
    op.drop_column("raw_documents", "relevance_version")
    op.drop_column("raw_documents", "relevance_score")
