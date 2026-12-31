from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from app.db.base import new_uuid
from app.people.models import Person, PersonMergeHistory
from tests.identity.conftest import TEST_OWNER_ID, login_authenticated

CSRF_RE = re.compile(r'name="csrf_token"[^>]*value="([^"]+)"')
FORM_KEY_RE = re.compile(r'name="form_key"[^>]*value="([^"]+)"')


def _csrf_and_form_key(html: str) -> tuple[str, str]:
    csrf = CSRF_RE.search(html)
    form_key = FORM_KEY_RE.search(html)
    assert csrf is not None, "缺少 CSRF 隐藏字段"
    assert form_key is not None, "缺少 form_key 隐藏字段"
    return csrf.group(1), form_key.group(1)


def _person(
    session_factory,
    owner_id: str,
    name: str,
    *,
    status: str = "CONFIRMED",
    nickname: str | None = None,
    category: str = "UNKNOWN",
    phone: str | None = None,
) -> str:
    with session_factory() as session:
        person = Person(
            id=new_uuid(),
            owner_id=owner_id,
            display_name=name,
            nickname=nickname,
            relationship_category=category,
            phone=phone,
            identity_status=status,
            canonical_person_id=None,
            updated_at=datetime(2026, 12, 29, tzinfo=timezone.utc),
            created_at=datetime(2026, 12, 29, tzinfo=timezone.utc),
        )
        session.add(person)
        session.commit()
        return person.id


def _new_person_form(client) -> tuple[str, str]:
    page = client.get("/life/people/new")
    assert page.status_code == 200
    return _csrf_and_form_key(page.text)


def test_people_list_has_single_responsibility_and_filters(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    _person(
        identity_session_factory, TEST_OWNER_ID, "张三",
        nickname="小三", category="FAMILY", phone="13800000001",
    )
    _person(
        identity_session_factory, TEST_OWNER_ID, "李四",
        status="CANDIDATE", nickname="小四", category="FRIEND",
        phone="13900000002",
    )
    _person(identity_session_factory, "owner_other", "他人姓名", category="FAMILY")

    page = identity_client.get("/life/people")
    assert page.status_code == 200
    assert 'href="/life/people/new"' in page.text
    assert 'name="relationship_category"' in page.text
    assert 'name="status"' in page.text
    assert 'method="post" action="/life/people"' not in page.text
    assert 'name="source_ids"' not in page.text
    assert 'name="birthday_year"' not in page.text
    assert "他人姓名" not in page.text

    by_nickname = identity_client.get("/life/people", params={"q": "小三"})
    assert "张三" in by_nickname.text
    assert "李四" not in by_nickname.text

    by_phone = identity_client.get("/life/people", params={"q": "13900000002"})
    assert "李四" in by_phone.text
    assert "张三" not in by_phone.text

    by_category = identity_client.get(
        "/life/people", params={"relationship_category": "FAMILY"}
    )
    assert "张三" in by_category.text
    assert "李四" not in by_category.text

    by_status = identity_client.get(
        "/life/people", params={"status": "CANDIDATE"}
    )
    assert "李四" in by_status.text
    assert "张三" not in by_status.text


def test_people_list_pagination_keeps_filters(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    for index in range(21):
        _person(
            identity_session_factory, TEST_OWNER_ID, f"分页人物{index:02d}",
            category="FAMILY",
        )

    page = identity_client.get(
        "/life/people",
        params={"q": "分页人物", "relationship_category": "FAMILY"},
    )
    assert page.status_code == 200
    expected_query = quote(
        "q=分页人物&relationship_category=FAMILY", safe="=&"
    ).replace("&", "&amp;")
    assert f"/life/people?page=2&amp;{expected_query}" in page.text


def test_new_person_page_creates_confirmed_person_and_redirects_to_detail(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    csrf, form_key = _new_person_form(identity_client)
    response = identity_client.post("/life/people", follow_redirects=False, data={
        "csrf_token": csrf,
        "form_key": form_key,
        "display_name": "王小明",
        "nickname": "小明",
        "relationship_category": "FRIEND",
        "relationship": "大学朋友",
        "birthday_year": "1992",
        "birthday_month": "03",
        "birthday_day": "04",
        "zodiac": "双鱼座",
        "gender": "MALE",
        "phone": "13700000000",
        "personality": "开朗",
    })
    assert response.status_code == 303
    with identity_session_factory() as session:
        person = session.query(Person).filter_by(display_name="王小明").one()
        person_id = person.id
        assert person.identity_status == "CONFIRMED"
        assert person.nickname == "小明"
        assert person.relationship_category == "FRIEND"
        assert person.birthday == "1992-03-04"
        assert person.phone == "13700000000"
    assert response.headers["location"] == f"/life/people/{person_id}?created=1"

    detail = identity_client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "人物已创建" in detail.text


def test_new_person_invalid_input_returns_400_and_keeps_valid_fields(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    cases = [
        {
            "display_name": "",
            "nickname": "合法昵称",
            "relationship_category": "FRIEND",
            "relationship": "老同学",
            "birthday_month": "03",
            "birthday_day": "04",
        },
        {
            "display_name": "超长昵称人物",
            "nickname": "昵" * 101,
            "relationship_category": "FRIEND",
        },
        {
            "display_name": "非法分类人物",
            "nickname": "保留昵称",
            "relationship_category": "NOT_A_CATEGORY",
        },
        {
            "display_name": "非法生日人物",
            "relationship_category": "FAMILY",
            "birthday_month": "13",
            "birthday_day": "40",
        },
    ]
    for data in cases:
        csrf, form_key = _new_person_form(identity_client)
        response = identity_client.post("/life/people", data={
            "csrf_token": csrf, "form_key": form_key, **data,
        })
        assert response.status_code == 400, data
        if data["display_name"] == "":
            assert "合法昵称" in response.text
            assert "老同学" in response.text
        elif "nickname" in data:
            assert data["nickname"] in response.text
        assert "PERSON_" in response.text

    with identity_session_factory() as session:
        assert session.query(Person).count() == 0


def test_person_detail_sections_old_redirect_and_404(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    person_id = _person(
        identity_session_factory, TEST_OWNER_ID, "详情人物",
        nickname="详情昵称", category="COLLEAGUE",
    )
    page = identity_client.get(f"/life/people/{person_id}")
    assert page.status_code == 200
    assert "详情人物" in page.text
    assert "资料" in page.text
    assert "相关记录" in page.text
    assert "<details" in page.text
    assert 'action="/life/people/%s/profile"' % person_id in page.text
    assert 'href="/life/people"' in page.text
    assert person_id in page.text.split("<details", 1)[1]

    redirect = identity_client.get(
        "/life/people", params={"person_id": person_id}, follow_redirects=False
    )
    assert redirect.status_code == 303
    assert redirect.headers["location"] == f"/life/people/{person_id}"

    missing = identity_client.get("/life/people/nonexistent-person-id")
    assert missing.status_code == 404
    assert "详情人物" not in missing.text

    other_id = _person(
        identity_session_factory, "owner_other", "他人私密姓名", category="FAMILY"
    )
    cross_owner = identity_client.get(f"/life/people/{other_id}")
    assert cross_owner.status_code == 404
    assert "他人私密姓名" not in cross_owner.text


def test_profile_update_saves_fields_and_redirects_with_saved_flag(
    identity_client, identity_session_factory, initialized_owner
):
    person_id = _person(
        identity_session_factory, TEST_OWNER_ID, "资料人物", category="UNKNOWN"
    )
    login_authenticated(identity_client)
    page = identity_client.get(f"/life/people/{person_id}")
    csrf, form_key = _csrf_and_form_key(page.text)

    response = identity_client.post(
        f"/life/people/{person_id}/profile",
        follow_redirects=False,
        data={
            "csrf_token": csrf,
            "form_key": form_key,
            "display_name": "资料人物改",
            "nickname": "新昵称",
            "relationship_category": "TEACHER",
            "relationship": "导师",
            "birthday_year": "1980",
            "birthday_month": "06",
            "birthday_day": "07",
            "zodiac": "双子座",
            "gender": "OTHER",
            "phone": "13600000000",
            "personality": "严谨",
        },
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/life/people/{person_id}?saved=1"
    )
    with identity_session_factory() as session:
        person = session.get(Person, person_id)
        assert person.display_name == "资料人物改"
        assert person.nickname == "新昵称"
        assert person.relationship_category == "TEACHER"
        assert person.relationship == "导师"
        assert person.birthday == "1980-06-07"
        assert person.phone == "13600000000"

    saved_page = identity_client.get(response.headers["location"])
    assert "人物资料已保存" in saved_page.text


def test_candidate_decide_actions_and_profile_supplement(
    identity_client, identity_session_factory, initialized_owner
):
    candidate_id = _person(
        identity_session_factory, TEST_OWNER_ID, "候选人物", status="CANDIDATE"
    )
    later_id = _person(
        identity_session_factory, TEST_OWNER_ID, "稍后人物", status="CANDIDATE"
    )
    ignored_id = _person(
        identity_session_factory, TEST_OWNER_ID, "忽略人物", status="CANDIDATE"
    )
    login_authenticated(identity_client)

    page = identity_client.get(f"/life/people/{candidate_id}")
    csrf = CSRF_RE.search(page.text).group(1)
    confirmed = identity_client.post(
        f"/life/people/{candidate_id}/decide",
        follow_redirects=False,
        data={
            "csrf_token": csrf,
            "action": "confirm",
            "display_name": "确认候选",
            "nickname": "候选昵称",
            "relationship_category": "PARTNER",
            "birthday_month": "08",
            "birthday_day": "09",
        },
    )
    assert confirmed.status_code == 303
    assert confirmed.headers["location"] == (
        f"/life/people/{candidate_id}?saved=1"
    )

    later_page = identity_client.get(f"/life/people/{later_id}")
    later_csrf = CSRF_RE.search(later_page.text).group(1)
    later = identity_client.post(
        f"/life/people/{later_id}/decide",
        follow_redirects=False,
        data={"csrf_token": later_csrf, "action": "later"},
    )
    assert later.status_code == 303

    ignored_page = identity_client.get(f"/life/people/{ignored_id}")
    ignored_csrf = CSRF_RE.search(ignored_page.text).group(1)
    ignored = identity_client.post(
        f"/life/people/{ignored_id}/decide",
        follow_redirects=False,
        data={"csrf_token": ignored_csrf, "action": "ignore"},
    )
    assert ignored.status_code == 303

    invalid = identity_client.post(
        f"/life/people/{candidate_id}/decide",
        data={"csrf_token": csrf, "action": "not-allowed"},
    )
    assert invalid.status_code == 409
    assert "PERSON_ACTION_INVALID" in invalid.text

    with identity_session_factory() as session:
        assert session.get(Person, candidate_id).identity_status == "CONFIRMED"
        confirmed_person = session.get(Person, candidate_id)
        assert confirmed_person.display_name == "确认候选"
        assert confirmed_person.nickname == "候选昵称"
        assert confirmed_person.relationship_category == "PARTNER"
        assert confirmed_person.birthday == "08-09"
        assert session.get(Person, later_id).identity_status == "LATER"
        assert session.get(Person, ignored_id).identity_status == "IGNORED"


def test_detail_merge_uses_dropdown_and_rejects_invalid_sources(
    identity_client, identity_session_factory, initialized_owner
):
    target_id = _person(
        identity_session_factory, TEST_OWNER_ID, "合并目标", status="CONFIRMED"
    )
    source_id = _person(
        identity_session_factory, TEST_OWNER_ID, "合并来源", status="CONFIRMED"
    )
    ignored_id = _person(
        identity_session_factory, TEST_OWNER_ID, "不可合并", status="IGNORED"
    )
    other_id = _person(
        identity_session_factory, "owner_other", "跨所有者", status="CONFIRMED"
    )
    login_authenticated(identity_client)

    page = identity_client.get(f"/life/people/{target_id}")
    assert '<select name="source_ids"' in page.text
    assert f'value="{source_id}"' in page.text
    advanced_area = page.text.split("<details", 1)[1].split("</details>", 1)[0]
    assert "<textarea" not in advanced_area
    csrf = CSRF_RE.search(page.text).group(1)

    merged = identity_client.post(
        f"/life/people/{target_id}/merge",
        follow_redirects=False,
        data={"csrf_token": csrf, "source_ids": source_id},
    )
    assert merged.status_code == 303
    assert merged.headers["location"] == (
        f"/life/people/{target_id}?saved=1"
    )
    with identity_session_factory() as session:
        history = session.query(PersonMergeHistory).filter_by(
            target_person_id=target_id
        ).one()
        assert source_id in history.source_person_ids

    duplicate = identity_client.post(
        f"/life/people/{target_id}/merge",
        follow_redirects=False,
        data={"csrf_token": csrf, "source_ids": f"{source_id},{source_id}"},
    )
    assert duplicate.status_code == 303
    with identity_session_factory() as session:
        assert session.query(PersonMergeHistory).filter_by(
            target_person_id=target_id
        ).count() == 1

    self_merge = identity_client.post(
        f"/life/people/{target_id}/merge",
        data={"csrf_token": csrf, "source_ids": target_id},
    )
    assert self_merge.status_code == 409
    assert "PERSON_MERGE_SELF" in self_merge.text

    empty = identity_client.post(
        f"/life/people/{target_id}/merge",
        data={"csrf_token": csrf, "source_ids": ""},
    )
    assert empty.status_code == 409
    assert "PERSON_MERGE_NO_SOURCE" in empty.text

    cross_owner = identity_client.post(
        f"/life/people/{target_id}/merge",
        data={"csrf_token": csrf, "source_ids": other_id},
    )
    assert cross_owner.status_code == 404
    assert "PERSON_NOT_FOUND" in cross_owner.text

    unavailable = identity_client.post(
        f"/life/people/{target_id}/merge",
        data={"csrf_token": csrf, "source_ids": ignored_id},
    )
    assert unavailable.status_code == 409
    assert "PERSON_MERGE_INVALID_STATUS" in unavailable.text


def test_people_pages_and_model_do_not_introduce_short_codes(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    person_id = _person(identity_session_factory, TEST_OWNER_ID, "无工号人物")
    list_page = identity_client.get("/life/people")
    detail_page = identity_client.get(f"/life/people/{person_id}")
    assert not hasattr(Person, "person_code")
    for code in ("P-0001", "JR-0001", "TX-0001"):
        assert code not in list_page.text
        assert code not in detail_page.text

    migration = Path(__file__).resolve().parents[2] / (
        "migrations/versions/0026_r3_2_people_privacy_fields.py"
    )
    migration_text = migration.read_text(encoding="utf-8")
    assert "person_code" not in migration_text
