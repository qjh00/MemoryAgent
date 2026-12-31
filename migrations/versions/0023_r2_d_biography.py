"""R2-D: 传记长文 —— 新建 biography 表，存储 AI 合成的多阶段人物传记草稿。

不扩 CurrentArchive（其 source_record_id NOT NULL + FK 不适合多条合成产物）。
新建独立表，archive_ids 用 JSON array 关联 CurrentArchive.id。
"""
from alembic import op
import sqlalchemy as sa


revision = "0023_r2_d_biography"
down_revision = "0022_r2_a_more_styles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "biography",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("stage_name", sa.String(100), nullable=False),
        sa.Column("archive_ids", sa.String(2000), nullable=False),
        sa.Column("markdown", sa.String, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, default="DRAFT"),
        sa.Column("review_notes", sa.String(500), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        # Prompt 审计链
        sa.Column("source_prompt_id", sa.String(64), nullable=False),
        sa.Column("source_prompt_version", sa.String(16), nullable=False),
        sa.Column("source_prompt_sha256", sa.String(64), nullable=False),
        # 模型审计
        sa.Column("model_name", sa.String(64), nullable=False),
        sa.Column("latency_ms", sa.Integer, nullable=True),
        sa.Column("output_tokens", sa.Integer, nullable=True),
        # Mixin 字段
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        # 约束
        sa.CheckConstraint(
            "status IN ('DRAFT', 'CONFIRMED', 'REJECTED')",
            name="ck_biography_status",
        ),
        sa.UniqueConstraint("owner_id", "stage_name", name="uq_biography_owner_stage"),
    )
    op.create_index(
        "ix_biography_owner_status",
        "biography",
        ["owner_id", "status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_biography_owner_status", table_name="biography")
    op.drop_table("biography")
