"""document_relations.act_year: year of an earlier act that an uploaded document tells about

Revision ID: 0026_document_acts
Revises: 0025_history_records
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_document_acts"
down_revision = "0025_history_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_relations", sa.Column("act_year", sa.Integer()))


def downgrade() -> None:
    op.drop_column("document_relations", "act_year")
