from __future__ import annotations

import re

import pytest

from app.knowledge.models import KnowledgeItem, KnowledgeTag
from tests.identity.conftest import TEST_OWNER_ID, login_authenticated, read_csrf
from tests.knowledge.test_knowledge import make_knowledge


def _form_key(html: str) -> str:
    match = re.search(r'name="form_key"[^>]*value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_create_source_tags_and_filter_web(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    page = identity_client.get("/knowledge")
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    record_page = identity_client.get("/record/knowledge")
    assert record_page.status_code == 200
    form_key = _form_key(record_page.text)
    response = identity_client.post("/knowledge", follow_redirects=False, data={
        "csrf_token": csrf, "form_key": form_key,
        "text": "Web 摘抄：坚持本身就是意义", "knowledge_type": "BOOK_EXCERPT",
        "origin_class": "EXTERNAL_CONTENT", "tags": "坚持,成长",
        "author": "", "title": "", "reference": "", "source_version": "",
        "location": "", "note": "",
    })
    assert response.status_code == 303, response.text
    with identity_session_factory() as session:
        item = session.query(KnowledgeItem).one()
        item_id = item.id
        assert item.source_status == "UNKNOWN"
    page = identity_client.get("/knowledge?q=坚持&type=BOOK_EXCERPT&tag=坚持")
    assert page.status_code == 200
    assert "Web 摘抄：坚持本身就是意义" in page.text
    csrf = read_csrf(page.text)
    response = identity_client.post(f"/knowledge/{item_id}/source", data={
        "csrf_token": csrf, "author": "合成作者", "title": "合成书名",
        "reference": "合成出版社", "source_version": "第一版",
        "location": "第 1 页", "note": "仅测试", "confirm_unknown": "yes",
    }, follow_redirects=False)
    assert response.status_code == 303
    with identity_session_factory() as session:
        item = session.get(KnowledgeItem, item_id)
        assert item.source_author == "合成作者"
        assert item.source_status == "USER_CONFIRMED"
        from app.capture.models import SourceRecord

        record = session.get(SourceRecord, item.source_record_id)
        assert record.current_text == "Web 摘抄：坚持本身就是意义"


def test_backfill_existing_knowledge_record_requires_kind_owner_and_csrf(
    identity_client, identity_session_factory, initialized_owner
):
    from app.capture.service import CaptureService

    login_authenticated(identity_client)
    with identity_session_factory() as session:
        knowledge = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="已有知识记录但尚未建条目",
            form_key="backfill-knowledge", record_kind="KNOWLEDGE",
        )
        memory = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="普通记忆不能补建",
            form_key="backfill-memory", record_kind="MEMORY",
        )
        from tests.grants.factories import create_record

        other = create_record(session, "other-owner", text="他人知识", kind="KNOWLEDGE")
        knowledge_id, memory_id, other_id = knowledge.id, memory.id, other.id
        session.commit()

    removed = identity_client.get("/knowledge/backfill", follow_redirects=False)
    assert removed.status_code == 404
    page = identity_client.get("/organize/knowledge")
    assert page.status_code == 200
    assert "已有知识记录但尚未建条目" in page.text
    assert "普通记忆不能补建" not in page.text
    csrf = read_csrf(page.text)
    response = identity_client.post(f"/organize/knowledge/{knowledge_id}/classify", data={
        "knowledge_type": "COPYWRITING", "origin_class": "EXTERNAL_CONTENT",
        "tags": "补建", "csrf_token": "invalid",
    }, follow_redirects=False)
    assert response.status_code == 403

    response = identity_client.post(f"/organize/knowledge/{memory_id}/classify", data={
        "knowledge_type": "COPYWRITING", "csrf_token": csrf,
    }, follow_redirects=False)
    assert response.status_code == 404
    response = identity_client.post(f"/organize/knowledge/{other_id}/classify", data={
        "knowledge_type": "COPYWRITING", "csrf_token": csrf,
    }, follow_redirects=False)
    assert response.status_code == 404

    response = identity_client.post(f"/organize/knowledge/{knowledge_id}/classify", data={
        "knowledge_type": "BOOK_EXCERPT", "origin_class": "EXTERNAL_CONTENT",
        "tags": "补建", "title": "合成书名", "author": "合成作者",
        "csrf_token": csrf,
    }, follow_redirects=False)
    assert response.status_code == 303
    with identity_session_factory() as session:
        item = session.query(KnowledgeItem).one()
        assert item.source_record_id == knowledge_id
        assert item.knowledge_type == "BOOK_EXCERPT"
        assert item.source_title == "合成书名"
        from app.capture.models import SourceRecord

        assert session.get(SourceRecord, knowledge_id).current_text == "已有知识记录但尚未建条目"
        assert session.query(KnowledgeItem).filter_by(source_record_id=memory_id).count() == 0

    response = identity_client.post(f"/organize/knowledge/{knowledge_id}/classify", data={
        "knowledge_type": "COPYWRITING", "csrf_token": csrf,
    }, follow_redirects=False)
    assert response.status_code == 400
    with identity_session_factory() as session:
        assert session.query(KnowledgeItem).count() == 1


def test_existing_knowledge_item_cannot_change_source_kind_via_metadata_web(
    identity_client, identity_session_factory, initialized_owner
):
    from app.capture.models import SourceRecord
    from tests.knowledge.test_knowledge import make_knowledge

    _item_id, record_id = make_knowledge(
        identity_session_factory, TEST_OWNER_ID, text="禁止改成人生记忆的合成知识"
    )
    csrf = login_authenticated(identity_client)
    page = identity_client.get(f"/records/{record_id}")
    assert page.status_code == 200
    memory_option = re.search(r'<option value="MEMORY"[^>]*>', page.text)
    assert memory_option is not None and "disabled" in memory_option.group(0)
    with identity_session_factory() as session:
        version = session.get(SourceRecord, record_id).version

    for target in ("MEMORY", "UNCLASSIFIED"):
        response = identity_client.post(
            f"/records/{record_id}/metadata", follow_redirects=False,
            data={
                "csrf_token": csrf, "expected_version": str(version),
                "record_kind": target, "privacy_level": "NORMAL",
                "event_time_precision": "UNKNOWN",
                "event_time_value": "", "event_time_text": "",
            },
        )
        assert response.status_code == 409
        assert "KNOWLEDGE_KIND_LOCKED" in response.text
        with identity_session_factory() as session:
            record = session.get(SourceRecord, record_id)
            assert record.record_kind == "KNOWLEDGE"
            assert record.version == version
            assert session.query(KnowledgeItem).filter_by(source_record_id=record_id).count() == 1


def test_knowledge_record_without_item_can_still_change_kind(
    identity_client, identity_session_factory, initialized_owner
):
    from app.capture.models import SourceRecord
    from app.capture.service import CaptureService

    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="尚未建立知识条目的普通知识记录",
            form_key="kind-without-item", record_kind="KNOWLEDGE",
        )
        record_id, version = record.id, record.version
        session.commit()
    csrf = login_authenticated(identity_client)
    response = identity_client.post(
        f"/records/{record_id}/metadata", follow_redirects=False,
        data={
            "csrf_token": csrf, "expected_version": str(version),
            "record_kind": "MEMORY", "privacy_level": "NORMAL",
            "event_time_precision": "UNKNOWN",
            "event_time_value": "", "event_time_text": "",
        },
    )
    assert response.status_code == 303
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).record_kind == "MEMORY"
        assert session.query(KnowledgeItem).filter_by(source_record_id=record_id).count() == 0












def test_knowledge_type_and_origin_can_be_corrected_without_touching_content(
    identity_client, identity_session_factory, initialized_owner
):
    from app.capture.models import SourceRecord
    from app.knowledge.service import KnowledgeSourceInput

    item_id, record_id = make_knowledge(
        identity_session_factory, TEST_OWNER_ID, text="类型修正不影响正文的合成知识",
        knowledge_type="BOOK_EXCERPT", source=KnowledgeSourceInput(author="原作者"),
    )
    with identity_session_factory() as session:
        original_hash = session.get(SourceRecord, record_id).content_hash
        session.commit()

    csrf = login_authenticated(identity_client)
    page = identity_client.get("/organize/knowledge")
    assert f'action="/knowledge/{item_id}/classification"' in page.text
    assert f'action="/knowledge/{item_id}/source"' in page.text
    response = identity_client.post(
        f"/knowledge/{item_id}/classification", follow_redirects=False,
        data={
            "csrf_token": csrf, "knowledge_type": "LIFE_INSIGHT",
            "origin_class": "PERSONAL_SUMMARY",
        },
    )
    assert response.status_code == 303
    with identity_session_factory() as session:
        item = session.get(KnowledgeItem, item_id)
        assert item.knowledge_type == "LIFE_INSIGHT"
        assert item.origin_class == "PERSONAL_SUMMARY"
        assert item.source_author == "原作者"
        assert session.get(SourceRecord, record_id).content_hash == original_hash

    invalid = identity_client.post(
        f"/knowledge/{item_id}/classification", follow_redirects=False,
        data={
            "csrf_token": csrf, "knowledge_type": "COPYWRITING",
            "origin_class": "PERSONAL_SUMMARY",
        },
    )
    assert invalid.status_code == 400
    assert "KNOWLEDGE_ORIGIN_MISMATCH" in invalid.text
    with identity_session_factory() as session:
        assert session.get(KnowledgeItem, item_id).knowledge_type == "LIFE_INSIGHT"
        assert session.get(KnowledgeItem, item_id).origin_class == "PERSONAL_SUMMARY"


def test_knowledge_classification_rejects_other_owner_and_csrf(
    identity_client, identity_session_factory, initialized_owner
):
    from app.db.base import new_uuid, utc_now
    from tests.grants.factories import create_record

    _item_id, _record_id = make_knowledge(identity_session_factory, TEST_OWNER_ID)
    with identity_session_factory() as session:
        other_record = create_record(session, "other-owner", kind="KNOWLEDGE")
        other = KnowledgeItem(
            id=new_uuid(), owner_id="other-owner", source_record_id=other_record.id,
            knowledge_type="COPYWRITING", origin_class="EXTERNAL_CONTENT", source_status="UNKNOWN",
            review_status="CONFIRMED", created_at=utc_now(), updated_at=utc_now(),
        )
        session.add(other)
        other_id = other.id
        session.commit()
    csrf = login_authenticated(identity_client)
    bad_csrf = identity_client.post(
        f"/knowledge/{other_id}/classification",
        data={"csrf_token": "bad", "knowledge_type": "COPYWRITING", "origin_class": "EXTERNAL_CONTENT"},
    )
    assert bad_csrf.status_code == 403
    cross_owner = identity_client.post(
        f"/knowledge/{other_id}/classification",
        data={"csrf_token": csrf, "knowledge_type": "BOOK_EXCERPT", "origin_class": "EXTERNAL_CONTENT"},
    )
    assert cross_owner.status_code == 404
    with identity_session_factory() as session:
        assert session.get(KnowledgeItem, other_id).knowledge_type == "COPYWRITING"


def test_knowledge_search_keyword_limit_and_special_characters(
    identity_client, identity_session_factory, initialized_owner
):
    from app.knowledge.service import KnowledgeError, KnowledgeService

    make_knowledge(identity_session_factory, TEST_OWNER_ID, text="普通知识正文")
    csrf = login_authenticated(identity_client)
    assert csrf
    matched = identity_client.get("/knowledge", params={"q": "普通知识"})
    assert matched.status_code == 200 and "普通知识正文" in matched.text
    at_limit = identity_client.get("/knowledge", params={"q": "字" * 200})
    assert at_limit.status_code == 200

    # 校验必须先于任何 ORM 查询；object() 不是可用数据库会话。
    with pytest.raises(KnowledgeError) as caught:
        KnowledgeService(object()).search(TEST_OWNER_ID, keyword="字" * 201)
    assert caught.value.code == "KNOWLEDGE_QUERY_TOO_LONG"

    for query in ("字" * 201, "字" * 5000):
        response = identity_client.get("/knowledge", params={"q": query})
        assert response.status_code == 400
        assert "知识搜索关键词最多 200 个字符" in response.text
        assert "KNOWLEDGE_QUERY_TOO_LONG" in response.text
    for query in ("%_%_%_", "' OR 1=1 --"):
        response = identity_client.get("/knowledge", params={"q": query})
        assert response.status_code == 200
        assert "没有符合条件的" in response.text or "没有同时满足这些条件" in response.text
    with identity_session_factory() as session:
        assert session.query(KnowledgeItem).count() == 1


def test_knowledge_tag_and_source_limits_reject_without_partial_writes(
    identity_session_factory, initialized_owner
):
    from app.knowledge.service import KnowledgeError, KnowledgeService, KnowledgeSourceInput


    item_id, _ = make_knowledge(identity_session_factory, TEST_OWNER_ID)
    with identity_session_factory() as session:
        service = KnowledgeService(session)
        cases = [
            ([f"标签{i}" for i in range(31)], "KNOWLEDGE_TAG_TOO_MANY"),
            (["字" * 51], "KNOWLEDGE_TAG_INVALID"),
            (["", "   "], "KNOWLEDGE_TAG_INVALID"),
        ]
        for tags, code in cases:
            with pytest.raises(KnowledgeError) as caught:
                service.add_confirmed_tags(TEST_OWNER_ID, item_id, tags)
            assert caught.value.code == code
            session.rollback()
        with pytest.raises(KnowledgeError) as caught:
            service.update_source(
                TEST_OWNER_ID, item_id, KnowledgeSourceInput(note="字" * 501)
            )
        assert caught.value.code == "KNOWLEDGE_SOURCE_INVALID"
        session.rollback()
        item = service.get(TEST_OWNER_ID, item_id)
        assert item.source_note is None
        assert session.query(KnowledgeTag).filter_by(knowledge_item_id=item_id).count() == 0


def test_add_tags_rejects_bad_csrf_and_hides_missing_or_other_owner_item(
    identity_client, identity_session_factory, initialized_owner
):
    from app.knowledge.models import KnowledgeTag

    csrf = login_authenticated(identity_client)
    missing_id = str(__import__("uuid").uuid4())
    bad_csrf = identity_client.post(
        f"/knowledge/{missing_id}/tags",
        data={"csrf_token": "invalid", "tags": "不应写入"},
    )
    assert bad_csrf.status_code == 403
    response = identity_client.post(
        f"/knowledge/{missing_id}/tags",
        data={"csrf_token": csrf, "tags": "不应写入"},
    )
    # F8-1 已经负责人批准：知识条目不存在统一返回 404，而不是普通输入错误 400。
    assert response.status_code == 404
    with identity_session_factory() as session:
        assert session.query(KnowledgeTag).filter_by(name="不应写入").count() == 0














def test_knowledge_requires_login(identity_client):
    response = identity_client.get("/knowledge", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
