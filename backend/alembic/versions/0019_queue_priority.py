"""raw_documents.priority_facts / priority_score: country-based order of the AI queue

Revision ID: 0019_queue_priority
Revises: 0018_analyst_image_original
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0019_queue_priority"
down_revision = "0018_analyst_image_original"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("raw_documents", sa.Column("priority_facts", postgresql.JSONB()))
    op.add_column("raw_documents", sa.Column("priority_score", sa.Float()))


def downgrade() -> None:
    op.drop_column("raw_documents", "priority_score")
    op.drop_column("raw_documents", "priority_facts")
