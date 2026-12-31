"""feishu platform message uniqueness

Revision ID: 0004_feishu
Revises: 0003_capture
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision: str = "0004_feishu"
down_revision: str | None = "0003_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_source_feishu_message",
        "source_record",
        ["owner_id", "source_type", "source_connection_id", "platform_message_id"],
        unique=True,
        sqlite_where=sa.text(
            "source_type = 'FEISHU' AND platform_message_id IS NOT NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_source_feishu_message", table_name="source_record")
