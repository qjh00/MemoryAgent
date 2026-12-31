"""TDD: Biography ORM — R2-D 传记长文数据层

覆盖：CRUD + JSON archive_ids + CHECK 约束 + UNIQUE 约束 + 状态流转
D-2 阶段只测 ORM（无 Service 层），D-3 再补 Service 级 TDD。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.biography.models import Biography
from app.db.base import Base


@pytest.fixture
def session():
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine, autoflush=False, future=True)()
    yield sess
    sess.close()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _make_biography(
    session,
    owner_id: str = "owner-1",
    stage_name: str = "大学四年",
    archive_ids: list | None = None,
    markdown: str = "# 大学四年\n\n这是一段美好的时光...",
    status: str = "DRAFT",
    review_notes: str | None = None,
    confirmed_at: datetime | None = None,
    source_prompt_id: str = "memory.biography.stage",
    source_prompt_version: str = "v1",
    source_prompt_sha256: str = "d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d",
    model_name: str = "qwen-plus",
    latency_ms: int | None = 18500,
    output_tokens: int | None = 3200,
) -> Biography:
    """构造一个合法 Biography 实例并 flush（不 commit）。"""
    bio = Biography(
        owner_id=owner_id,
        stage_name=stage_name,
        archive_ids=json.dumps(
            archive_ids if archive_ids is not None else ["archive-1", "archive-2"]
        ),
        markdown=markdown,
        status=status,
        review_notes=review_notes,
        confirmed_at=confirmed_at,
        source_prompt_id=source_prompt_id,
        source_prompt_version=source_prompt_version,
        source_prompt_sha256=source_prompt_sha256,
        model_name=model_name,
        latency_ms=latency_ms,
        output_tokens=output_tokens,
    )
    session.add(bio)
    session.flush()
    return bio


# ============================================================
# AC-1: 正常创建 — 所有必填字段写入，默认值正确
# ============================================================


def test_create_draft_biography_all_fields(session):
    """AC-1: 完整字段写入后，所有列可读且默认 status=DRAFT"""
    now = _utc_now()
    bio = _make_biography(session)
    session.commit()

    # 重新读出来
    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    assert loaded is not None
    assert loaded.owner_id == "owner-1"
    assert loaded.stage_name == "大学四年"
    assert json.loads(loaded.archive_ids) == ["archive-1", "archive-2"]
    assert loaded.markdown.startswith("# 大学四年")
    assert loaded.status == "DRAFT"
    assert loaded.review_notes is None
    assert loaded.confirmed_at is None
    assert loaded.source_prompt_id == "memory.biography.stage"
    assert loaded.source_prompt_version == "v1"
    assert loaded.source_prompt_sha256 == "d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d"
    assert loaded.model_name == "qwen-plus"
    assert loaded.latency_ms == 18500
    assert loaded.output_tokens == 3200
    # Mixin 自动填充
    assert loaded.created_at is not None
    assert loaded.updated_at is not None
    assert loaded.id is not None
    # id 是 36 字符 UUID
    assert len(loaded.id) == 36


# ============================================================
# AC-2: JSON archive_ids 序列化
# ============================================================


def test_archive_ids_roundtrip_json(session):
    """AC-2: archive_ids 字段正确保存和恢复 JSON array"""
    ids = ["arc-aaa", "arc-bbb", "arc-ccc"]
    bio = _make_biography(session, archive_ids=ids)
    session.commit()

    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    parsed = json.loads(loaded.archive_ids)
    assert parsed == ids
    assert isinstance(parsed, list)


def test_archive_ids_empty_list_allowed(session):
    """AC-2b: 空 archive_ids [] 允许（虽然业务上应该至少有一条，但 DB 不阻塞）"""
    bio = _make_biography(session, archive_ids=[])
    session.commit()
    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    assert json.loads(loaded.archive_ids) == []


# ============================================================
# AC-3: UNIQUE 约束 — 同一 owner + stage_name 不重复
# ============================================================


def test_unique_owner_stage_rejected(session):
    """AC-3: 同一 owner_id + stage_name 插入第二条 → IntegrityError"""
    _make_biography(session, owner_id="user-X", stage_name="高中三年")
    session.commit()

    with pytest.raises(IntegrityError):
        _make_biography(session, owner_id="user-X", stage_name="高中三年")
        session.commit()


def test_different_owner_same_stage_allowed(session):
    """AC-3b: 不同 owner 可以有相同 stage_name"""
    _make_biography(session, owner_id="user-A", stage_name="童年")
    session.commit()
    # 新 session 避免缓存
    session2 = sessionmaker(bind=session.get_bind(), autoflush=False, future=True)()
    _make_biography(session2, owner_id="user-B", stage_name="童年")
    session2.commit()
    # 两条都存在
    count = session2.query(Biography).count()
    assert count == 2


def test_same_owner_different_stage_allowed(session):
    """AC-3c: 同一 owner 不同 stage_name 允许多条"""
    _make_biography(session, owner_id="user-Y", stage_name="小学")
    session.commit()
    session2 = sessionmaker(bind=session.get_bind(), autoflush=False, future=True)()
    _make_biography(session2, owner_id="user-Y", stage_name="中学")
    session2.commit()
    count = session2.query(Biography).count()
    assert count == 2


# ============================================================
# AC-4: CHECK 约束 — status 值在允许集合内
# ============================================================


@pytest.mark.parametrize("bad_status", ["PENDING", "DELETED", "", "draft", 123])
def test_check_constraint_rejects_bad_status(session, bad_status):
    """AC-4: 非法 status 值触发 IntegrityError"""
    with pytest.raises(IntegrityError):
        _make_biography(session, status=bad_status)
        session.commit()


@pytest.mark.parametrize("good_status", ["DRAFT", "CONFIRMED", "REJECTED"])
def test_check_constraint_allows_valid_status(session, good_status):
    """AC-4b: 三个合法 status 值都能写入"""
    bio = _make_biography(session, status=good_status)
    session.commit()
    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    assert loaded.status == good_status


# ============================================================
# AC-5: 状态流转 — CONFIRMED 时 confirmed_at 应被业务层填充
# ============================================================


def test_confirmed_status_with_timestamp(session):
    """AC-5: status=CONFIRMED 配合 confirmed_at 时间戳可正常存储"""
    now = _utc_now()
    bio = _make_biography(session, status="CONFIRMED", confirmed_at=now)
    session.commit()
    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    assert loaded.status == "CONFIRMED"
    assert loaded.confirmed_at is not None
    # SQLite 不保存时区，但转回 UTC 后应该接近
    assert loaded.confirmed_at.replace(tzinfo=timezone.utc).timestamp() == pytest.approx(
        now.timestamp(), abs=1
    )


def test_rejected_status_with_review_notes(session):
    """AC-5b: REJECTED 状态配合 review_notes 审核意见"""
    bio = _make_biography(
        session, status="REJECTED", review_notes="与事实档案严重不符，需要重新生成"
    )
    session.commit()
    loaded = session.scalar(select(Biography).where(Biography.id == bio.id))
    assert loaded.status == "REJECTED"
    assert loaded.review_notes == "与事实档案严重不符，需要重新生成"


# ============================================================
# AC-6: NOT NULL 字段 — 缺任何必填列都不行
# ============================================================


def test_missing_required_fields_rejected(session):
    """AC-6: 缺 owner_id / stage_name / markdown 等 NOT NULL 列 → IntegrityError"""
    with pytest.raises(IntegrityError):
        bio = Biography(
            # 故意不填 owner_id
            stage_name="test",
            archive_ids="[]",
            markdown="# hi",
            status="DRAFT",
            source_prompt_id="p",
            source_prompt_version="v1",
            source_prompt_sha256="a" * 64,
            model_name="m",
        )
        session.add(bio)
        session.commit()


# ============================================================
# AC-7: 查询能力 — 按 owner 过滤 + 按时间排序
# ============================================================


def test_query_by_owner(session):
    """AC-7: 能按 owner_id 筛选传记列表"""
    _make_biography(session, owner_id="user-A", stage_name="S1")
    _make_biography(session, owner_id="user-A", stage_name="S2")
    _make_biography(session, owner_id="user-B", stage_name="S3")
    session.commit()

    user_a_bios = session.scalars(
        select(Biography).where(Biography.owner_id == "user-A")
    ).all()
    assert len(user_a_bios) == 2


def test_query_by_status(session):
    """AC-7b: 能按 status 筛选"""
    _make_biography(session, owner_id="u1", stage_name="s1", status="DRAFT")
    _make_biography(session, owner_id="u1", stage_name="s2", status="CONFIRMED")
    _make_biography(session, owner_id="u1", stage_name="s3", status="DRAFT")
    session.commit()

    drafts = session.scalars(
        select(Biography).where(Biography.owner_id == "u1", Biography.status == "DRAFT")
    ).all()
    assert len(drafts) == 2
