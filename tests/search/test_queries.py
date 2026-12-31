from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.capture.service import CaptureService
from app.search.queries import SearchValidationError, search_source_records
from tests.identity.conftest import TEST_OWNER_ID


def _create(session, text: str, key: str, **kwargs):
    return CaptureService(session).create_text_record(
        owner_id=TEST_OWNER_ID, text=text, form_key=key, **kwargs
    )


def _search(session, q: str = "", **kwargs):
    return search_source_records(session, TEST_OWNER_ID, q=q, **kwargs)


def test_two_and_three_character_chinese_and_full_phrase_match(identity_session_factory) -> None:
    with identity_session_factory() as session:
        expected = _create(session, "今天午饭时想起小学的操场", "search-cn")
        _create(session, "完全无关的合成背景", "search-bg")
        session.commit()

        for query in ("午饭", "小学的", "想起小学的操场"):
            page = _search(session, query)
            assert page.total == 1
            assert page.items[0].record.id == expected.id
            assert page.items[0].content_type == "SOURCE"


def test_like_wildcards_quotes_and_fts_operators_are_literal(identity_session_factory) -> None:
    texts = {
        "percent": "包含 100% 符号的记录",
        "underscore": "包含 a_b 下划线的记录",
        "backslash": "包含 C:\\temp 路径的记录",
        "quote": "包含 '单引号' 和 \"双引号\" 的记录",
        "operator": "包含 NEAR(a b) 操作符的记录",
    }
    with identity_session_factory() as session:
        expected = {
            name: _create(session, text, f"special-{name}")
            for name, text in texts.items()
        }
        _create(session, "没有任何特殊目标字符的普通记录", "special-plain")
        session.commit()

        cases = {
            "%": "percent",
            "100%": "percent",
            "_": "underscore",
            "a_b": "underscore",
            "\\": "backslash",
            "C:\\temp": "backslash",
            "'": "quote",
            '"': "quote",
            "NEAR(a b)": "operator",
        }
        for query, name in cases.items():
            page = _search(session, query)
            assert page.total == 1, query
            assert page.items[0].record.id == expected[name].id, query


def test_kind_privacy_and_record_date_range_combine(identity_session_factory) -> None:
    with identity_session_factory() as session:
        items = [
            _create(session, "组合条件 普通记忆", "filter-1", record_kind="MEMORY"),
            _create(
                session,
                "组合条件 严格记忆",
                "filter-2",
                record_kind="MEMORY",
                privacy_level="STRICT",
            ),
            _create(
                session,
                "组合条件 普通知识",
                "filter-3",
                record_kind="KNOWLEDGE",
            ),
        ]
        items[0].record_date = "2026-12-11"
        items[1].record_date = "2026-12-12"
        items[2].record_date = "2026-12-13"
        session.commit()

        only_strict = _search(
            session,
            "组合条件",
            kind="MEMORY",
            privacy="ONLY_STRICT",
            date_from="2026-12-12",
            date_to="2026-12-12",
        )
        assert [item.record.id for item in only_strict.items] == [items[1].id]

        range_page = _search(
            session,
            "组合条件",
            privacy="ALL",
            date_from="2026-12-11",
            date_to="2026-12-12",
        )
        assert {item.record.id for item in range_page.items} == {items[0].id, items[1].id}

        normal_memory = _search(session, "组合条件", kind="MEMORY", privacy="EXCLUDE_STRICT")
        assert [item.record.id for item in normal_memory.items] == [items[0].id]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"kind": "DRAFT"},
        {"privacy": "PUBLIC"},
        {"date_from": "2026-02-30"},
        {"date_to": "2026-12-13"},
        {"date_from": "2026-12-14", "date_to": "2026-12-13"},
        {"page": 0},
        {"page": True},
        {"page_size": 101},
        {"q": "词" * 201},
    ],
)
def test_invalid_search_inputs_are_rejected(identity_session_factory, kwargs) -> None:
    if "date_to" in kwargs and "date_from" not in kwargs:
        kwargs = {**kwargs, "date_from": "not-a-date"}
    with identity_session_factory() as session:
        with pytest.raises(SearchValidationError):
            _search(session, kwargs.pop("q", ""), **kwargs)


def test_empty_keyword_does_not_list_all_records(identity_session_factory) -> None:
    with identity_session_factory() as session:
        _create(session, "不应在空关键词时列出", "empty-q")
        session.commit()
        page = _search(session, "")
        assert page.searched is False
        assert page.total == 0
        assert page.items == []
        assert page.has_any_records is True

        filtered = _search(session, "", kind="MEMORY")
        assert filtered.searched is True
        assert filtered.items == []


def test_pagination_total_and_stable_newest_first_order(identity_session_factory) -> None:
    with identity_session_factory() as session:
        for index in range(4):
            record = _create(session, f"分页共同词 第{index}条", f"page-{index}")
            record.received_at = datetime(2026, 12, 13, 0, index, tzinfo=timezone.utc)
        session.commit()

        first = _search(session, "分页共同词", page=1, page_size=2)
        second = _search(session, "分页共同词", page=2, page_size=2)
        assert first.total == second.total == 4
        assert [item.record.current_text for item in first.items] == [
            "分页共同词 第3条",
            "分页共同词 第2条",
        ]
        assert [item.record.current_text for item in second.items] == [
            "分页共同词 第1条",
            "分页共同词 第0条",
        ]
        assert first.has_next is True
        assert second.has_previous is True
        deep = _search(session, "分页共同词", page=999, page_size=2)
        assert deep.items == []
        assert deep.total == 4


def test_other_owner_and_deleted_records_are_never_returned(identity_session_factory) -> None:
    from app.db.models import AppUser

    with identity_session_factory() as session:
        mine = _create(session, "只属于负责人的共同搜索词", "owner-mine")
        session.add(AppUser(id="owner_other_search", status="ACTIVE"))
        session.flush()
        other = CaptureService(session).create_text_record(
            owner_id="owner_other_search", text="他人共同搜索词", form_key="owner-other"
        )
        deleted = _create(session, "已删除共同搜索词", "owner-deleted")
        deleted.deleted_at = datetime(2026, 12, 13, 1, 0, tzinfo=timezone.utc)
        session.commit()

        page = _search(session, "共同搜索词")
        assert [item.record.id for item in page.items] == [mine.id]
        assert other.id != mine.id


def test_search_uses_current_text_after_edit(identity_session_factory) -> None:
    from app.records.update import RecordUpdateService

    with identity_session_factory() as session:
        record = _create(session, "编辑前的旧关键词", "before-edit")
        session.commit()
        RecordUpdateService(session).update_text(
            owner_id=TEST_OWNER_ID,
            record_id=record.id,
            expected_version=1,
            expected_content_version=1,
            text="编辑后的新关键词",
            form_key="edit-for-search",
        )
        session.commit()

        assert _search(session, "旧关键词").total == 0
        assert _search(session, "新关键词").total == 1
