"""R2-A: 新增 JIANJIE/SHENCHEN 两种风格，扩展 style_run 和 style_candidate 的 CheckConstraint。

SQLite 不支持 ALTER TABLE ADD/DROP CONSTRAINT，只能 batch_alter_table 重建。
"""
from alembic import op

revision = "0020_r2_a_new_styles"
down_revision = "0019_job_prompt_version"
branch_labels = None
depends_on = None

_NEW_STYLE_SET = "('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI', 'JIANJIE', 'SHENCHEN')"
_OLD_STYLE_SET = "('BAIMIAO', 'XINI', 'YOUMO', 'SHIYI')"


def upgrade() -> None:
    # style_run: 替换 ck_style_run_code
    with op.batch_alter_table("style_run", schema=None) as batch_op:
        batch_op.drop_constraint("ck_style_run_code", type_="check")
        batch_op.create_check_constraint(
            "ck_style_run_code",
            f"style IN {_NEW_STYLE_SET}",
        )
    # style_candidate: 替换 ck_style_candidate_code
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
