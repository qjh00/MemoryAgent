from __future__ import annotations

from app.people.models import Person
from tests.identity.conftest import TEST_OWNER_ID, login_authenticated, read_csrf
from tests.people.test_people import make_fact


def test_people_page_confirm_and_filter_web(
    identity_client, identity_session_factory, initialized_owner
):
    record_id = make_fact(
        identity_session_factory, TEST_OWNER_ID, "小甲和我散步", people=("小甲",)
    )
    login_authenticated(identity_client)
    page = identity_client.get("/life/people")
    assert page.status_code == 200
    assert "人物列表" in page.text
    with identity_session_factory() as session:
        person_id = session.query(Person).one().id

    detail_page = identity_client.get(f"/life/people/{person_id}")
    assert detail_page.status_code == 200
    csrf = read_csrf(detail_page.text)
    response = identity_client.post(
        f"/people/{person_id}/decide", follow_redirects=False,
        data={"csrf_token": csrf, "action": "confirm", "display_name": "小甲"},
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/life/people/{person_id}?saved=1"
    )
    filtered = identity_client.get(
        f"/life/people/{person_id}", params={"day": "2026-08-01"}
    )
    assert filtered.status_code == 200
    assert record_id in filtered.text
    assert "已确认且未过期的关联记录" in filtered.text


def test_confirmed_person_can_be_renamed_without_merging(
    identity_client, identity_session_factory, initialized_owner
):
    from app.people.service import PersonService

    first_record = make_fact(identity_session_factory, TEST_OWNER_ID, "小甲和我散步", people=("小甲",))
    second_record = make_fact(identity_session_factory, TEST_OWNER_ID, "小甲和我吃饭", people=("小甲",))
    with identity_session_factory() as session:
        people = sorted(session.query(Person).all(), key=lambda item: item.created_at)
        first_id, second_id = people[0].id, people[1].id
        service = PersonService(session)
        service.decide(TEST_OWNER_ID, first_id, "confirm")
        service.decide(TEST_OWNER_ID, second_id, "confirm")
        session.commit()

    csrf = login_authenticated(identity_client)
    page = identity_client.get(f"/life/people/{first_id}")
    assert f'action="/life/people/{first_id}/profile"' in page.text
    response = identity_client.post(
        f"/people/{first_id}/rename", follow_redirects=False,
        data={"csrf_token": csrf, "display_name": "甲（同事）"},
    )
    assert response.status_code == 303
    assert response.headers["location"] == (
        f"/life/people/{first_id}?saved=1"
    )
    with identity_session_factory() as session:
        first = session.get(Person, first_id)
        second = session.get(Person, second_id)
        assert first.display_name == "甲（同事）"
        assert first.identity_status == "CONFIRMED"
        assert second.display_name == "小甲"
        assert session.query(Person).count() == 2

    invalid = identity_client.post(
        f"/people/{first_id}/rename", data={"csrf_token": csrf, "display_name": "   "},
    )
    assert invalid.status_code == 409
    assert "PERSON_NAME_INVALID" in invalid.text
    missing_csrf = identity_client.post(
        f"/people/{first_id}/rename", data={"display_name": "无令牌"},
    )
    assert missing_csrf.status_code == 403
    with identity_session_factory() as session:
        assert session.get(Person, first_id).display_name == "甲（同事）"
