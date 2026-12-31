"""R3.2 people profile and privacy unlock fields.

Revision ID: 0026_r3_2_people_privacy_fields
Revises: 0025_r3_2_remove_knowledge_ai_links
Create Date: 2026-12-29
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_r3_2_people_privacy_fields"
down_revision: str | None = "0025_r3_2_remove_knowledge_ai_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RELATIONSHIP_CATEGORIES = (
    "FAMILY",
    "PARTNER",
    "FRIEND",
    "CLASSMATE",
    "TEACHER",
    "COLLEAGUE",
    "BUSINESS",
    "NEIGHBOR",
    "OTHER",
    "UNKNOWN",
)

PARTNER_KEYWORDS = ("老公", "老婆", "丈夫", "妻子", "配偶", "男朋友", "女朋友", "对象")
FAMILY_KEYWORDS = (
    "爸爸", "妈妈", "父亲", "母亲", "爸", "妈", "儿子", "女儿",
    "哥哥", "姐姐", "弟弟", "妹妹", "哥", "姐", "弟", "妹",
    "爷爷", "奶奶", "外公", "外婆", "叔叔", "伯伯", "姑姑", "舅舅", "阿姨",
    "叔", "伯", "姑", "舅", "姨",
)
FRIEND_KEYWORDS = ("朋友", "好友", "闺蜜", "死党")
CLASSMATE_KEYWORDS = ("同学", "校友", "学长", "学姐", "班长", "室友")
TEACHER_KEYWORDS = ("老师", "教师", "导师", "班主任", "教练")
COLLEAGUE_KEYWORDS = ("同事", "上司", "下属", "老板", "主管", "经理")
BUSINESS_KEYWORDS = ("客户", "供应商", "合作伙伴")
NEIGHBOR_KEYWORDS = ("邻居",)


def classify_relationship(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return "UNKNOWN"

    rules = (
        ("PARTNER", PARTNER_KEYWORDS),
        ("FAMILY", FAMILY_KEYWORDS),
        ("FRIEND", FRIEND_KEYWORDS),
        ("CLASSMATE", CLASSMATE_KEYWORDS),
        ("TEACHER", TEACHER_KEYWORDS),
        ("COLLEAGUE", COLLEAGUE_KEYWORDS),
        ("BUSINESS", BUSINESS_KEYWORDS),
        ("NEIGHBOR", NEIGHBOR_KEYWORDS),
    )
    for category, keywords in rules:
        if any(keyword in text for keyword in keywords):
            return category
    return "OTHER"


def upgrade() -> None:
    with op.batch_alter_table("person", schema=None) as batch_op:
        batch_op.add_column(sa.Column("nickname", sa.String(length=100), nullable=True))
        batch_op.add_column(
            sa.Column(
                "relationship_category",
                sa.String(length=32),
                nullable=False,
                server_default="UNKNOWN",
            )
        )
        batch_op.create_check_constraint(
            "ck_person_relationship_category",
            "relationship_category IN ("
            + ", ".join(f"'{item}'" for item in RELATIONSHIP_CATEGORIES)
            + ")",
        )

    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id, relationship FROM person")).fetchall()
    for person_id, relationship in rows:
        category = classify_relationship(relationship)
        bind.execute(
            sa.text(
                "UPDATE person SET relationship_category = :category WHERE id = :id"
            ),
            {"category": category, "id": person_id},
        )

    with op.batch_alter_table("auth_session", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("privacy_unlocked_at", sa.DateTime(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("auth_session", schema=None) as batch_op:
        batch_op.drop_column("privacy_unlocked_at")

    with op.batch_alter_table("person", schema=None) as batch_op:
        batch_op.drop_constraint("ck_person_relationship_category", type_="check")
        batch_op.drop_column("relationship_category")
        batch_op.drop_column("nickname")
