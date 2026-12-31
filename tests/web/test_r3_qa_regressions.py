from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.base import new_uuid
from app.knowledge.models import KnowledgeItem
from app.review.models import CurrentArchive
from tests.identity.conftest import TEST_OWNER_ID, TEST_PASSWORD, login, read_csrf

FORM_KEY_RE = re.compile(r'name="form_key"[^>]*value="([^"]+)"')


def _capture_post(client: TestClient, *, text: str, capture_kind: str = "daily"):
    page = client.get("/")
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    form_key = FORM_KEY_RE.search(page.text).group(1)
    return client.post("/records", data={
        "csrf_token": csrf, "form_key": form_key,
        "text": text, "capture_kind": capture_kind,
    }, follow_redirects=False)


def test_qa_all_fifteen_navigation_entries_and_mobile_bottom_nav(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)
    entries = (
        "/", "/record/recall", "/record/knowledge",
        "/organize/classify", "/organize/daily", "/organize/recall", "/organize/knowledge",
        "/life/people", "/life/biography",
        "/display/daily", "/display/recall", "/display/knowledge",
        "/exports", "/manage/privacy", "/manage/security",
    )
    for path in entries:
        response = identity_client.get(path)
        assert response.status_code == 200, path
    page = identity_client.get("/").text
    for group in ("记录", "整理", "人生", "展示", "管理"):
        assert f'<p class="nav-group-label">{group}</p>' in page
    bottom = re.search(r'<nav class="bottom-nav".*?</nav>', page, re.S)
    assert bottom is not None
    assert len(re.findall(r'<a href="[^"]+"', bottom.group(0))) == 5
    for label in ("记录", "整理", "人生", "展示", "管理"):
        assert f"<span>{label}</span>" in bottom.group(0)


def test_qa_capture_validation_status_and_invalid_kind(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    blank = _capture_post(identity_client, text="   ")
    assert blank.status_code == 400
    forged = _capture_post(identity_client, text="伪造类型不应保存", capture_kind="evil")
    assert forged.status_code == 400
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(SourceRecord)) == 0


def test_qa_knowledge_organize_has_no_global_search_and_rejects_non_book_source(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        service = CaptureService(session)
        life_record = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="QA 人生感悟待分类", form_key="qa-life-1",
            record_kind="KNOWLEDGE",
        )
        book_record = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="QA 书籍摘抄待分类", form_key="qa-book-1",
            record_kind="KNOWLEDGE",
        )
        life_id, book_id = life_record.id, book_record.id
        session.commit()
    page = identity_client.get("/organize/knowledge")
    assert page.status_code == 200
    assert "查找知识" not in page.text
    assert 'name="q"' not in page.text
    assert 'id="new-knowledge"' not in page.text
    csrf = read_csrf(page.text)

    rejected = identity_client.post(f"/organize/knowledge/{life_id}/classify", data={
        "csrf_token": csrf, "knowledge_type": "LIFE_INSIGHT",
        "title": "不应接受的来源", "author": "不应接受的作者",
    }, follow_redirects=False)
    assert rejected.status_code == 400
    assert "KNOWLEDGE_SOURCE_NOT_ALLOWED" in rejected.text
    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(KnowledgeItem)) == 0

    created = identity_client.post(f"/organize/knowledge/{life_id}/classify", data={
        "csrf_token": csrf, "knowledge_type": "LIFE_INSIGHT",
    }, follow_redirects=False)
    assert created.status_code == 303
    book = identity_client.post(f"/organize/knowledge/{book_id}/classify", data={
        "csrf_token": csrf, "knowledge_type": "BOOK_EXCERPT",
        "title": "应接受的书名", "author": "应接受的作者",
    }, follow_redirects=False)
    assert book.status_code == 303
    with identity_session_factory() as session:
        life_item = session.scalars(select(KnowledgeItem).where(
            KnowledgeItem.source_record_id == life_id
        )).one()
        book_item = session.scalars(select(KnowledgeItem).where(
            KnowledgeItem.source_record_id == book_id
        )).one()
        life_item_id, book_item_id = life_item.id, book_item.id
        assert life_item.source_title is None and life_item.source_author is None
        assert book_item.source_title == "应接受的书名"

    detail = identity_client.get(f"/organize/knowledge?item_id={life_item_id}")
    assert f'action="/knowledge/{life_item_id}/source"' not in detail.text
    assert "只有书籍摘抄可以填写来源" in detail.text
    edit_life = identity_client.post(f"/knowledge/{life_item_id}/source", data={
        "csrf_token": csrf, "title": "非书籍不应保存来源",
    }, follow_redirects=False)
    assert edit_life.status_code == 400
    assert "KNOWLEDGE_SOURCE_NOT_ALLOWED" in edit_life.text
    book_detail = identity_client.get(f"/organize/knowledge?item_id={book_item_id}")
    assert f'action="/knowledge/{book_item_id}/source"' in book_detail.text


def test_qa_display_labels_and_biography_detail_link(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="QA 未整理原话", form_key="qa-daily-1",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        archived = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="QA 已归档原话", form_key="qa-daily-2",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        archived_id = archived.id
        session.add(CurrentArchive(
            id=new_uuid(), owner_id=TEST_OWNER_ID, source_record_id=archived.id,
            current_text="QA 当前确认版正文", event_time_json={}, uncertainty_json=[],
            source_content_hash=archived.content_hash, draft_version=1,
            confirmed_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
            confirm_key="qa-confirm-1",
        ))
        session.commit()
    display = identity_client.get("/display/daily")
    assert display.status_code == 200
    assert "未整理原话" in display.text
    assert "当前确认版" in display.text
    biography = identity_client.get("/life/biography")
    assert biography.status_code == 200
    assert "QA 当前确认版正文" in biography.text
    assert f'href="/archives/{archived_id}"' in biography.text


def test_qa_privacy_unstrict_rejects_normal_and_sets_no_store(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        service = CaptureService(session)
        normal = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="普通记录正文", form_key="qa-priv-normal"
        )
        strict = service.create_text_record(
            owner_id=TEST_OWNER_ID, text="严格私密正文", form_key="qa-priv-strict",
            privacy_level="STRICT",
        )
        normal_id, normal_version = normal.id, normal.version
        strict_id = strict.id
        session.commit()
    page = identity_client.get("/manage/privacy")
    assert page.headers.get("cache-control") == "no-store"
    assert "严格私密正文" not in page.text
    csrf = read_csrf(page.text)

    locked_rejected = identity_client.post(
        f"/manage/privacy/{normal_id}/unstrict",
        data={
            "csrf_token": csrf,
            "expected_version": normal_version,
            "confirm_unstrict": "on",
        },
        follow_redirects=False,
    )
    assert locked_rejected.status_code == 403

    unlock = identity_client.post("/manage/privacy/unlock", data={
        "csrf_token": csrf, "password": TEST_PASSWORD,
    }, follow_redirects=False)
    assert unlock.status_code == 303
    unlocked_page = identity_client.get("/manage/privacy")
    assert unlocked_page.headers.get("cache-control") == "no-store"
    assert "严格私密正文" in unlocked_page.text
    unlocked_csrf = read_csrf(unlocked_page.text)

    rejected = identity_client.post(
        f"/manage/privacy/{normal_id}/unstrict",
        data={
            "csrf_token": unlocked_csrf,
            "expected_version": normal_version,
            "confirm_unstrict": "on",
        },
        follow_redirects=False,
    )
    assert rejected.status_code == 404
    with identity_session_factory() as session:
        assert session.get(SourceRecord, normal_id).privacy_level == "NORMAL"


def test_qa_reclassify_preserves_candidate_event_time_status(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="候选事件时间记录", form_key="qa-event-1",
            event_time_precision="DATE", event_time_value="2026-12-01",
        )
        record.event_time_status = "CANDIDATE"
        record_id = record.id
        session.commit()
    login(identity_client)
    page = identity_client.get("/organize/classify")
    csrf = read_csrf(page.text)
    response = identity_client.post(f"/organize/classify/{record_id}", data={
        "csrf_token": csrf, "target": "RECALL", "expected_version": 1,
    }, follow_redirects=False)
    assert response.status_code == 303
    with identity_session_factory() as session:
        updated = session.get(SourceRecord, record_id)
        assert updated.memory_category == "RECALL"
        assert updated.event_time_precision == "DATE"
        assert updated.event_time_value == "2026-12-01"
        assert updated.event_time_status == "CANDIDATE"
