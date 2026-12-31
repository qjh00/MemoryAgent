"""persist knowledge suggestion input hash

Revision ID: 0016_knowledge_input_hash
Revises: 0015_knowledge_event_links
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0016_knowledge_input_hash"
down_revision = "0015_knowledge_event_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "knowledge_suggestion",
        sa.Column("input_hash", sa.String(64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("knowledge_suggestion", "input_hash")
