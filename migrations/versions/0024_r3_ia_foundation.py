"""R3 IA foundation: memory_category, 3 knowledge types, person profile, tag preset."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

revision = "0024_r3_ia_foundation"
down_revision = "0023_r2_d_biography"
branch_labels = None
depends_on = None

_OLD_TYPES = "('QUOTE','PERSONAL_EXPERIENCE','EXTERNAL_EXPERIENCE','BOOK_EXCERPT')"
_NEW_TYPES = "('BOOK_EXCERPT','LIFE_INSIGHT','COPYWRITING')"


def _seed_tag_presets() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT DISTINCT owner_id, TRIM(name) AS name FROM knowledge_tag "
        "WHERE status = 'CONFIRMED' AND TRIM(name) <> '' "
        "ORDER BY owner_id, TRIM(name)"
    )).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for owner_id, name in rows:
        bind.execute(
            sa.text(
                "INSERT OR IGNORE INTO knowledge_tag_preset (id, owner_id, name, created_at) "
                "VALUES (:id, :owner_id, :name, :created_at)"
            ),
            {"id": str(uuid.uuid4()), "owner_id": owner_id, "name": name, "created_at": now},
        )


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("analysis_job"):
        active_knowledge_jobs = bind.execute(sa.text(
            "SELECT COUNT(*) FROM analysis_job "
            "WHERE action = 'KNOWLEDGE_ORGANIZE' AND status IN ('QUEUED', 'RUNNING')"
        )).scalar_one()
        if active_knowledge_jobs:
            raise RuntimeError(
                "0024 upgrade blocked: waiting/running KNOWLEDGE_ORGANIZE jobs exist; "
                "wait for them to finish before migrating knowledge schema"
            )
    # 1. source_record.memory_category：先加可空列并回填，再加 CHECK 约束与组合索引。
    op.add_column("source_record", sa.Column("memory_category", sa.String(16), nullable=True))
    op.execute(
        "UPDATE source_record SET memory_category = 'DAILY_NOTE' "
        "WHERE record_kind = 'MEMORY' AND memory_category IS NULL"
    )
    with op.batch_alter_table("source_record", schema=None) as batch_op:
        batch_op.create_check_constraint(
            "ck_source_record_memory_category",
            "(record_kind = 'MEMORY' AND memory_category IS NOT NULL AND "
            "memory_category IN ('DAILY_NOTE', 'RECALL')) OR "
            "(record_kind <> 'MEMORY' AND memory_category IS NULL)",
        )
        batch_op.create_index(
            "ix_source_record_owner_memory_category",
            ["owner_id", "record_kind", "memory_category", "deleted_at", "record_date"],
        )

    # 2. 知识类型四类 -> 三类：先去掉旧 CHECK，迁移数据，再建新 CHECK。
    with op.batch_alter_table("knowledge_item", schema=None) as batch_op:
        batch_op.drop_constraint("ck_knowledge_type", type_="check")
    op.execute(
        "UPDATE knowledge_item SET knowledge_type = CASE knowledge_type "
        "WHEN 'PERSONAL_EXPERIENCE' THEN 'LIFE_INSIGHT' "
        "WHEN 'QUOTE' THEN 'COPYWRITING' "
        "WHEN 'EXTERNAL_EXPERIENCE' THEN 'COPYWRITING' "
        "ELSE knowledge_type END"
    )
    op.execute(
        "UPDATE knowledge_item SET origin_class = CASE "
        "WHEN knowledge_type = 'LIFE_INSIGHT' THEN 'PERSONAL_SUMMARY' "
        "ELSE 'EXTERNAL_CONTENT' END"
    )
    op.execute(
        "UPDATE knowledge_suggestion SET suggested_type = CASE suggested_type "
        "WHEN 'PERSONAL_EXPERIENCE' THEN 'LIFE_INSIGHT' "
        "WHEN 'QUOTE' THEN 'COPYWRITING' "
        "WHEN 'EXTERNAL_EXPERIENCE' THEN 'COPYWRITING' "
        "ELSE suggested_type END"
    )
    op.execute(
        "UPDATE knowledge_suggestion SET suggested_origin = CASE "
        "WHEN suggested_type = 'LIFE_INSIGHT' THEN 'PERSONAL_SUMMARY' "
        "ELSE 'EXTERNAL_CONTENT' END"
    )
    with op.batch_alter_table("knowledge_item", schema=None) as batch_op:
        batch_op.create_check_constraint("ck_knowledge_type", f"knowledge_type IN {_NEW_TYPES}")

    # 3. person 档案字段（全部可空）。
    for column in (
        sa.Column("gender", sa.String(16), nullable=True),
        sa.Column("relationship", sa.String(100), nullable=True),
        sa.Column("birthday", sa.String(20), nullable=True),
        sa.Column("zodiac", sa.String(20), nullable=True),
        sa.Column("personality", sa.String(500), nullable=True),
        sa.Column("phone", sa.String(50), nullable=True),
    ):
        op.add_column("person", column)

    # 4. 固定标签词表与种子。
    op.create_table(
        "knowledge_tag_preset",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("app_user.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "name", name="uq_knowledge_tag_preset_owner_name"),
    )
    op.create_index("ix_knowledge_tag_preset_owner", "knowledge_tag_preset", ["owner_id"])
    _seed_tag_presets()


def downgrade() -> None:
    op.drop_index("ix_knowledge_tag_preset_owner", table_name="knowledge_tag_preset")
    op.drop_table("knowledge_tag_preset")

    with op.batch_alter_table("person", schema=None) as batch_op:
        for name in ("phone", "personality", "zodiac", "birthday", "relationship", "gender"):
            batch_op.drop_column(name)

    with op.batch_alter_table("knowledge_item", schema=None) as batch_op:
        batch_op.drop_constraint("ck_knowledge_type", type_="check")
    op.execute(
        "UPDATE knowledge_item SET knowledge_type = CASE knowledge_type "
        "WHEN 'LIFE_INSIGHT' THEN 'PERSONAL_EXPERIENCE' "
        "WHEN 'COPYWRITING' THEN 'QUOTE' "
        "ELSE knowledge_type END"
    )
    op.execute(
        "UPDATE knowledge_item SET origin_class = CASE "
        "WHEN knowledge_type = 'PERSONAL_EXPERIENCE' THEN 'PERSONAL_SUMMARY' "
        "ELSE 'EXTERNAL_CONTENT' END"
    )
    op.execute(
        "UPDATE knowledge_suggestion SET suggested_type = CASE suggested_type "
        "WHEN 'LIFE_INSIGHT' THEN 'PERSONAL_EXPERIENCE' "
        "WHEN 'COPYWRITING' THEN 'QUOTE' "
        "ELSE suggested_type END"
    )
    op.execute(
        "UPDATE knowledge_suggestion SET suggested_origin = CASE "
        "WHEN suggested_type = 'PERSONAL_EXPERIENCE' THEN 'PERSONAL_SUMMARY' "
        "ELSE 'EXTERNAL_CONTENT' END"
    )
    with op.batch_alter_table("knowledge_item", schema=None) as batch_op:
        batch_op.create_check_constraint("ck_knowledge_type", f"knowledge_type IN {_OLD_TYPES}")

    with op.batch_alter_table("source_record", schema=None) as batch_op:
        batch_op.drop_index("ix_source_record_owner_memory_category")
        batch_op.drop_constraint("ck_source_record_memory_category", type_="check")
        batch_op.drop_column("memory_category")
