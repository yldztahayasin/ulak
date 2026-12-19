"""document_relations: acts between states per report, with the proving quote

Revision ID: 0023_document_relations
Revises: 0022_event_titles
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0023_document_relations"
down_revision = "0022_event_titles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processed_documents", sa.Column("relations_version", sa.String(40)))
    op.create_table(
        "document_relations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("processed_document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("actor_a", sa.String(8), nullable=False),
        sa.Column("actor_b", sa.String(8), nullable=False),
        sa.Column("relation_type", sa.String(40), nullable=False),
        sa.Column("stage", sa.String(40), nullable=False),
        sa.Column("basis", sa.String(20), nullable=False),
        sa.Column("claimed_by", sa.String(200)),
        sa.Column("system", sa.String(200)),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("span_start", sa.Integer(), nullable=False),
        sa.Column("span_end", sa.Integer(), nullable=False),
        sa.Column("model_version", sa.String(120)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["processed_document_id"],
            ["processed_documents.id"],
            name=op.f("fk_document_relations_processed_document_id_processed_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_relations")),
        sa.UniqueConstraint("processed_document_id", "position", name="uq_document_relations_doc_position"),
    )
    op.create_index(op.f("ix_document_relations_actor_a"), "document_relations", ["actor_a"])
    op.create_index(op.f("ix_document_relations_actor_b"), "document_relations", ["actor_b"])


def downgrade() -> None:
    op.drop_table("document_relations")
    op.drop_column("processed_documents", "relations_version")
