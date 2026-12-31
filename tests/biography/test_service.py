"""TDD: BiographyService — 状态流转 + 持久化 + owner 隔离"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.biography.models import Biography
from app.biography.service import BiographyError, BiographyService
from app.biography.workflow import BiographyWorkflowResult


# ============================================================
# Fixtures
# ============================================================


class _FakeWorkflow:
    """BiographyWorkflow 的最小假实现，允许脚本化返回结果。"""

    def __init__(self, result: BiographyWorkflowResult):
        self.result = result
        self.calls = []

    def run(self, owner_id, archive_ids, stage_name, trace_id="biography-generate"):
        self.calls.append({"owner_id": owner_id, "archive_ids": archive_ids, "stage_name": stage_name})
        return self.result


@pytest.fixture
def db_session() -> Session:
    from app.db.base import Base

    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine, autoflush=False, future=True)()
    yield sess
    sess.close()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _success_result(markdown: str = "# 大学四年\n\n这是一段美好的时光...") -> BiographyWorkflowResult:
    return BiographyWorkflowResult(
        status="SUCCEEDED",
        markdown=markdown,
        uncertainty_note=None,
        prompt_id="memory.biography.stage",
        prompt_version="v1",
        prompt_sha256="d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d",
        model_name="fake-model",
        latency_ms=18500,
        output_tokens=3200,
    )


def _failed_result(code: str) -> BiographyWorkflowResult:
    return BiographyWorkflowResult(
        status="FAILED_FINAL", error_code=code, not_sent=True
    )


def _make_service(session, workflow) -> BiographyService:
    return BiographyService(session, workflow)


def _insert_existing_biography(
    session,
    owner_id: str = "owner-1",
    stage_name: str = "大学四年",
    status: str = "DRAFT",
    confirmed_at: datetime | None = None,
) -> Biography:
    from app.db.base import new_uuid

    bio = Biography(
        id=new_uuid(),
        owner_id=owner_id,
        stage_name=stage_name,
        archive_ids=json.dumps(["a-1", "a-2"]),
        markdown="# 已存在",
        status=status,
        review_notes=None,
        confirmed_at=confirmed_at,
        source_prompt_id="memory.biography.stage",
        source_prompt_version="v1",
        source_prompt_sha256="d" * 64,
        model_name="fake",
        latency_ms=100,
        output_tokens=100,
    )
    session.add(bio)
    session.flush()
    return bio


# ============================================================
# AC-1: generate_biography — SUCCEEDED 落库
# ============================================================


def test_generate_succeeded_creates_draft(db_session):
    """AC-1: Workflow SUCCEEDED → 落 Biography（status=DRAFT）"""
    wf = _FakeWorkflow(_success_result())
    svc = _make_service(db_session, wf)

    bio, result = svc.generate_biography("owner-1", ["a-1", "a-2"], "大学四年")
    db_session.commit()

    # 持久化验证
    assert bio.id is not None
    assert bio.owner_id == "owner-1"
    assert bio.stage_name == "大学四年"
    assert json.loads(bio.archive_ids) == ["a-1", "a-2"]
    assert bio.markdown.startswith("# 大学四年")
    assert bio.status == "DRAFT"
    assert bio.review_notes is None
    assert bio.confirmed_at is None
    # Prompt 审计
    assert bio.source_prompt_id == "memory.biography.stage"
    assert bio.source_prompt_version == "v1"
    assert bio.source_prompt_sha256 == "d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d"
    # 模型审计
    assert bio.model_name == "fake-model"
    assert bio.latency_ms == 18500
    assert bio.output_tokens == 3200
    # Mixin
    assert bio.created_at is not None
    assert bio.updated_at is not None

    # Workflow 被正确调用
    assert len(wf.calls) == 1
    assert wf.calls[0]["owner_id"] == "owner-1"
    assert wf.calls[0]["archive_ids"] == ["a-1", "a-2"]
    assert wf.calls[0]["stage_name"] == "大学四年"


def test_generate_succeeded_returns_both(db_session):
    """AC-1b: 返回 tuple[Biography, BiographyWorkflowResult]"""
    wf = _FakeWorkflow(_success_result())
    svc = _make_service(db_session, wf)

    bio, result = svc.generate_biography("o", ["a"], "s")
    assert isinstance(bio, Biography)
    assert result.status == "SUCCEEDED"


# ============================================================
# AC-2: generate_biography — Workflow 失败 → raise
# ============================================================


def test_generate_failed_raises_biography_error(db_session):
    """AC-2: Workflow FAILED_FINAL → 不创建记录 + raise BiographyError"""
    wf = _FakeWorkflow(_failed_result("BIOGRAPHY_NO_ARCHIVES"))
    svc = _make_service(db_session, wf)

    with pytest.raises(BiographyError) as exc_info:
        svc.generate_biography("owner-1", [], "大学四年")

    assert "BIOGRAPHY_GENERATE_FAILED:BIOGRAPHY_NO_ARCHIVES" in exc_info.value.code

    # 没持久化
    count = db_session.query(Biography).count()
    assert count == 0


# ============================================================
# AC-3: UNIQUE(owner_id, stage_name) 冲突
# ============================================================


def test_generate_unique_conflict_raises(db_session):
    """AC-3: 同一 owner + stage_name 已存在 → UNIQUE 冲突"""
    _insert_existing_biography(db_session, owner_id="u1", stage_name="童年")
    db_session.commit()

    wf = _FakeWorkflow(_success_result())
    svc = _make_service(db_session, wf)

    # 第二个 session 避免缓存
    s2 = sessionmaker(bind=db_session.get_bind(), autoflush=False, future=True)()
    svc2 = _make_service(s2, wf)

    with pytest.raises(Exception):  # IntegrityError 包装在 flush/commit
        svc2.generate_biography("u1", ["a"], "童年")
        s2.commit()


# ============================================================
# AC-4: confirm_biography — 状态流转
# ============================================================


def test_confirm_draft_to_confirmed(db_session):
    """AC-4: DRAFT → CONFIRMED，confirmed_at 自动填充"""
    bio = _insert_existing_biography(db_session, status="DRAFT")
    wf = _FakeWorkflow(_success_result())  # 不被调用
    svc = _make_service(db_session, wf)

    now_before = _utc_now()
    updated = svc.confirm_biography("owner-1", bio.id)
    now_after = _utc_now()
    db_session.commit()

    assert updated.status == "CONFIRMED"
    assert updated.confirmed_at is not None
    assert now_before <= updated.confirmed_at.replace(tzinfo=timezone.utc) <= now_after
    assert updated.review_notes is None  # 没传 notes 保持原样


def test_confirm_with_review_notes(db_session):
    """AC-4b: confirm 时可以附带 review_notes"""
    bio = _insert_existing_biography(db_session, status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    updated = svc.confirm_biography(
        "owner-1", bio.id, review_notes="事实准确，保留原文"
    )
    assert updated.status == "CONFIRMED"
    assert updated.review_notes == "事实准确，保留原文"
    assert updated.confirmed_at is not None


# ============================================================
# AC-5: reject_biography — 状态流转
# ============================================================


def test_reject_draft_to_rejected(db_session):
    """AC-5: DRAFT → REJECTED，review_notes 必填"""
    bio = _insert_existing_biography(db_session, status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    updated = svc.reject_biography("owner-1", bio.id, "与档案事实严重不符")
    assert updated.status == "REJECTED"
    assert updated.review_notes == "与档案事实严重不符"


# ============================================================
# AC-6: 非法状态流转被拒绝
# ============================================================


@pytest.mark.parametrize(
    "initial,action",
    [
        ("CONFIRMED", "confirm"),
        ("CONFIRMED", "reject"),
        ("REJECTED", "confirm"),
        ("REJECTED", "reject"),
    ],
)
def test_invalid_transition_rejected(db_session, initial, action):
    """AC-6: CONFIRMED/REJECTED 不能再走任何状态流转"""
    confirmed_at = _utc_now() if initial == "CONFIRMED" else None
    bio = _insert_existing_biography(
        db_session, status=initial, confirmed_at=confirmed_at
    )
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc_info:
        if action == "confirm":
            svc.confirm_biography("owner-1", bio.id)
        else:
            svc.reject_biography("owner-1", bio.id, "x")

    assert "BIOGRAPHY_INVALID_STATE" in exc_info.value.code
    assert initial in exc_info.value.code


# ============================================================
# AC-7: owner 隔离 — 别人的传记不能动
# ============================================================


def test_owner_isolation_get(db_session):
    """AC-7a: get — 只能读到自己的传记"""
    bio = _insert_existing_biography(db_session, owner_id="user-A")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc_info:
        svc.get_biography("user-B", bio.id)
    assert exc_info.value.code == "BIOGRAPHY_NOT_FOUND"


def test_owner_isolation_confirm(db_session):
    """AC-7b: confirm — 别人的传记 → BIOGRAPHY_NOT_FOUND"""
    bio = _insert_existing_biography(db_session, owner_id="user-A", status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc_info:
        svc.confirm_biography("user-B", bio.id)
    assert exc_info.value.code == "BIOGRAPHY_NOT_FOUND"


# ============================================================
# AC-8: 不存在的 biography_id
# ============================================================


def test_get_nonexistent_raises(db_session):
    """AC-8: 不存在的 biography_id → BIOGRAPHY_NOT_FOUND"""
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc_info:
        svc.get_biography("owner-1", "nonexistent-id")
    assert exc_info.value.code == "BIOGRAPHY_NOT_FOUND"


# ============================================================
# AC-9: list_biographies — 排序 + 过滤
# ============================================================


def test_list_all_by_owner(db_session):
    """AC-9a: list 返回 owner 的全部传记"""
    _insert_existing_biography(db_session, owner_id="u1", stage_name="s1")
    _insert_existing_biography(db_session, owner_id="u1", stage_name="s2")
    _insert_existing_biography(db_session, owner_id="u2", stage_name="s3")
    db_session.commit()

    svc = _make_service(db_session, _FakeWorkflow(_success_result()))
    bios = svc.list_biographies("u1")

    assert len(bios) == 2
    assert all(b.owner_id == "u1" for b in bios)


def test_list_filter_by_status(db_session):
    """AC-9b: list 支持 status 过滤"""
    _insert_existing_biography(db_session, owner_id="u1", stage_name="s1", status="DRAFT")
    _insert_existing_biography(db_session, owner_id="u1", stage_name="s2", status="CONFIRMED")
    _insert_existing_biography(db_session, owner_id="u1", stage_name="s3", status="DRAFT")
    db_session.commit()

    svc = _make_service(db_session, _FakeWorkflow(_success_result()))
    drafts = svc.list_biographies("u1", status="DRAFT")
    confirmed = svc.list_biographies("u1", status="CONFIRMED")

    assert len(drafts) == 2
    assert len(confirmed) == 1
    assert confirmed[0].stage_name == "s2"


def test_list_empty_owner_returns_empty_list(db_session):
    """AC-9c: 新 owner 返回空列表（不是 None）"""
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))
    result = svc.list_biographies("no-such-owner")
    assert result == []
    assert isinstance(result, list)


# ============================================================
# AC-10: update_markdown — DRAFT 可编辑，终态不可
# ============================================================


def test_update_markdown_draft_ok(db_session):
    """AC-10a: DRAFT → 编辑 markdown → flush"""
    bio = _insert_existing_biography(db_session, status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    updated = svc.update_markdown("owner-1", bio.id, "# 新版本\n\n修改过了")
    assert updated.markdown == "# 新版本\n\n修改过了"
    assert updated.status == "DRAFT"  # 状态不变


def test_update_markdown_strips_and_validates(db_session):
    """AC-10b: 前后空白被 strip，空字符串报错"""
    bio = _insert_existing_biography(db_session, status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    updated = svc.update_markdown("owner-1", bio.id, "  \n  # Hi  \n  ")
    assert updated.markdown == "# Hi"  # strip

    with pytest.raises(BiographyError) as exc:
        svc.update_markdown("owner-1", bio.id, "   ")
    assert exc.value.code == "BIOGRAPHY_EMPTY_MARKDOWN"


@pytest.mark.parametrize("initial", ["CONFIRMED", "REJECTED"])
def test_update_markdown_rejects_terminal(db_session, initial):
    """AC-10c: CONFIRMED/REJECTED 不允许编辑"""
    bio = _insert_existing_biography(db_session, status=initial)
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc:
        svc.update_markdown("owner-1", bio.id, "# hack")
    assert exc.value.code == f"BIOGRAPHY_INVALID_STATE:{initial}->EDIT"


def test_update_markdown_owner_isolation(db_session):
    """AC-10d: 别人的传记不能编辑"""
    bio = _insert_existing_biography(db_session, owner_id="user-A", status="DRAFT")
    svc = _make_service(db_session, _FakeWorkflow(_success_result()))

    with pytest.raises(BiographyError) as exc:
        svc.update_markdown("user-B", bio.id, "# no")
    assert exc.value.code == "BIOGRAPHY_NOT_FOUND"
