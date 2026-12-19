"""document_relations.summary_tr: one Turkish sentence per act

Revision ID: 0024_relation_summary
Revises: 0023_document_relations
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_relation_summary"
down_revision = "0023_document_relations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_relations", sa.Column("summary_tr", sa.Text()))


def downgrade() -> None:
    op.drop_column("document_relations", "summary_tr")
