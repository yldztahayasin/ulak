"""events.hidden_at / hidden_reason: irrelevant events are hidden, not deleted

Revision ID: 0021_hidden_events
Revises: 0020_relevance_filter
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_hidden_events"
down_revision = "0020_relevance_filter"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("hidden_at", sa.DateTime(timezone=True)))
    op.add_column("events", sa.Column("hidden_reason", sa.String(200)))


def downgrade() -> None:
    op.drop_column("events", "hidden_reason")
    op.drop_column("events", "hidden_at")
