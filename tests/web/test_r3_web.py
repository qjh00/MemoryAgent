from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.base import new_uuid
from app.identity.service import IdentityService
from app.knowledge.service import KnowledgeService
from app.people.models import Person, PersonMention
from app.people.service import PersonService
from app.review.models import CurrentArchive
from tests.identity.conftest import (
    TEST_OWNER_ID,
    TEST_PASSWORD,
    login,
    read_csrf,
)

FORM_KEY_RE = re.compile(r'name="form_key"[^>]*value="([^"]+)"')


def _auth_login(client: TestClient) -> str:
    login(client)
    page = client.get("/manage/security")
    return read_csrf(page.text)


def _capture(client: TestClient, path: str, text: str, *, strict: bool = False):
    page = client.get(path)
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    match = FORM_KEY_RE.search(page.text)
    assert match is not None
    data = {
        "csrf_token": csrf, "form_key": match.group(1),
        "text": text, "capture_kind": path.rsplit("/", 1)[-1] if path != "/" else "daily",
    }
    if strict:
        data["strict"] = "1"
    return client.post("/records", data=data, follow_redirects=False)


def test_three_capture_pages_store_typed_records(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    r1 = _capture(identity_client, "/", "今天的每日小记")
    r2 = _capture(identity_client, "/record/recall", "想起小时候的夏天")
    r3 = _capture(identity_client, "/record/knowledge", "一句摘抄")
    assert r1.headers["location"] == "/?created=1"
    assert r2.headers["location"] == "/record/recall?created=1"
    assert r3.headers["location"] == "/record/knowledge?created=1"
    with identity_session_factory() as session:
        rows = {
            r.current_text: (r.record_kind, r.memory_category)
            for r in session.scalars(select(SourceRecord)).all()
        }
    assert rows == {
        "今天的每日小记": ("MEMORY", "DAILY_NOTE"),
        "想起小时候的夏天": ("MEMORY", "RECALL"),
        "一句摘抄": ("KNOWLEDGE", None),
    }


def test_classify_flow_and_scope_guards(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="待分类", form_key="r3-classify-1",
        )
        record_id = record.id
        session.commit()
    page = identity_client.get("/organize/classify")
    csrf = read_csrf(page.text)
    assert "待分类" in page.text
    bad_csrf = identity_client.post(
        f"/organize/classify/{record_id}",
        data={"csrf_token": "bad", "target": "RECALL", "expected_version": 1},
        follow_redirects=False,
    )
    assert bad_csrf.status_code == 403
    bad_target = identity_client.post(
        f"/organize/classify/{record_id}",
        data={"csrf_token": csrf, "target": "MEMORY", "expected_version": 1},
        follow_redirects=False,
    )
    assert bad_target.status_code == 400
    ok = identity_client.post(
        f"/organize/classify/{record_id}",
        data={"csrf_token": csrf, "target": "RECALL", "expected_version": 1},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    stale = identity_client.post(
        f"/organize/classify/{record_id}",
        data={"csrf_token": csrf, "target": "KNOWLEDGE", "expected_version": 1},
        follow_redirects=False,
    )
    assert stale.status_code == 409
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
        assert (record.record_kind, record.memory_category, record.version) == (
            "MEMORY", "RECALL", 2
        )
    recall_page = identity_client.get("/organize/recall")
    assert "待分类" in recall_page.text
    assert "详情与元数据" in recall_page.text
    assert "/deletions?section=recall" not in recall_page.text
    assert "删除数据" not in recall_page.text
    daily_page = identity_client.get("/organize/daily")
    assert "待分类" not in daily_page.text


def test_display_search_filters_and_read_only(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        capture = CaptureService(session)
        daily = capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="每日原话共同词", form_key="r3-display-1",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="回忆事件日共同词", form_key="r3-display-2",
            record_kind="MEMORY", memory_category="RECALL",
            event_time_precision="DATE", event_time_value="2010-05-01",
        )
        capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="回忆未知时间共同词", form_key="r3-display-3",
            record_kind="MEMORY", memory_category="RECALL",
        )
        capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="回忆模糊共同词", form_key="r3-display-4",
            record_kind="MEMORY", memory_category="RECALL",
            event_time_precision="FUZZY", event_time_text="大概是那时候",
        )
        archive = CurrentArchive(
            id=new_uuid(), owner_id=TEST_OWNER_ID, source_record_id=daily.id,
            current_text="档案正文共同词", event_time_json={}, uncertainty_json=[],
            source_content_hash=daily.content_hash, draft_version=1,
            confirmed_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
            confirm_key="r3-confirm-1",
        )
        session.add(archive)
        session.commit()

    page = identity_client.get("/display/daily", params={"q": "共同词"})
    assert page.status_code == 200
    assert "档案正文共同词" in page.text
    assert "只读回看每日小记" in page.text
    assert not re.search(r'<form[^>]+method="post"(?![^>]+action="/logout")', page.text)
    filtered = identity_client.get(
        "/display/daily", params={"date_from": "2099-01-01"}
    )
    assert "每日原话共同词" not in filtered.text
    too_long = identity_client.get("/display/daily", params={"q": "字" * 201})
    assert too_long.status_code == 400
    invalid = identity_client.get("/display/daily", params={"date_from": "2026-02-30"})
    assert invalid.status_code == 422

    recall_page = identity_client.get("/display/recall", params={"q": "共同词"})
    assert recall_page.status_code == 200
    dated = identity_client.get(
        "/display/recall",
        params={"q": "共同词", "event_from": "2010-05-01", "event_to": "2010-05-31"},
    )
    assert "回忆事件日共同词" in dated.text
    assert "回忆未知时间共同词" not in dated.text
    assert "回忆模糊共同词" not in dated.text
    all_recall = identity_client.get("/display/recall", params={"q": "共同词"})
    assert all_recall.text.index("回忆事件日共同词") < all_recall.text.index("回忆未知时间共同词")
    assert all_recall.text.index("回忆事件日共同词") < all_recall.text.index("回忆模糊共同词")


def test_knowledge_display_filters_and_labels(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.knowledge.models import KnowledgeItem

    login(identity_client)
    with identity_session_factory() as session:
        service = KnowledgeService(session)
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="书籍摘抄正文", form_key="r3-kd-1",
            record_kind="KNOWLEDGE",
        )
        from app.knowledge.service import KnowledgeSourceInput

        item = service.create_from_record(
            TEST_OWNER_ID, record.id, knowledge_type="BOOK_EXCERPT",
            source=KnowledgeSourceInput(title="合成书名", author="合成作者"),
            tags=["成长"],
        )
        service.add_confirmed_tags(TEST_OWNER_ID, item.id, ["成长"])
        session.commit()
    page = identity_client.get("/display/knowledge", params={"type": "BOOK_EXCERPT"})
    assert page.status_code == 200
    assert "书籍摘抄正文" in page.text
    assert "书籍摘抄" in page.text and "合成书名" in page.text
    assert "只读回看知识目录" in page.text
    assert not re.search(r'<form[^>]+method="post"(?![^>]+action="/logout")', page.text)
    other = identity_client.get("/display/knowledge", params={"type": "LIFE_INSIGHT"})
    assert "书籍摘抄正文" not in other.text
    by_tag = identity_client.get("/display/knowledge", params={"tag": "成长"})
    assert "书籍摘抄正文" in by_tag.text
    bad_type = identity_client.get("/display/knowledge", params={"type": "QUOTE"})
    assert bad_type.status_code in (400, 422)


def test_privacy_manage_unlock_once_and_path_unstrict(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="STRICT_SECRET_TEXT", form_key="r3-priv-1",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
            privacy_level="STRICT",
        )
        record_id, version = record.id, record.version
        normal = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="普通内容", form_key="r3-priv-2",
        )
        normal_id = normal.id
        session.commit()

    page = identity_client.get("/manage/privacy")
    assert page.status_code == 200
    assert "STRICT_SECRET_TEXT" not in page.text
    csrf = read_csrf(page.text)

    wrong = identity_client.post("/manage/privacy/unlock", data={
        "csrf_token": csrf, "password": "wrong-password",
    })
    assert wrong.status_code == 401
    assert "密码不正确" in wrong.text
    assert "STRICT_SECRET_TEXT" not in wrong.text

    unlocked = identity_client.post("/manage/privacy/unlock", data={
        "csrf_token": csrf, "password": TEST_PASSWORD,
    }, follow_redirects=False)
    assert unlocked.status_code == 303
    unlocked_page = identity_client.get("/manage/privacy")
    assert "STRICT_SECRET_TEXT" in unlocked_page.text
    unlocked_csrf = read_csrf(unlocked_page.text)

    not_strict = identity_client.post(
        f"/manage/privacy/{normal_id}/unstrict",
        data={
            "csrf_token": unlocked_csrf, "expected_version": 1,
            "confirm_unstrict": "on",
        },
        follow_redirects=False,
    )
    assert not_strict.status_code == 404
    with identity_session_factory() as session:
        assert session.get(SourceRecord, normal_id).privacy_level == "NORMAL"

    no_confirm = identity_client.post(
        f"/manage/privacy/{record_id}/unstrict",
        data={"csrf_token": unlocked_csrf, "expected_version": version},
        follow_redirects=False,
    )
    assert no_confirm.status_code == 400
    unstrict = identity_client.post(
        f"/manage/privacy/{record_id}/unstrict",
        data={
            "csrf_token": unlocked_csrf, "expected_version": version,
            "confirm_unstrict": "on",
        },
        follow_redirects=False,
    )
    assert unstrict.status_code == 303
    assert unstrict.headers["location"] == "/manage/privacy"
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).privacy_level == "NORMAL"


def test_security_change_password_policy_and_session_revocation(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    page = identity_client.get("/manage/security")
    assert "3 小时" in page.text
    csrf = read_csrf(page.text)
    mismatch = identity_client.post("/manage/security/password", data={
        "csrf_token": csrf, "current_password": TEST_PASSWORD,
        "new_password": "new-long-password-123456", "confirm_password": "different-password-123",
    })
    assert mismatch.status_code == 422
    wrong_current = identity_client.post("/manage/security/password", data={
        "csrf_token": csrf, "current_password": "wrong-password",
        "new_password": "new-long-password-123456", "confirm_password": "new-long-password-123456",
    })
    assert wrong_current.status_code == 401
    too_short = identity_client.post("/manage/security/password", data={
        "csrf_token": csrf, "current_password": TEST_PASSWORD,
        "new_password": "short", "confirm_password": "short",
    })
    assert too_short.status_code == 422
    changed = identity_client.post("/manage/security/password", data={
        "csrf_token": csrf, "current_password": TEST_PASSWORD,
        "new_password": "new-long-password-123456",
        "confirm_password": "new-long-password-123456",
    }, follow_redirects=False)
    assert changed.status_code == 303
    # 当前会话仍可访问受保护页面
    assert identity_client.get("/manage/security").status_code == 200
    with identity_session_factory() as session:
        service = IdentityService(session)
        assert service.verify_credentials("new-long-password-123456") == TEST_OWNER_ID
        assert service.verify_credentials(TEST_PASSWORD) is None


def test_manual_person_profile_fields_and_scope(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    new_page = identity_client.get("/life/people/new")
    csrf = read_csrf(new_page.text)
    form_key_match = FORM_KEY_RE.search(new_page.text)
    assert form_key_match is not None
    form_key = form_key_match.group(1)
    bad = identity_client.post("/life/people", data={
        "csrf_token": csrf, "form_key": form_key,
        "display_name": "合成人物", "gender": "UNKNOWN_VALUE",
    })
    assert bad.status_code == 400
    created = identity_client.post("/life/people", data={
        "csrf_token": csrf, "form_key": form_key,
        "display_name": "合成人物", "gender": "FEMALE",
        "relationship_category": "FRIEND", "relationship": "朋友",
        "birthday_year": "1991", "birthday_month": "02", "birthday_day": "03",
        "zodiac": "水瓶座", "personality": "安静", "phone": "13800000000",
    }, follow_redirects=False)
    assert created.status_code == 303
    with identity_session_factory() as session:
        person = session.scalars(select(Person).where(
            Person.owner_id == TEST_OWNER_ID, Person.display_name == "合成人物"
        )).one()
        assert person.identity_status == "CONFIRMED"
        assert person.phone == "13800000000"
        assert person.gender == "FEMALE"
        person_id = person.id
    selected = identity_client.get(f"/life/people/{person_id}")
    assert selected.status_code == 200
    assert "合成人物" in selected.text and "13800000000" in selected.text
    csrf2 = read_csrf(selected.text)
    profile_form_key_match = FORM_KEY_RE.search(selected.text)
    assert profile_form_key_match is not None
    saved = identity_client.post(f"/life/people/{person_id}/profile", data={
        "csrf_token": csrf2,
        "form_key": profile_form_key_match.group(1),
        "display_name": "合成人物", "gender": "FEMALE",
        "relationship_category": "FRIEND", "relationship": "老朋友",
        "birthday_year": "1991", "birthday_month": "02", "birthday_day": "03",
        "zodiac": "水瓶座", "personality": "安静", "phone": "13900000000",
    }, follow_redirects=False)
    assert saved.status_code == 303
    with identity_session_factory() as session:
        person = session.get(Person, person_id)
        assert person.relationship == "老朋友" and person.phone == "13900000000"


def test_biography_year_timeline_and_date_filter(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        capture = CaptureService(session)
        for index, (precision, value, text) in enumerate((
            ("DATE", "2024-06-01", "2024年事件回忆"),
            ("UNKNOWN", None, "2023年记录日回忆"),
        )):
            record = capture.create_text_record(
                owner_id=TEST_OWNER_ID, text=text, form_key=f"r3-timeline-{index}",
                record_kind="MEMORY", memory_category="RECALL",
                event_time_precision=precision, event_time_value=value,
            )
            if index == 1:
                record.record_date = "2023-03-04"
            session.add(CurrentArchive(
                id=new_uuid(), owner_id=TEST_OWNER_ID, source_record_id=record.id,
                current_text=text, event_time_json={}, uncertainty_json=[],
                source_content_hash=record.content_hash, draft_version=1,
                confirmed_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
                confirm_key=f"r3-tl-confirm-{index}",
            ))
            session.flush()
        session.commit()
    page = identity_client.get("/life/biography")
    assert page.status_code == 200
    assert "2024 年" in page.text and "2023 年" in page.text
    assert page.text.index("2024 年") < page.text.index("2023 年")
    assert "2024年事件回忆" in page.text and "2023年记录日回忆" in page.text
    only_2024 = identity_client.get("/life/biography", params={"year": "2024"})
    assert "2024年事件回忆" in only_2024.text
    assert "2023年记录日回忆" not in only_2024.text
    ranged = identity_client.get(
        "/life/biography", params={"date_from": "2024-01-01", "date_to": "2024-12-31"}
    )
    assert "2024年事件回忆" in ranged.text
    assert "2023年记录日回忆" not in ranged.text
    assert identity_client.get("/life/biography", params={"year": "20x4"}).status_code == 400
    assert identity_client.get("/life/biography", params={"date_from": "2024-02-30"}).status_code == 400
    assert not re.search(r'<form[^>]+method="post"(?![^>]+action="/logout")', page.text)


def test_export_zip_includes_related_and_manual_persons_with_phone(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = CaptureService(session).create_text_record(
            owner_id=TEST_OWNER_ID, text="导出人物关联记录", form_key="r3-exp-1",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        related = PersonService(session).create_manual(
            TEST_OWNER_ID, "关联人物", relationship="朋友", phone="13700000000"
        )
        session.add(PersonMention(
            id=new_uuid(), person_id=related.id, source_record_id=record.id,
            content_version=record.version, content_hash=record.content_hash,
            start_offset=0, end_offset=4, mention_text="关联人物",
            status="CONFIRMED", created_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
            reviewed_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
        ))
        PersonService(session).create_manual(
            TEST_OWNER_ID, "手工无来源人物", phone="13600000000"
        )
        record_id = record.id
        session.commit()
    page = identity_client.get("/exports")
    csrf = read_csrf(page.text)
    preview = identity_client.post("/exports/preview", data={
        "csrf_token": csrf, "scope_type": "RECORDS", "record_ids": record_id,
    })
    assert preview.status_code == 200
    csrf2 = read_csrf(preview.text)
    created = identity_client.post("/exports", data={
        "csrf_token": csrf2, "scope_type": "RECORDS", "record_ids": record_id,
        "idempotency_key": "r3-export-idem-1", "confirmation": "yes",
    }, follow_redirects=False)
    assert created.status_code == 303
    export_id = created.headers["location"].rstrip("/").split("/")[-1]
    detail = identity_client.get(f"/exports/{export_id}")
    csrf3 = read_csrf(detail.text)
    response = identity_client.post(
        f"/exports/{export_id}/download", data={"csrf_token": csrf3}
    )
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["schema_version"] == "memory-export-v2"
        assert manifest["person_count"] == 2
        persons_index = json.loads(zf.read("persons/index.json"))
        names = {entry["display_name"]: entry for entry in persons_index["entries"]}
        assert names["关联人物"]["phone"] == "13700000000"
        assert names["关联人物"]["mention_record_ids"] == [record_id]
        assert names["手工无来源人物"]["phone"] == "13600000000"
        assert names["手工无来源人物"]["profile_source"] == "MANUAL"
        assert "13700000000" in zf.read("persons/001.md").decode("utf-8")
