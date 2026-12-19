"""events.title_tr_version / title_tr_previous: separate title translation, replaced titles are kept

Revision ID: 0022_event_titles
Revises: 0021_hidden_events
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_event_titles"
down_revision = "0021_hidden_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("title_tr_version", sa.String(120)))
    op.add_column("events", sa.Column("title_tr_previous", sa.Text()))


def downgrade() -> None:
    op.drop_column("events", "title_tr_previous")
    op.drop_column("events", "title_tr_version")
