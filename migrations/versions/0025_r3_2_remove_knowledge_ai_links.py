"""R3.2: remove deprecated knowledge event links, AI suggestions and similarities."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0025_r3_2_remove_knowledge_ai_links"
down_revision = "0024_r3_ia_foundation"
branch_labels = None
depends_on = None

ACTIVE_KNOWLEDGE_JOB_STATUSES = (
    "QUEUED",
    "RUNNING",
    "CANCEL_REQUESTED",
    "FAILED_RETRYABLE",
)


def upgrade() -> None:
    bind = op.get_bind()
    active_count = bind.execute(sa.text(
        "SELECT COUNT(1) FROM analysis_job "
        "WHERE action = 'KNOWLEDGE_ORGANIZE' "
        "AND status IN :statuses"
    ).bindparams(sa.bindparam("statuses", expanding=True)), {
        "statuses": ACTIVE_KNOWLEDGE_JOB_STATUSES,
    }).scalar_one()
    if active_count:
        raise RuntimeError(
            "存在未完成或可重试的知识整理后台任务；请等待终态或先处理后再迁移。"
        )

    op.drop_index("ix_knowledge_event_archive", table_name="knowledge_event_link")
    op.drop_index("ix_knowledge_suggestion_item", table_name="knowledge_suggestion")
    op.drop_table("knowledge_event_link")
    op.drop_table("knowledge_similarity")
    op.drop_table("knowledge_suggestion")


def downgrade() -> None:
    # 仅提供结构级近似回滚；精确数据恢复必须使用迁移前备份快照。
    op.create_table(
        "knowledge_suggestion",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("knowledge_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("suggested_type", sa.String(32), nullable=False),
        sa.Column("suggested_origin", sa.String(24), nullable=False),
        sa.Column("source_json", sa.JSON(), nullable=False),
        sa.Column("prompt_id", sa.String(100), nullable=False),
        sa.Column("prompt_version", sa.String(20), nullable=False),
        sa.Column("prompt_sha256", sa.String(64), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PENDING','ACCEPTED','EDITED','REJECTED','LATER')",
            name="ck_knowledge_suggestion_status",
        ),
    )
    op.create_index(
        "ix_knowledge_suggestion_item",
        "knowledge_suggestion",
        ["knowledge_item_id", "status"],
    )
    op.create_table(
        "knowledge_similarity",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("left_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("right_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("method", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("normalized_hash", sa.String(64), nullable=False),
        sa.Column("ignored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "left_item_id", "right_item_id", "method",
            name="uq_knowledge_similarity_pair",
        ),
        sa.CheckConstraint("status IN ('PENDING','IGNORED')", name="ck_knowledge_similarity_status"),
        sa.CheckConstraint("method = 'NORMALIZED_EXACT'", name="ck_knowledge_similarity_method"),
    )
    op.create_table(
        "knowledge_event_link",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("knowledge_item_id", sa.String(36), sa.ForeignKey("knowledge_item.id"), nullable=False),
        sa.Column("archive_id", sa.String(36), sa.ForeignKey("current_archive.id"), nullable=False),
        sa.Column("source_record_id", sa.String(36), sa.ForeignKey("source_record.id"), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("archive_version", sa.Integer(), nullable=False),
        sa.Column("archive_hash", sa.String(64), nullable=False),
        sa.Column("link_note", sa.String(300), nullable=True),
        sa.Column("created_by", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("knowledge_item_id", "archive_id", name="uq_knowledge_event_link"),
        sa.CheckConstraint("created_by = 'USER'", name="ck_knowledge_event_link_user"),
    )
    op.create_index("ix_knowledge_event_archive", "knowledge_event_link", ["archive_id"])
