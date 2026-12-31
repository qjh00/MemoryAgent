"""R2-A 第二批: 新增 HANXU/WENROU 两种风格。

SQLite 不支持 ALTER TABLE ADD/DROP CONSTRAINT，只能 batch_alter_table 重建。
"""
from alembic import op

revision = "0022_r2_a_more_styles"
down_revision = "0021_r2_b_person_merge"
branch_labels = None
depends_on = None

_NEW_STYLE_SET = "('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI', 'JIANJIE', 'SHENCHEN', 'HANXU', 'WENROU')"
_OLD_STYLE_SET = "('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI', 'JIANJIE', 'SHENCHEN')"


def upgrade() -> None:
    with op.batch_alter_table("style_run", schema=None) as batch_op:
        batch_op.drop_constraint("ck_style_run_code", type_="check")
        batch_op.create_check_constraint(
            "ck_style_run_code",
            f"style IN {_NEW_STYLE_SET}",
        )
    with op.batch_alter_table("style_candidate", schema=None) as batch_op:
        batch_op.drop_constraint("ck_style_candidate_code", type_="check")
        batch_op.create_check_constraint(
            "ck_style_candidate_code",
            f"style IN {_NEW_STYLE_SET}",
        )


def downgrade() -> None:
    with op.batch_alter_table("style_run", schema=None) as batch_op:
        batch_op.drop_constraint("ck_style_run_code", type_="check")
        batch_op.create_check_constraint(
            "ck_style_run_code",
            f"style IN {_OLD_STYLE_SET}",
        )
    with op.batch_alter_table("style_candidate", schema=None) as batch_op:
        batch_op.drop_constraint("ck_style_candidate_code", type_="check")
        batch_op.create_check_constraint(
            "ck_style_candidate_code",
            f"style IN {_OLD_STYLE_SET}",
        )
