"""processing_status: add insufficient_text

Revision ID: 0002_insufficient_text
Revises: 7c4ff4d65e28
Create Date: 2026-12-17
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_insufficient_text"
down_revision: str | None = "7c4ff4d65e28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = ["pending", "processing", "processed", "irrelevant", "failed", "duplicate"]
NEW = OLD + ["insufficient_text"]
TABLES = ["raw_documents", "processed_documents"]


def _swap(values: list[str]) -> None:
    allowed = ", ".join(f"'{v}'" for v in values)
    for table in TABLES:
        name = f"ck_{table}_processing_status"
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
        op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK (status IN ({allowed}))")


def upgrade() -> None:
    _swap(NEW)


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"UPDATE {table} SET status = 'pending' WHERE status = 'insufficient_text'")
    _swap(OLD)
