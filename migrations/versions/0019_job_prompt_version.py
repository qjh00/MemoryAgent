"""analysis_job.prompt_version — 任务创建时固定 Prompt 版本

Revision ID: 0019_job_prompt_version
Revises: 0018_call_settlement
"""
from __future__ import annotations

from collections.abc import Sequence

import alembic.op as op
import sqlalchemy as sa

revision = "0019_job_prompt_version"
down_revision = "0018_call_settlement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """加 analysis_job.prompt_version，旧数据默认 v1。"""
    with op.batch_alter_table("analysis_job") as batch:
        batch.add_column(
            sa.Column(
                "prompt_version",
                sa.String(length=32),
                nullable=False,
                server_default="v1",
                comment="任务创建时固定的 Prompt 版本；重试不随 registry active 变化",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("analysis_job") as batch:
        batch.drop_column("prompt_version")
