from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from app.day.selection import DaySelectionService
from app.review.models import CurrentArchive, ReviewDraft
from tests.days.test_day_selection import prepared_record
from tests.identity.conftest import TEST_OWNER_ID, login_authenticated, read_csrf

DAY = "2026-08-01"
COMPARE_URL = f"/days/{DAY}/compare"


def _ordered_two_records(session_factory):
    first, _ = prepared_record(session_factory, TEST_OWNER_ID, "第一条")
    second, _ = prepared_record(session_factory, TEST_OWNER_ID, "第二条")
    with session_factory() as session:
        rows = DaySelectionService(session).workspace_rows(TEST_OWNER_ID, DAY)
        ordered = [row["record"].id for row in rows]
    assert set(ordered) == {first, second}
    return ordered


def _versions(session_factory, record_ids):
    with session_factory() as session:
        return {
            record_id: session.query(ReviewDraft).filter_by(source_record_id=record_id).one().version
            for record_id in record_ids
        }


def _select(csrf, record_id, version, action, **extra):
    return {
        "csrf_token": csrf,
        "action": action,
        "record_id": record_id,
        "version": str(version),
        "confirm_key": f"web-{action}-{record_id}",
        "text": "人工核对后的合成文本",
        "preserve_unknown": "yes",
        **extra,
    }


def _query_value(location: str, key: str) -> str | None:
    return parse_qs(urlparse(location).query).get(key, [None])[0]


def test_compare_page_and_confirm_post(identity_client, identity_session_factory, initialized_owner):
    record_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID)
    login_authenticated(identity_client)
    page = identity_client.get("/days/2026-08-01/compare")
    assert page.status_code == 200
    assert "逐版本比较" in page.text
    csrf = read_csrf(page.text)
    with identity_session_factory() as session:
        from app.review.models import ReviewDraft

        draft = session.query(ReviewDraft).filter_by(source_record_id=record_id).one()
        version = draft.version
    # 尚未初始化草稿时页面版本为 0；确认服务会从事实候选初始化，再使用 1。
    response = identity_client.post(
        "/days/2026-08-01/select", follow_redirects=False,
        data={
            "csrf_token": csrf, "action": "confirm", "record_id": record_id,
            "text": "Web 人工确认文本", "version": str(version),
            "confirm_key": "web-day-confirm", "preserve_unknown": "yes",
        },
    )
    assert response.status_code == 303, response.text
    with identity_session_factory() as session:
        archive = session.query(CurrentArchive).filter_by(source_record_id=record_id).one()
        assert archive.current_text == "Web 人工确认文本"


def test_compare_title_and_technical_details_are_collapsed_without_hiding_controls(
    identity_client, identity_session_factory, initialized_owner
):
    import re

    prepared_record(identity_session_factory, TEST_OWNER_ID)
    login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL)
    assert page.status_code == 200
    assert "<title>逐日整理 · 拾忆 Memory Agent</title>" in page.text
    match = re.search(
        r'<details[^>]*id="day-technical-[^"]+"[^>]*>.*?</details>',
        page.text, re.S,
    )
    assert match is not None and " open" not in match.group(0).split(">", 1)[0]
    assert "审核草稿 v" in match.group(0)
    assert "原文内容版本" in match.group(0)
    assert 'name="preserve_unknown"' in page.text
    assert 'name="csrf_token"' in page.text
    assert "稍后并下一条" in page.text


def test_compare_requires_login(identity_client):
    response = identity_client.get(f"/days/{DAY}/compare", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")


def test_confirm_next_only_changes_current_and_advances(
    identity_client, identity_session_factory, initialized_owner
):
    record_ids = _ordered_two_records(identity_session_factory)
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    versions = _versions(identity_session_factory, record_ids)

    response = identity_client.post(
        f"/days/{DAY}/select?navigate=next",
        data=_select(csrf, record_ids[0], versions[record_ids[0]], "confirm"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert urlparse(location).path == COMPARE_URL
    assert _query_value(location, "record") == record_ids[1]
    assert _query_value(location, "processed") == "confirm"

    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 1
        archive = session.query(CurrentArchive).one()
        assert archive.source_record_id == record_ids[0]
        second_draft = session.query(ReviewDraft).filter_by(source_record_id=record_ids[1]).one()
        assert second_draft.status == "DRAFT"
        assert second_draft.version == versions[record_ids[1]]


def test_later_next_only_defers_current_and_last_item_reports_zero_pending(
    identity_client, identity_session_factory, initialized_owner
):
    record_ids = _ordered_two_records(identity_session_factory)
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    versions = _versions(identity_session_factory, record_ids)
    with identity_session_factory() as session:
        original_text = session.query(ReviewDraft).filter_by(
            source_record_id=record_ids[0]
        ).one().text

    first = identity_client.post(
        f"/days/{DAY}/select",
        data=_select(csrf, record_ids[0], versions[record_ids[0]], "later", navigate="next"),
        follow_redirects=False,
    )
    assert first.status_code == 303
    assert _query_value(first.headers["location"], "record") == record_ids[1]
    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 0
        statuses = {
            draft.source_record_id: draft.status
            for draft in session.query(ReviewDraft).all()
        }
        assert statuses[record_ids[0]] == "LATER"
        assert statuses[record_ids[1]] == "DRAFT"
        first_draft = session.query(ReviewDraft).filter_by(source_record_id=record_ids[0]).one()
        assert first_draft.text == original_text

    second = identity_client.post(
        f"/days/{DAY}/select",
        data=_select(csrf, record_ids[1], versions[record_ids[1]], "later", navigate="next"),
        follow_redirects=False,
    )
    assert second.status_code == 303
    location = second.headers["location"]
    assert _query_value(location, "record") is None
    assert _query_value(location, "notice") == "no-pending"
    page = identity_client.get(location)
    assert "已无待处理记录" in page.text
    assert "本页共 2 条，当前已确认 0 条、稍后 2 条、已拒绝 0 条" in page.text
    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 0
        assert all(draft.status == "LATER" for draft in session.query(ReviewDraft).all())


def test_last_confirm_returns_completion_with_real_confirmed_count(
    identity_client, identity_session_factory, initialized_owner
):
    record_ids = _ordered_two_records(identity_session_factory)
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    versions = _versions(identity_session_factory, record_ids)
    for index, record_id in enumerate(record_ids):
        response = identity_client.post(
            f"/days/{DAY}/select",
            data=_select(csrf, record_id, versions[record_id], "confirm", navigate="next"),
            follow_redirects=False,
        )
        assert response.status_code == 303
        location = response.headers["location"]
        if index == 0:
            assert _query_value(location, "record") == record_ids[1]
            assert _query_value(location, "processed") == "confirm"
        else:
            assert _query_value(location, "notice") == "done"
            assert _query_value(location, "confirmed") is None
    page = identity_client.get(location)
    assert "本页共 2 条，当前已确认 2 条、稍后 0 条、已拒绝 0 条" in page.text
    assert "已无待处理记录" in page.text
    assert f'data-record-id="{record_ids[0]}"' in page.text
    assert f'data-record-id="{record_ids[1]}"' not in page.text


def test_navigation_links_target_one_record_without_bypassing_conflict(
    identity_client, identity_session_factory, initialized_owner
):
    record_ids = _ordered_two_records(identity_session_factory)
    login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL)
    assert page.status_code == 200
    assert f'href="{COMPARE_URL}?record={record_ids[1]}"' in page.text
    later_start = page.text.index(f'id="later-form-{record_ids[0]}"')
    later_end = page.text.index("</form>", later_start)
    later_form = page.text[later_start:later_end]
    assert "<textarea" not in later_form
    assert 'name="action" value="later"' in later_form
    assert "稍后并下一条" in later_form
    second = identity_client.get(COMPARE_URL, params={"record": record_ids[1]})
    assert second.status_code == 200
    assert f'href="{COMPARE_URL}?record={record_ids[0]}"' in second.text
    assert f'data-record-id="{record_ids[1]}"' in second.text
    assert f'data-record-id="{record_ids[0]}"' not in second.text
    one = identity_client.get(COMPARE_URL, params={"record": record_ids[0]})
    assert one.status_code == 200
    assert f'data-record-id="{record_ids[0]}"' in one.text
    assert f'data-record-id="{record_ids[1]}"' not in one.text


def test_record_without_fact_candidates_has_exit_and_does_not_block_next(
    identity_client, identity_session_factory, initialized_owner
):
    first_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "可审核第一条")
    with identity_session_factory() as session:
        from tests.grants.factories import create_record

        blocked = create_record(session, TEST_OWNER_ID, text="没有事实候选的合成记录")
        blocked.record_date = DAY
        from datetime import timedelta

        blocked.received_at = blocked.received_at + timedelta(seconds=1)
        blocked_id = blocked.id
        session.commit()

    csrf = login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL)
    assert page.status_code == 200
    assert "待处理 1 条" in page.text
    assert f'data-record-id="{blocked_id}"' not in page.text

    version = _versions(identity_session_factory, [first_id])[first_id]
    response = identity_client.post(
        f"/days/{DAY}/select?navigate=next",
        data=_select(csrf, first_id, version, "confirm"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert _query_value(location, "record") is None
    assert _query_value(location, "notice") == "done"

    blocked_page = identity_client.get(COMPARE_URL, params={"record": blocked_id})
    assert blocked_page.status_code == 200
    assert "暂不可审核" in blocked_page.text
    assert f'href="/records/{blocked_id}"' in blocked_page.text
    assert f'id="later-form-{blocked_id}"' not in blocked_page.text
    assert f'id="day-text-{blocked_id}"' not in blocked_page.text

    forged = identity_client.post(
        f"/days/{DAY}/select",
        data=_select(csrf, blocked_id, 0, "later"),
        follow_redirects=False,
    )
    assert forged.status_code == 409
    assert "REVIEW_NO_CANDIDATES" in forged.text
    with identity_session_factory() as session:
        assert session.query(ReviewDraft).filter_by(source_record_id=blocked_id).count() == 0
        assert session.query(CurrentArchive).filter_by(source_record_id=blocked_id).count() == 0


def test_style_confirm_requires_replace_ack_and_error_keeps_submission(
    identity_client, identity_session_factory, initialized_owner
):
    from app.styles.models import StyleCandidate
    from tests.styles.test_style_workflow import prepare_style, run_style

    record_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "事实草稿")
    job_id, _ = prepare_style(
        identity_session_factory, TEST_OWNER_ID, "BAIMIAO",
        record_id=record_id, label="day-replace-ack",
    )
    run_style(identity_session_factory, "BAIMIAO", record_id, "风格替换文本", job_id)
    with identity_session_factory() as session:
        candidate_id = session.query(StyleCandidate).one().id
    csrf = login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL, params={"record": record_id})
    assert f'name="acknowledge_replace" value="yes"' in page.text
    version = _versions(identity_session_factory, [record_id])[record_id]
    payload = {
        **_select(csrf, record_id, version, "confirm", candidate_id=candidate_id),
        "text": "准备替换事实稿的风格文本",
    }
    blocked = identity_client.post(
        f"/days/{DAY}/select?navigate=next", data=payload, follow_redirects=False,
    )
    assert blocked.status_code == 409
    assert "STYLE_REPLACE_ACK_REQUIRED" in blocked.text
    assert "准备替换事实稿的风格文本" in blocked.text
    assert f'value="{candidate_id}"' in blocked.text
    assert 'name="acknowledge_replace" value="yes"' in blocked.text
    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 0
        assert session.get(ReviewDraft, session.query(ReviewDraft).one().id).version == 1

    confirmed = identity_client.post(
        f"/days/{DAY}/select?navigate=next",
        data={**payload, "acknowledge_replace": "yes"},
        follow_redirects=False,
    )
    assert confirmed.status_code == 303
    with identity_session_factory() as session:
        archive = session.query(CurrentArchive).one()
        assert archive.current_text == "准备替换事实稿的风格文本"
        assert session.get(StyleCandidate, candidate_id).status == "ADOPTED"


def test_confirm_next_wraps_to_earlier_pending_reviewable_record(
    identity_client, identity_session_factory, initialized_owner
):
    first_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "较早的待审核记录")
    second_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "当前处理的第二条")
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    versions = _versions(identity_session_factory, [first_id, second_id])
    response = identity_client.post(
        f"/days/{DAY}/select?record={second_id}&navigate=next",
        data=_select(csrf, second_id, versions[second_id], "confirm"),
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert _query_value(location, "record") == first_id
    page = identity_client.get(location)
    assert f'id="day-text-{first_id}"' in page.text
    assert f'data-record-id="{second_id}"' not in page.text


def test_conflict_and_csrf_stay_on_error_and_do_not_advance(
    identity_client, identity_session_factory, initialized_owner
):
    record_ids = _ordered_two_records(identity_session_factory)
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    versions = _versions(identity_session_factory, record_ids)
    for action in ("confirm", "later"):
        payload = _select(
            csrf, record_ids[0], versions[record_ids[0]] + 99, action, navigate="next"
        )
        conflict = identity_client.post(
            f"/days/{DAY}/select", data=payload, follow_redirects=False
        )
        assert conflict.status_code == 409
        assert "REVIEW_DRAFT_CONFLICT" in conflict.text
        assert conflict.headers.get("location") is None

    payload = _select(
        csrf, record_ids[0], versions[record_ids[0]], "confirm", navigate="next"
    )
    invalid_csrf = identity_client.post(
        f"/days/{DAY}/select",
        data={**payload, "version": str(versions[record_ids[0]]), "csrf_token": "bad"},
        follow_redirects=False,
    )
    assert invalid_csrf.status_code == 403
    assert invalid_csrf.headers.get("location") is None
    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 0
        first = session.query(ReviewDraft).filter_by(source_record_id=record_ids[0]).one()
        second = session.query(ReviewDraft).filter_by(source_record_id=record_ids[1]).one()
        assert first.version == versions[record_ids[0]]
        assert second.version == versions[record_ids[1]]


def test_help_is_only_shown_after_explicit_click_and_does_not_scan_keywords(
    identity_client, identity_session_factory, initialized_owner
):
    prepared_record(
        identity_session_factory, TEST_OWNER_ID,
        "合成测试：提到自杀与强烈痛苦，用于验证不会自动弹窗。",
    )
    login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL)
    assert page.status_code == 200
    assert "内容沉重/需要帮助？" in page.text
    assert 'id="heavy-help"' not in page.text
    assert "不会自动识别心理危机" not in page.text

    help_page = identity_client.get(COMPARE_URL, params={"help": "1"})
    assert help_page.status_code == 200
    assert 'id="heavy-help"' in help_page.text
    assert "可以随时返回" in help_page.text
    assert "信任的人" in help_page.text
    assert "正规心理健康专业人员" in help_page.text
    assert "当地急救/紧急服务" in help_page.text
    assert "前往安全地点" in help_page.text
    assert "不会自动识别心理危机" in help_page.text
    assert "不会通知他人" in help_page.text
    assert "暂停幽默" in help_page.text
    assert "改用白描" in help_page.text
    assert f'href="{COMPARE_URL}?record=' in help_page.text
    assert "help=1" in help_page.text
    calm_link = re.search(r'href="([^"]*calm=1[^"]*)"', help_page.text)
    assert calm_link is not None and "help=1" in calm_link.group(1)


def test_explicit_calm_choice_filters_styles_and_blocks_paused_candidate_post(
    identity_client, identity_session_factory, initialized_owner
):
    from app.styles.models import StyleCandidate
    from tests.styles.test_style_workflow import prepare_style, run_style

    record_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "合成风格记录")
    candidate_ids = {}
    for style in ("YOUMO", "SHIYI", "BAIMIAO"):
        job_id, _ = prepare_style(
            identity_session_factory, TEST_OWNER_ID, style,
            record_id=record_id, label=f"heavy-{style}",
        )
        run_style(identity_session_factory, style, record_id, "合成", job_id=job_id)
        with identity_session_factory() as session:
            candidate = session.query(StyleCandidate).filter_by(style=style).one()
            candidate_ids[style] = candidate.id

    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    calm = identity_client.get(COMPARE_URL, params={"record": record_id, "calm": "1"})
    assert calm.status_code == 200
    assert f'data-candidate-id="{candidate_ids["BAIMIAO"]}"' in calm.text
    assert f'data-candidate-id="{candidate_ids["YOUMO"]}"' not in calm.text
    assert f'data-candidate-id="{candidate_ids["SHIYI"]}"' not in calm.text
    assert "已按你的选择" in calm.text
    assert "收起幽默" in calm.text
    assert "恢复显示幽默" in calm.text

    version = _versions(identity_session_factory, [record_id])[record_id]
    blocked = identity_client.post(
        f"/days/{DAY}/select",
        data={
            **_select(csrf, record_id, version, "confirm"),
            "candidate_id": candidate_ids["YOUMO"], "calm": "1",
        },
        follow_redirects=False,
    )
    assert blocked.status_code == 409
    assert "DAY_STYLE_PAUSED" in blocked.text
    with identity_session_factory() as session:
        assert session.query(CurrentArchive).count() == 0
        assert session.get(StyleCandidate, candidate_ids["YOUMO"]).status == "PENDING"


def test_cross_day_post_cannot_process_other_day_or_advance(
    identity_client, identity_session_factory, initialized_owner
):
    current_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "当天")
    other_id, _ = prepared_record(
        identity_session_factory, TEST_OWNER_ID, "另一天", day="2026-08-02"
    )
    csrf = login_authenticated(identity_client)
    assert identity_client.get(COMPARE_URL).status_code == 200
    version = _versions(identity_session_factory, [current_id])[current_id]
    response = identity_client.post(
        f"/days/{DAY}/select",
        data=_select(csrf, other_id, version, "later", navigate="next"),
        follow_redirects=False,
    )
    assert response.status_code == 404
    assert response.headers.get("location") is None
    with identity_session_factory() as session:
        other_draft = session.query(ReviewDraft).filter_by(source_record_id=other_id).one_or_none()
        assert other_draft is None or other_draft.status == "DRAFT"
        assert session.query(CurrentArchive).count() == 0


def test_candidate_discard_requires_matching_record(
    identity_client, identity_session_factory, initialized_owner
):
    from app.styles.models import StyleCandidate
    from tests.styles.test_style_workflow import prepare_style, run_style

    first_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "第一条")
    second_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID, "第二条")
    job_id, _ = prepare_style(
        identity_session_factory, TEST_OWNER_ID, "BAIMIAO",
        record_id=first_id, label="mismatch-record",
    )
    run_style(identity_session_factory, "BAIMIAO", first_id, "合成", job_id=job_id)
    with identity_session_factory() as session:
        candidate_id = session.query(StyleCandidate).one().id
    csrf = login_authenticated(identity_client)
    response = identity_client.post(
        f"/days/{DAY}/select",
        data={
            "csrf_token": csrf, "action": "discard-style", "record_id": second_id,
            "candidate_id": candidate_id, "version": "1", "confirm_key": "mismatch",
        },
        follow_redirects=False,
    )
    assert response.status_code == 409
    assert "DAY_STYLE_NOT_AVAILABLE" in response.text
    with identity_session_factory() as session:
        assert session.get(StyleCandidate, candidate_id).status == "PENDING"


def test_help_completion_counts_are_server_derived_and_script_is_external(
    identity_client, identity_session_factory, initialized_owner
):
    record_id, _ = prepared_record(identity_session_factory, TEST_OWNER_ID)
    login_authenticated(identity_client)
    page = identity_client.get(COMPARE_URL, params={
        "notice": "done", "confirmed": "999", "later": "999", "rejected": "999",
    })
    assert page.status_code == 200
    assert "本页共 1 条，当前已确认 0 条、稍后 0 条、已拒绝 0 条" in page.text
    assert "已确认 999" not in page.text
    assert "<script>" not in page.text
    assert f'<script src="/days/{DAY}/review.js" defer></script>' in page.text
    script = identity_client.get(f"/days/{DAY}/review.js")
    assert script.status_code == 200
    assert "beforeunload" in script.text
    assert script.headers["content-type"].startswith("text/javascript")
    assert "script-src 'self'" in script.headers["content-security-policy"]
    assert "unsafe-inline" not in script.headers["content-security-policy"]
    version = _versions(identity_session_factory, [record_id])[record_id]
    assert version == 1
