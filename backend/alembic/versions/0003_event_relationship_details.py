"""event_relationships.details + created_by length (Phase 5 matching/review)

Revision ID: 0003_relationship_details
Revises: 0002_insufficient_text
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_relationship_details"
down_revision = "0002_insufficient_text"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("event_relationships", sa.Column("details", postgresql.JSONB(), nullable=True))
    op.alter_column("event_relationships", "created_by", type_=sa.String(80), existing_type=sa.String(40))
    op.create_index(
        "ix_event_relationships_relationship_type", "event_relationships", ["relationship_type"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_event_relationships_relationship_type", table_name="event_relationships")
    op.alter_column("event_relationships", "created_by", type_=sa.String(40), existing_type=sa.String(80))
    op.drop_column("event_relationships", "details")
