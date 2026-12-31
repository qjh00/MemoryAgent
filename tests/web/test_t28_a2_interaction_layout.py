from __future__ import annotations

import re
import uuid

from fastapi.testclient import TestClient

from app.capture.service import CaptureService
from tests.identity.conftest import TEST_OWNER_ID, login, read_csrf


def _create_record(session, *, text: str, **kwargs):
    return CaptureService(session).create_text_record(
        owner_id=TEST_OWNER_ID,
        text=text,
        form_key=f"t28-a2-{uuid.uuid4().hex}",
        **kwargs,
    )


def test_ui_classify_01_three_target_actions_share_horizontal_bar(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _create_record(session, text="T28 待分类横排记录")
        session.commit()

    page = identity_client.get("/organize/classify")
    assert page.status_code == 200
    start = page.text.index('class="classify-target-bar"')
    card_end = page.text.index("</article>", start)
    bar = page.text[start:card_end]

    assert bar.count("<form") == 3
    for target in ("DAILY_NOTE", "RECALL", "KNOWLEDGE"):
        assert f'name="target" type="hidden" value="{target}"' in bar
    assert 'name="expected_version" type="hidden"' in bar
    assert 'name="csrf_token" type="hidden"' in bar


def test_ui_inline_01_extract_and_style_controls_share_toolbar_on_daily_and_recall(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _create_record(
            session, text="T28 每日小记工具行",
            record_kind="MEMORY", memory_category="DAILY_NOTE",
        )
        _create_record(
            session, text="T28 回忆拾取工具行",
            record_kind="MEMORY", memory_category="RECALL",
        )
        session.commit()

    for path, text in (
        ("/organize/daily", "T28 每日小记工具行"),
        ("/organize/recall", "T28 回忆拾取工具行"),
    ):
        page = identity_client.get(path)
        assert page.status_code == 200
        assert text in page.text
        start = page.text.index('class="ai-toolbar"')
        end = page.text.index("</div>", page.text.index("生成风格候选", start))
        toolbar = page.text[start:end]
        assert "提取人物/事实" in toolbar
        assert 'name="action" type="hidden" value="FACT_EXTRACT"' in toolbar
        assert 'name="style"' in toolbar
        assert "生成风格候选" in toolbar
        assert "白描" in toolbar and "温柔" in toolbar


def test_ui_inline_02_preview_compacts_primary_text_and_collapses_audit(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from tests.grants.factories import create_test_policy

    login(identity_client)
    with identity_session_factory() as session:
        create_test_policy(session, TEST_OWNER_ID)
        record = _create_record(
            session,
            text="T28 紧凑候选确认面板",
            record_kind="MEMORY",
            memory_category="DAILY_NOTE",
        )
        record_id = record.id
        session.commit()

    page = identity_client.get("/organize/daily")
    csrf = read_csrf(page.text)
    prepared = identity_client.post(
        "/organize/daily/prepare",
        data={
            "csrf_token": csrf,
            "record_id": record_id,
            "action": "FACT_EXTRACT",
            "page": "1",
        },
        follow_redirects=False,
    )
    assert prepared.status_code == 303
    preview = identity_client.get(prepared.headers["location"])
    assert preview.status_code == 200

    assert "确认本次整理范围（尚未调用模型）" in preview.text
    assert "仅作用于当前这一条记录" in preview.text
    assert "<details" in preview.text
    assert "查看授权、预算与技术审计信息" in preview.text
    assert "已自动排除，不参与本批打包" in preview.text
    for name in ("grant_id", "fingerprint", "confirm_key", "job_key"):
        assert re.search(
            rf'name="{name}" type="hidden" value="[^"]+"', preview.text
        ), name


def test_ui_knowledge_01_form_uses_two_column_groups_and_optional_labels(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _create_record(
            session,
            text="T28 待建知识条目",
            record_kind="KNOWLEDGE",
        )
        session.commit()

    page = identity_client.get("/organize/knowledge")
    assert page.status_code == 200
    assert 'class="form-grid-2 knowledge-form-grid"' in page.text
    assert 'class="form-cell optional-label"' in page.text
    assert 'data-book-source' in page.text
    assert 'name="tags_manual" type="text"' in page.text
    assert "作者（选填，仅书籍摘抄）" in page.text
    assert "书名 / 文章名（选填，仅书籍摘抄）" in page.text


def test_ui_knowledge_02_saved_list_uses_fixed_scroll_region(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record = _create_record(
            session,
            text="T28 知识滚动列表",
            record_kind="KNOWLEDGE",
        )
        record_id = record.id
        session.commit()

    page = identity_client.get("/organize/knowledge")
    csrf = read_csrf(page.text)
    created = identity_client.post(
        f"/organize/knowledge/{record_id}/classify",
        data={
            "csrf_token": csrf,
            "knowledge_type": "LIFE_INSIGHT",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    listed = identity_client.get("/organize/knowledge")
    assert listed.status_code == 200
    assert "T28 知识滚动列表" in listed.text
    assert 'class="record-scroll knowledge-scroll"' in listed.text


def test_ui_display_knowledge_dynamic_title_and_scroll(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    empty = identity_client.get("/display/knowledge")
    filtered = identity_client.get(
        "/display/knowledge", params={"type": "BOOK_EXCERPT"}
    )

    assert empty.status_code == 200
    assert filtered.status_code == 200
    assert "<h3>全部内容</h3>" in empty.text
    assert "<h3>筛选内容</h3>" in filtered.text
    assert 'class="record-scroll knowledge-scroll"' in empty.text
    assert 'name="type"' in empty.text and 'name="tag"' in empty.text


def test_ui_bio_01_copy_explains_material_range_in_plain_language(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    page = identity_client.get("/biography/new")
    assert page.status_code == 200
    assert "2～50 条已确认档案" in page.text
    assert "不会只凭一条碎片记录硬写" in page.text
