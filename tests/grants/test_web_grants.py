from __future__ import annotations

from tests.identity.conftest import login_authenticated

from .factories import create_record, create_test_policy


def test_grant_preview_requires_login(identity_client) -> None:
    response = identity_client.get("/analysis/grants/new", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=%2Fanalysis%2Fgrants%2Fnew"
    response = identity_client.post(
        "/analysis/grants/preview", data={}, follow_redirects=False
    )
    assert response.status_code == 303


def test_web_preview_confirm_and_other_owner_access(
    identity_client, identity_session_factory, initialized_owner, clock
) -> None:
    owner_id = initialized_owner
    with identity_session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(
            session,
            owner_id,
            text="WEB_GRANT_SENSITIVE_TEXT_WITH_MORE_PRIVATE_WORDS",
        )
        session.commit()
        record_id = record.id

    csrf_token = login_authenticated(identity_client)
    response = identity_client.post(
        "/analysis/grants/preview",
        data={
            "csrf_token": csrf_token,
            "action": "FACT_EXTRACT",
            "record_ids": record_id,
        },
    )
    assert response.status_code == 200
    assert "核对后开始整理" in response.text
    assert record_id in response.text
    assert "WEB_GRANT_SENSITIVE_TEXT" in response.text
    assert "TEXT_WITH_MORE_PRIVATE_WORDS" not in response.text

    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        assert "current_text" not in str(grant.input_snapshot_json)
        assert "WEB_GRANT_SENSITIVE_TEXT" not in str(grant.input_snapshot_json)
        grant_id = grant.id
        fingerprint = grant.request_fingerprint

    response = identity_client.post(
        f"/analysis/grants/{grant_id}/confirm",
        data={
            "csrf_token": csrf_token,
            "fingerprint": fingerprint,
            "form_key": "web-confirm-form-1",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/analysis/grants/{grant_id}"
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        assert grant.status == "CONFIRMED"

    from app.grants.service import GrantService

    other_owner = "d" * 36
    with identity_session_factory() as session:
        create_test_policy(session, other_owner)
        other_record = create_record(session, other_owner)
        other_grant = GrantService(session).preview(
            other_owner, "FACT_EXTRACT", [other_record.id]
        )
        session.commit()
        other_grant_id = other_grant.id
    other_response = identity_client.get(f"/analysis/grants/{other_grant_id}")
    assert other_response.status_code == 404
    assert "授权不存在" in other_response.text


def test_inbox_selection_submits_only_checked_non_strict_ids(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        first = create_record(session, initialized_owner, kind="MEMORY")
        strict = create_record(
            session, initialized_owner, kind="MEMORY", privacy="STRICT"
        )
        session.commit()
        first_id = first.id
        strict_id = strict.id
    csrf = login_authenticated(identity_client)
    inbox = identity_client.get("/organize/daily")
    assert inbox.status_code == 200
    assert f'name="record_id" type="hidden" value="{first_id}"' in inbox.text
    assert strict_id not in inbox.text
    assert "提取人物/事实" in inbox.text
    assert "生成风格候选" in inbox.text
    response = identity_client.post(
        "/analysis/grants/preview",
        data={
            "csrf_token": csrf,
            "action": "FACT_EXTRACT",
            "record_ids": first_id,
        },
    )
    assert response.status_code == 200
    assert first_id in response.text
    assert strict_id not in response.text
    assert "已排除" not in response.text
    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        assert grant.record_count == 1
        assert grant.excluded_strict_count == 0


def test_preview_post_requires_csrf(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id
    login_authenticated(identity_client)
    response = identity_client.post(
        "/analysis/grants/preview",
        data={"action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert response.status_code == 403
    assert "表单已失效" in response.text


def test_confirm_scope_change_rolls_back_and_shows_safe_error(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id
    csrf = login_authenticated(identity_client)
    response = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert response.status_code == 200
    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint
        changed = session.get(type(record), record_id)
        changed.current_text = "预览后被修改的合成正文"
        changed.content_hash = "b" * 64
        changed.content_version += 1
        changed.version += 1
        session.commit()

    response = identity_client.post(
        f"/analysis/grants/{grant_id}/confirm",
        data={"csrf_token": csrf, "fingerprint": fingerprint, "form_key": "scope-change-key"},
    )
    assert response.status_code == 409, response.text
    assert "记录原文、分类、隐私、删除状态或版本已变化" in response.text, response.text
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        assert grant.status == "PREVIEW"
        assert grant.budget_state == "NONE"
        assert grant.confirmed_at is None


def test_confirm_budget_block_does_not_confirm(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        policy = create_test_policy(session, initialized_owner, max_total_calls=1)
        record = create_record(session, initialized_owner)
        session.commit()
        policy_id = policy.id
        record_id = record.id
    csrf = login_authenticated(identity_client)
    response = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert response.status_code == 200
    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint
        tightened = session.get(type(policy), policy_id)
        tightened.max_total_calls = 0
        session.commit()
    response = identity_client.post(
        f"/analysis/grants/{grant_id}/confirm",
        data={"csrf_token": csrf, "fingerprint": fingerprint, "form_key": "budget-block-key"},
    )
    assert response.status_code == 409
    assert "测试预算不足" in response.text
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        assert grant.status == "PREVIEW"
        assert grant.budget_state == "NONE"
        assert session.get(type(policy), policy_id).usage.reserved_calls == 0


def test_one_click_review_confirms_creates_job_and_hides_internal_keys(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    from app.grants.models import ModelGrant
    from app.jobs.models import AnalysisJob

    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id

    csrf = login_authenticated(identity_client)
    preview = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert preview.status_code == 200
    assert 'action="/analysis/grants/' in preview.text
    assert 'name="form_key"' not in preview.text
    assert "确认并开始整理" in preview.text
    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint

    response = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={"csrf_token": csrf, "fingerprint": fingerprint},
        follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert location.startswith("/analysis/jobs/")
    job_id = location.rsplit("/", 1)[-1]
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        job = session.get(AnalysisJob, job_id)
        assert grant.status == "CONSUMED"
        assert grant.budget_state == "CONSUMED"
        assert job.status == "QUEUED"
        assert job.max_attempts == 2
        assert job.idempotency_key.startswith("web-review-")
        assert grant.idempotency_key.startswith("web-confirm-")

    replay = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={"csrf_token": csrf, "fingerprint": fingerprint},
        follow_redirects=False,
    )
    assert replay.status_code == 303
    assert replay.headers["location"] == location
    with identity_session_factory() as session:
        assert session.query(AnalysisJob).count() == 1

    page = identity_client.get(location)
    assert page.status_code == 200
    assert "排队中" in page.text
    assert "技术详情" in page.text
    assert "进入逐条核对" not in page.text
    assert "核对已生成的候选" not in page.text
    assert "当前原话" in page.text
    assert "查看完整原文与记录详情" in page.text


def test_one_click_review_job_creation_failure_rolls_back_confirmation(
    identity_client, identity_session_factory, initialized_owner, monkeypatch
) -> None:
    from app.grants.models import ModelGrant
    from app.jobs.models import AnalysisJob
    from app.jobs.service import JobError, JobService

    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id
    csrf = login_authenticated(identity_client)
    preview = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert preview.status_code == 200
    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint

    def fail_create(*args, **kwargs):
        raise JobError("JOB_CREATE_FAILED_FOR_TEST")

    monkeypatch.setattr(JobService, "create", fail_create)
    response = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={"csrf_token": csrf, "fingerprint": fingerprint},
    )
    assert response.status_code == 409
    assert "操作未通过" in response.text
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        assert grant.status == "PREVIEW"
        assert grant.budget_state == "NONE"
        assert grant.confirmed_at is None
        assert session.query(AnalysisJob).count() == 0


def test_one_click_review_scope_change_rolls_back_confirm_and_job(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    from app.grants.models import ModelGrant
    from app.jobs.models import AnalysisJob

    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id
    csrf = login_authenticated(identity_client)
    preview = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert preview.status_code == 200
    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint
        changed = session.get(type(record), record_id)
        changed.current_text = "一键流程预览后修改"
        changed.content_hash = "c" * 64
        changed.content_version += 1
        changed.version += 1
        session.commit()

    response = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={"csrf_token": csrf, "fingerprint": fingerprint},
    )
    assert response.status_code == 409
    assert "预览后内容、分类、隐私或版本已变化，请返回重新选择。" in response.text
    assert "一键流程预览后修改" not in response.text
    with identity_session_factory() as session:
        grant = session.get(ModelGrant, grant_id)
        assert grant.status == "PREVIEW"
        assert grant.budget_state == "NONE"
        assert session.query(AnalysisJob).count() == 0


def test_one_click_review_requires_csrf(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner)
        session.commit()
        record_id = record.id
    csrf = login_authenticated(identity_client)
    preview = identity_client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert preview.status_code == 200
    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        grant_id = grant.id
        fingerprint = grant.request_fingerprint
    response = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={"fingerprint": fingerprint},
    )
    assert response.status_code == 403
