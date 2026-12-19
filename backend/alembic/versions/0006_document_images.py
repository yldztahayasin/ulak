"""document_images: lead image of fetched articles (re-encoded, served same-origin)

Revision ID: 0006_document_images
Revises: 0005_report_schedules
"""

import sqlalchemy as sa

from alembic import op

revision = "0006_document_images"
down_revision = "0005_report_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_images",
        sa.Column("raw_document_id", sa.UUID(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending", "ok", "failed", "blocked", "rejected",
                name="image_status", native_enum=False, create_constraint=True, length=40,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("mime", sa.String(length=40), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("data", sa.LargeBinary(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["raw_document_id"],
            ["raw_documents.id"],
            name=op.f("fk_document_images_raw_document_id_raw_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("raw_document_id", name=op.f("pk_document_images")),
    )
    op.create_index(op.f("ix_document_images_status"), "document_images", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_document_images_status"), table_name="document_images")
    op.drop_table("document_images")
