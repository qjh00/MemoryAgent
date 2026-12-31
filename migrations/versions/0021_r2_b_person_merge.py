"""R2-B: 人物手动合并 —— 去掉 Person.canonical_person_id IS NULL 阻塞约束 + 新增 person_merge_history 表。

合并逻辑不自动触发，只通过 PersonService.merge 手动调用。
"""
from alembic import op
import sqlalchemy as sa

revision = "0021_r2_b_person_merge"
down_revision = "0020_r2_a_new_styles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    temp_person_table = "_alembic_tmp_person"

    # SQLite batch_alter_table 中断后可能留下临时表；它不是正式数据表。
    if inspector.has_table(temp_person_table):
        op.drop_table(temp_person_table)

    # 1. 去掉 ck_person_no_auto_merge 约束，让 canonical_person_id 可写
    with op.batch_alter_table("person", schema=None) as batch_op:
        batch_op.drop_constraint("ck_person_no_auto_merge", type_="check")

    # 2. 新建 person_merge_history 表 —— SQLite 必须在 create_table 里就声明所有约束
    op.create_table(
        "person_merge_history",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("target_person_id", sa.String(36), nullable=False),
        sa.Column("source_person_ids", sa.String(2000), nullable=False),
        sa.Column("mention_snapshot", sa.Text, nullable=False),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        # SQLite: UniqueConstraint 必须在 create_table 里声明
        sa.UniqueConstraint("owner_id", "target_person_id", "source_hash",
                            name="uq_person_merge_idempotent"),
    )
    op.create_index(
        "ix_person_merge_history_owner",
        "person_merge_history",
        ["owner_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_person_merge_history_owner", table_name="person_merge_history")
    op.drop_table("person_merge_history")
    # 重建阻塞约束
    with op.batch_alter_table("person", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_person_no_auto_merge",
            "canonical_person_id IS NULL",
        )
