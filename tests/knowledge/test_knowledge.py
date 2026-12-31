from __future__ import annotations

import pytest

from app.capture.models import SourceRecord
from app.knowledge.models import KnowledgeItem, KnowledgeTag
from app.knowledge.service import KnowledgeError, KnowledgeService, KnowledgeSourceInput
from tests.grants.factories import create_record, create_test_policy


def make_knowledge(session_factory, owner_id, text="  摘抄：原文  ", **kwargs):
    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id, text=text, kind="KNOWLEDGE")
        item = KnowledgeService(session).create_from_record(
            owner_id, record.id,
            knowledge_type=kwargs.pop("knowledge_type", "BOOK_EXCERPT"), **kwargs,
        )
        session.commit()
        return item.id, record.id


def test_text_unchanged_unknown_source_and_origin_rules(session_factory, owner_id):
    item_id, record_id = make_knowledge(session_factory, owner_id,)
    with session_factory() as session:
        item = session.get(KnowledgeItem, item_id)
        record = session.get(SourceRecord, record_id)
        assert record.current_text == "  摘抄：原文  "
        assert item.source_status == "UNKNOWN"
        assert item.origin_class == "EXTERNAL_CONTENT"
        assert item.source_author is None
        assert session.query(KnowledgeTag).count() == 0
        with pytest.raises(KnowledgeError) as caught:
            KnowledgeService(session).create_from_record(
                owner_id, record_id, knowledge_type="LIFE_INSIGHT"
            )
        assert caught.value.code == "KNOWLEDGE_ALREADY_EXISTS"


def test_personal_experience_is_not_external_quote(session_factory, owner_id):
    item_id, _ = make_knowledge(session_factory, owner_id,
        knowledge_type="LIFE_INSIGHT", origin_class="PERSONAL_SUMMARY"
    )
    with session_factory() as session:
        assert session.get(KnowledgeItem, item_id).origin_class == "PERSONAL_SUMMARY"


def test_source_update_does_not_change_text_and_search_combines_filters(session_factory, owner_id):
    first, first_record = make_knowledge(session_factory, owner_id,
        text="关于坚持的书本摘抄", tags=["坚持", "成长"],
        source=KnowledgeSourceInput(author="作者甲", title="书甲"),
    )
    second, _ = make_knowledge(session_factory, owner_id,
        text="关于休息的个人经验", knowledge_type="LIFE_INSIGHT",
        origin_class="PERSONAL_SUMMARY", tags=["休息"],
    )
    with session_factory() as session:
        service = KnowledgeService(session)
        rows = service.search(owner_id, knowledge_type="BOOK_EXCERPT", tag="坚持", source="作者甲", keyword="坚持")
        assert [item.id for item, _record in rows] == [first]
        assert service.search(owner_id, tag="不存在") == []
        assert len(service.search(owner_id, keyword="经验")) == 1
        service.update_source(owner_id, first, KnowledgeSourceInput(author="作者乙", title="书乙"))
        session.commit()
        assert session.get(SourceRecord, first_record).current_text == "关于坚持的书本摘抄"
        assert service.search(owner_id, source="作者甲") == []
        assert len(service.search(owner_id, source="作者乙")) == 1


def test_candidate_tag_not_used_by_confirmed_search(session_factory, owner_id):
    item_id, _ = make_knowledge(session_factory, owner_id,)
    with session_factory() as session:
        from app.db.base import new_uuid, utc_now

        now = utc_now()
        session.add(KnowledgeTag(
            id=new_uuid(), knowledge_item_id=item_id, owner_id=owner_id,
            name="AI候选", status="CANDIDATE", origin="AI", created_at=now,
        ))
        session.commit()
        service = KnowledgeService(session)
        assert service.search(owner_id, tag="AI候选") == []
        service.add_confirmed_tags(owner_id, item_id, ["AI候选"])
        session.commit()
        assert len(service.search(owner_id, tag="AI候选")) == 1


def test_cross_owner_and_memory_cannot_become_knowledge(session_factory, owner_id):
    item_id, _ = make_knowledge(session_factory, owner_id,)
    with session_factory() as session:
        with pytest.raises(KnowledgeError) as caught:
            KnowledgeService(session).get("other", item_id)
        assert caught.value.code == "KNOWLEDGE_NOT_FOUND"
        memory = create_record(session, owner_id, kind="MEMORY")
        with pytest.raises(KnowledgeError) as caught:
            KnowledgeService(session).create_from_record(
                owner_id, memory.id, knowledge_type="COPYWRITING"
            )
        assert caught.value.code == "KNOWLEDGE_RECORD_IS_MEMORY"


def test_delete_source_removes_knowledge_and_tags(session_factory, owner_id, tmp_path):
    from app.deletion.service import DeletionScope, DeletionService

    item_id, record_id = make_knowledge(session_factory, owner_id,)
    with session_factory() as session:
        deletion = DeletionService(
            session, manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
        )
        deletion.execute(owner_id, DeletionScope("RECORDS", (record_id,)), "delete-knowledge")
        session.commit()
        assert session.query(KnowledgeItem).count() == 0
        assert session.query(KnowledgeTag).count() == 0
