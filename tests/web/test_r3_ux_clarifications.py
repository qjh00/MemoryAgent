from __future__ import annotations

import re
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.base import new_uuid, utc_now
from app.jobs.models import AnalysisJob
from app.styles.models import StyleCandidate, StyleRun
from tests.identity.conftest import TEST_OWNER_ID, login, read_csrf

FORM_KEY_RE = re.compile(r'name="form_key"[^>]*value="([^"]+)"')


def _csrf_page(client: TestClient, path: str) -> str:
    page = client.get(path)
    assert page.status_code == 200, page.text
    return read_csrf(page.text)


def _capture_post(client: TestClient, path: str, text: str, *, strict: bool = False):
    page = client.get(path)
    assert page.status_code == 200
    csrf = read_csrf(page.text)
    form_key = FORM_KEY_RE.search(page.text).group(1)
    data = {
        "csrf_token": csrf, "form_key": form_key, "text": text,
        "capture_kind": "daily" if path == "/" else path.rsplit("/", 1)[-1],
    }
    if strict:
        data["strict"] = "1"
    return client.post("/records", data=data, follow_redirects=False)


def _create_memory_record(session, *, text: str, category: str = "DAILY_NOTE", privacy: str = "NORMAL"):
    record = CaptureService(session).create_text_record(
        owner_id=TEST_OWNER_ID, text=text, form_key=f"ux-{new_uuid()}",
        record_kind="MEMORY", memory_category=category, privacy_level=privacy,
    )
    return record


def test_capture_links_and_strict_modal_clears_input(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    daily = identity_client.get("/")
    assert 'href="/organize/daily"' in daily.text and "去每日小记整理" in daily.text
    assert 'href="/organize/classify"' in daily.text  # 侧边导航保留消息分类入口
    assert "记录之后去哪里" in daily.text
    recall = identity_client.get("/record/recall")
    assert 'href="/organize/recall"' in recall.text and "去回忆拾取整理" in recall.text
    knowledge = identity_client.get("/record/knowledge")
    assert 'href="/organize/knowledge"' in knowledge.text and "去知识目录整理" in knowledge.text

    saved = _capture_post(identity_client, "/record/recall", "严格私密回忆正文", strict=True)
    assert saved.status_code == 303
    assert saved.headers["location"] == "/record/recall?strict_saved=1"
    page = identity_client.get("/record/recall?strict_saved=1")
    assert page.status_code == 200
    assert "该内容已放入隐私，请输入密码查看。" in page.text
    assert page.text.count("该内容已放入隐私，请输入密码查看。") == 1
    textarea = re.search(r'<textarea[^>]*id="record-text"[^>]*>(.*?)</textarea>', page.text, re.S)
    assert textarea is not None and textarea.group(1).strip() == ""

    with identity_session_factory() as session:
        record = session.scalars(select(SourceRecord).where(
            SourceRecord.current_text == "严格私密回忆正文"
        )).one()
        assert record.privacy_level == "STRICT"
        record_id = record.id
    assert "严格私密回忆正文" not in identity_client.get("/organize/recall").text
    assert "严格私密回忆正文" not in identity_client.get("/organize/classify").text
    assert "严格私密回忆正文" not in identity_client.get("/display/recall").text
    detail = identity_client.get(f"/records/{record_id}", follow_redirects=False)
    assert detail.status_code == 303
    assert detail.headers["location"] == "/manage/privacy?strict_blocked=1"
    blocked = identity_client.get("/manage/privacy?strict_blocked=1")
    assert "严格私密记录只保存在隐私管理中" in blocked.text
    assert "严格私密回忆正文" not in blocked.text
    delete_page = identity_client.get(f"/deletions/records/{record_id}")
    assert delete_page.status_code == 403
    assert "严格私密回忆正文" not in delete_page.text


def test_record_detail_split_nav_and_memory_category_hidden(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = _create_memory_record(session, text="详情原始正文", category="DAILY_NOTE")
        record_id = record.id
        session.commit()

    page = identity_client.get(f"/records/{record_id}")
    assert page.status_code == 200
    assert "原始记录" in page.text
    assert page.text.count("详情原始正文") == 1
    assert "记录日" in page.text
    assert "接收时间（UTC）" not in page.text
    assert "更新元数据" in page.text and "保存元数据" not in page.text
    assert "返回消息分类" not in page.text
    assert "每日小记整理" not in re.sub(r"<aside.*?</aside>", "", page.text, flags=re.S)
    aside = re.search(r'<aside.*?</aside>', page.text, re.S).group(0)
    assert '<a href="/organize/daily" aria-current="page">每日小记整理</a>' in aside
    assert '<a href="/organize/classify" aria-current="page">' not in aside
    assert "/static/record-metadata.js" in page.text
    assert identity_client.get("/static/record-metadata.js").status_code == 200

    csrf = read_csrf(page.text)
    saved = identity_client.post(f"/records/{record_id}/metadata", data={
        "csrf_token": csrf, "expected_version": 1,
        "record_kind": "KNOWLEDGE", "memory_category": "DAILY_NOTE",
        "privacy_level": "NORMAL", "event_time_precision": "UNKNOWN",
        "event_time_value": "", "event_time_text": "",
    }, follow_redirects=False)
    assert saved.status_code == 303
    with identity_session_factory() as session:
        record = session.get(SourceRecord, record_id)
        assert record.record_kind == "KNOWLEDGE"
        assert record.memory_category is None
    detail = identity_client.get(f"/records/{record_id}")
    assert "data-memory-category hidden" in detail.text
    detail_aside = re.search(r'<aside.*?</aside>', detail.text, re.S).group(0)
    assert '<a href="/organize/knowledge" aria-current="page">知识目录整理</a>' in detail_aside


def test_classify_page_simplified_and_inline_delete_manifest(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        capture = CaptureService(session)
        unclassified = capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="待分类普通正文", form_key="ux-class-1",
        )
        classified = capture.create_text_record(
            owner_id=TEST_OWNER_ID, text="已分类每日正文", form_key="ux-class-2",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        strict = _create_memory_record(
            session, text="待分类严格正文", privacy="STRICT",
        )
        unclassified_id, classified_id, strict_id = unclassified.id, classified.id, strict.id
        session.commit()

    page = identity_client.get("/organize/classify", params={
        "kind": "DAILY_NOTE", "privacy": "ONLY_STRICT", "record_date": "2099-01-01",
    })
    assert page.status_code == 200
    assert "待分类普通正文" in page.text
    assert "已分类每日正文" not in page.text
    assert "待分类严格正文" not in page.text
    for removed in ("快速前往", "删除数据", 'name="privacy"', 'name="kind"', 'name="record_date"', "筛选"):
        assert removed not in page.text, removed
    assert 'action="/organize/classify/' + unclassified_id + '/delete"' in page.text
    assert 'data-confirm="确定删除？"' in page.text
    assert "/static/confirm-delete.js" in page.text
    assert identity_client.get("/static/confirm-delete.js").status_code == 200

    csrf = read_csrf(page.text)
    no_csrf = identity_client.post(
        f"/organize/classify/{unclassified_id}/delete", data={"csrf_token": "bad"},
        follow_redirects=False,
    )
    assert no_csrf.status_code == 403
    strict_delete = identity_client.post(
        f"/organize/classify/{strict_id}/delete", data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert strict_delete.status_code == 303
    assert strict_delete.headers["location"] == "/organize/classify?delete_error=1"
    deleted = identity_client.post(
        f"/organize/classify/{unclassified_id}/delete", data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert deleted.status_code == 303
    assert deleted.headers["location"] == "/organize/classify?deleted=1"
    with identity_session_factory() as session:
        record = session.get(SourceRecord, unclassified_id)
        assert record.deleted_at is not None
        assert session.get(SourceRecord, strict_id).deleted_at is None
        assert session.get(SourceRecord, classified_id).deleted_at is None
    after = identity_client.get("/organize/classify?deleted=1")
    assert "记录已原地删除" in after.text
    assert "待分类普通正文" not in after.text


def test_daily_organize_cleanup_inline_confirm_status_and_candidates(
    identity_client: TestClient, identity_session_factory, initialized_owner, clock
) -> None:
    from tests.grants.factories import create_test_policy

    login(identity_client)
    with identity_session_factory() as session:
        create_test_policy(session, TEST_OWNER_ID)
        record = _create_memory_record(session, text="内联整理原始正文")
        record_id = record.id
        session.commit()

    page = identity_client.get("/organize/daily")
    assert page.status_code == 200
    for removed in (
        "去消息分类", "每日小记风格页", "去人物确认", "删除数据",
        "去消息分类", "分析/grants/preview",
    ):
        assert removed not in page.text, removed
    assert page.text.count(">生成风格候选</button>") == 1
    assert f'<select id="style-{record_id}" name="style">' in page.text
    for label in ("白描", "细腻", "幽默", "诗意", "简洁", "深沉", "含蓄", "温柔"):
        assert label in page.text
    assert 'class="record-scroll"' in page.text
    assert 'href="/records/' + record_id + '">详情与元数据</a>' in page.text
    assert "模型模式：" in page.text
    csrf = read_csrf(page.text)

    prepared = identity_client.post("/organize/daily/prepare", data={
        "csrf_token": csrf, "record_id": record_id, "action": "FACT_EXTRACT",
        "page": "1",
    }, follow_redirects=False)
    assert prepared.status_code == 303
    assert prepared.headers["location"].startswith("/organize/daily?")
    preview = identity_client.get(prepared.headers["location"])
    assert preview.status_code == 200
    assert "确认本次整理范围（尚未调用模型）" in preview.text
    assert "确认并加入队列" in preview.text
    assert "已自动排除，不参与本批打包" in preview.text
    hidden = {
        name: re.search(rf'name="{name}" type="hidden" value="([^"]+)"', preview.text).group(1)
        for name in ("grant_id", "fingerprint", "confirm_key", "job_key")
    }

    confirmed = identity_client.post("/organize/daily/confirm", data={
        "csrf_token": csrf, "record_id": record_id, "page": "1", **hidden,
    }, follow_redirects=False)
    assert confirmed.status_code == 303
    assert confirmed.headers["location"].startswith("/organize/daily?")
    assert "/analysis/jobs/" not in confirmed.headers["location"]
    status_page = identity_client.get(confirmed.headers["location"])
    assert status_page.status_code == 200
    assert 'data-job-action-label>提取事实/人物候选<' in status_page.text
    assert 'data-job-status-label>排队中<' in status_page.text
    assert "刷新状态" in status_page.text
    with identity_session_factory() as session:
        job = session.query(AnalysisJob).one()
        assert job.action == "FACT_EXTRACT"
        job.status = "SUCCEEDED"
        session.commit()
        job_id = job.id
    finished = identity_client.get(
        "/organize/daily", params={"inline_job": job_id, "inline_record": record_id}
    )
    assert 'data-job-action-label>提取事实/人物候选<' in finished.text
    assert 'data-job-status-label>完成<' in finished.text

    prepared_style = identity_client.post("/organize/daily/prepare", data={
        "csrf_token": csrf, "record_id": record_id, "action": "STYLE_REWRITE",
        "style": "YOUMO", "page": "1",
    }, follow_redirects=False)
    style_preview = identity_client.get(prepared_style.headers["location"])
    assert "风格：幽默" in style_preview.text
    style_hidden = {
        name: re.search(rf'name="{name}" type="hidden" value="([^"]+)"', style_preview.text).group(1)
        for name in ("grant_id", "fingerprint", "confirm_key", "job_key")
    }
    identity_client.post("/organize/daily/confirm", data={
        "csrf_token": csrf, "record_id": record_id, "page": "1", **style_hidden,
    }, follow_redirects=False)
    with identity_session_factory() as session:
        style_job = session.query(AnalysisJob).filter_by(action="STYLE_REWRITE").one()
        style_job_id = style_job.id
    from tests.styles.test_style_workflow import run_style

    run_style(identity_session_factory, "YOUMO", record_id, "内联整理原始正文", style_job_id)
    with identity_session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        candidate_id = candidate.id

    with_candidate = identity_client.get(
        "/organize/daily", params={"inline_job": style_job_id, "inline_record": record_id}
    )
    assert "风格候选（就在本卡片内核对、修改或采用）" in with_candidate.text
    assert "内联整理原始正文（风格候选）" in with_candidate.text
    assert f'action="/styles/{candidate_id}/edit"' in with_candidate.text
    edited = identity_client.post(f"/styles/{candidate_id}/edit", data={
        "csrf_token": csrf, "text": "内联修改后候选", "back": "daily", "inline": "1",
    }, follow_redirects=False)
    assert edited.status_code == 303
    assert edited.headers["location"] == f"/organize/daily#record-{record_id}"
    discarded = identity_client.post(f"/styles/{candidate_id}/discard", data={
        "csrf_token": csrf, "back": "daily", "inline": "1",
    }, follow_redirects=False)
    assert discarded.status_code == 303
    assert discarded.headers["location"] == f"/organize/daily#record-{record_id}"
    with identity_session_factory() as session:
        assert session.get(StyleCandidate, candidate_id).status == "DISCARDED"


def test_recall_organize_has_no_extra_buttons_and_knowledge_remove_delete(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _create_memory_record(session, text="回忆整理正文", category="RECALL")
        session.commit()
    recall = identity_client.get("/organize/recall")
    assert recall.status_code == 200
    for removed in ("去消息分类", "回忆拾取风格页", "去人物确认", "删除数据"):
        assert removed not in recall.text, removed
    assert 'class="record-scroll"' in recall.text
    assert "详情与元数据" in recall.text
    assert "详情（补充年月日与人物）" not in recall.text
    knowledge = identity_client.get("/organize/knowledge")
    assert knowledge.status_code == 200
    assert "删除数据（仅知识目录）" not in knowledge.text
    assert "/deletions?section=knowledge" not in knowledge.text


def test_strict_records_excluded_from_people_biography_and_exports(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from datetime import datetime, timezone

    from app.people.models import Person, PersonMention
    from app.review.models import CurrentArchive

    login(identity_client)
    with identity_session_factory() as session:
        record = _create_memory_record(session, text="严格人物回忆正文", category="RECALL", privacy="STRICT")
        person = Person(
            id=new_uuid(), owner_id=TEST_OWNER_ID, display_name="严格人物",
            identity_status="CONFIRMED", updated_at=utc_now(),
        )
        session.add(person)
        session.flush()
        session.add(PersonMention(
            id=new_uuid(), person_id=person.id, source_record_id=record.id,
            content_version=1, content_hash="a" * 64,
            start_offset=0, end_offset=2, mention_text="严格",
            status="CONFIRMED", created_at=utc_now(),
        ))
        session.add(CurrentArchive(
            id=new_uuid(), owner_id=TEST_OWNER_ID, source_record_id=record.id,
            current_text="严格已归档正文", event_time_json={}, uncertainty_json=[],
            source_content_hash="a" * 64, draft_version=1,
            confirmed_at=datetime(2026, 12, 13, tzinfo=timezone.utc),
            confirm_key="strict-archive-1",
        ))
        session.commit()
        record_id = record.id
    assert "严格人物回忆正文" not in identity_client.get("/life/people").text
    assert "严格已归档正文" not in identity_client.get("/life/biography").text
    assert identity_client.get(f"/deletions/records/{record_id}").status_code == 403
