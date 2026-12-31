"""TDD: PersonService.merge / unmerge — R2-B 手动合并 + 撤销"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.people.models import Person, PersonMergeHistory, PersonMention
from app.people.service import PersonError, PersonService


@pytest.fixture
def svc():
    engine = create_engine("sqlite://", future=True)
    from app.db.base import Base
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine, autoflush=False, future=True)()
    return PersonService(sess)


def _make_person(svc: PersonService, owner="owner-1", name="X", status="CANDIDATE") -> str:
    p = Person(
        id=f"p-{name}", owner_id=owner, display_name=name,
        identity_status=status, canonical_person_id=None,
        updated_at=svc.clock(), created_at=svc.clock(),
    )
    svc.session.add(p)
    svc.session.flush()
    return p.id


def _make_mention(svc: PersonService, person_id, record_id="r-1", offset=(0, 3), text="abc") -> str:
    m = PersonMention(
        id=f"m-{person_id}-{record_id}", person_id=person_id,
        source_record_id=record_id, fact_candidate_id=None,
        content_version=1, content_hash="h",
        start_offset=offset[0], end_offset=offset[1],
        mention_text=text, status="CANDIDATE",
        created_at=svc.clock(),
    )
    svc.session.add(m)
    svc.session.flush()
    return m.id


# ---------- AC-1: 正常合并 ----------

def test_merge_normal_move_mentions(svc):
    """AC-1: target=A, source=[B,C] → B/C 的 mentions 重指向 A"""
    a = _make_person(svc, name="A")
    b = _make_person(svc, name="B")
    c = _make_person(svc, name="C")
    ma1 = _make_mention(svc, b, record_id="r-1")
    ma2 = _make_mention(svc, c, record_id="r-2")
    # A 也有一个 mention
    _make_mention(svc, a, record_id="r-3")

    merge_id, moved = svc.merge("owner-1", a, [b, c])
    svc.session.commit()

    assert moved == 2
    # 所有 mentions 现在指向 A
    from sqlalchemy import select
    mentions = svc.session.scalars(select(PersonMention)).all()
    for m in mentions:
        assert m.person_id == a


# ---------- AC-3 + AC-10: 撤销 ----------

def test_unmerge_restores_original_person_id(svc):
    """AC-10: 撤销后 mentions 恢复原状"""
    a = _make_person(svc, name="A")
    b = _make_person(svc, name="B")
    ma1 = _make_mention(svc, b, record_id="r-1")

    merge_id, moved = svc.merge("owner-1", a, [b])
    svc.session.commit()
    assert moved == 1

    restored = svc.unmerge("owner-1", merge_id)
    svc.session.commit()

    assert restored == 1
    # mention 现在回到 B
    mention = svc.session.get(PersonMention, ma1)
    assert mention.person_id == b


# ---------- AC-4: 自己合自己 ----------

def test_merge_self_error(svc):
    """AC-4: target in source_ids → error"""
    a = _make_person(svc, name="A")
    with pytest.raises(PersonError) as exc:
        svc.merge("owner-1", a, [a])
    assert exc.value.code == "PERSON_MERGE_SELF"


# ---------- AC-5/AC-6: 找不到 / 跨 owner ----------

def test_merge_missing_source_error(svc):
    """AC-5: source 不存在 → PERSON_NOT_FOUND"""
    a = _make_person(svc, name="A")
    with pytest.raises(PersonError) as exc:
        svc.merge("owner-1", a, ["nonexistent-id"])
    assert exc.value.code == "PERSON_NOT_FOUND"


def test_merge_cross_owner_not_found(svc):
    """AC-6: 跨 owner → 也返回 PERSON_NOT_FOUND（不泄露他人存在）"""
    a = _make_person(svc, owner="owner-1", name="A")
    b = _make_person(svc, owner="owner-2", name="B")
    with pytest.raises(PersonError) as exc:
        svc.merge("owner-1", a, [b])
    assert exc.value.code == "PERSON_NOT_FOUND"


# ---------- AC-7: source 状态非法 ----------

def test_merge_ignored_source_error(svc):
    """AC-7: source=IGNORED → error"""
    a = _make_person(svc, name="A")
    b = _make_person(svc, name="B", status="IGNORED")
    with pytest.raises(PersonError) as exc:
        svc.merge("owner-1", a, [b])
    assert exc.value.code == "PERSON_MERGE_INVALID_STATUS"


# ---------- AC-8: 幂等 ----------

def test_merge_idempotent(svc):
    """AC-8: 相同 (target, sorted source_ids) 重复调用 → 返回已有 merge_id"""
    a = _make_person(svc, name="A")
    b = _make_person(svc, name="B")
    _make_mention(svc, b, record_id="r-1")

    mid1, moved1 = svc.merge("owner-1", a, [b])
    svc.session.commit()
    # 第二次调用（顺序不同，应该也幂等）
    mid2, moved2 = svc.merge("owner-1", a, [b])
    svc.session.commit()

    assert mid1 == mid2
    assert moved2 == 0  # 第二次没动任何 mention


# ---------- AC-9: 撤销不存在的 ----------

def test_unmerge_not_found(svc):
    """AC-9: merge_id 不存在 → MERGE_NOT_FOUND"""
    with pytest.raises(PersonError) as exc:
        svc.unmerge("owner-1", "fake-merge-id")
    assert exc.value.code == "MERGE_NOT_FOUND"
