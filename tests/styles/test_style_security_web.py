from __future__ import annotations

import json

import pytest

from app.styles.models import StyleCandidate
from app.styles.service import StyleCandidateService, StyleError
from tests.identity.conftest import TEST_OTHER_PASSWORD, login, login_authenticated, read_csrf
from tests.styles.test_style_workflow import prepare_style, run_style


def _candidate(session_factory):
    with session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        return candidate.id, candidate.source_record_id


def test_style_web_requires_login_csrf_and_owner(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.identity.conftest import TEST_OWNER_ID

    record_id = prepare_style(identity_session_factory, TEST_OWNER_ID, "BAIMIAO")[1]
    run_style(identity_session_factory, "BAIMIAO", record_id, "合成")
    candidate_id, _ = _candidate(identity_session_factory)

    page = identity_client.get("/styles", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login?next=%2Fstyles"

    csrf = login_authenticated(identity_client)
    assert identity_client.get("/styles").status_code == 200
    response = identity_client.post(f"/styles/{candidate_id}/discard", data={})
    assert response.status_code == 403
    response = identity_client.post(
        f"/styles/{candidate_id}/discard", data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with identity_session_factory() as session:
        assert session.get(StyleCandidate, candidate_id).status == "DISCARDED"


def test_cross_owner_cannot_view_or_decide_candidate(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.identity.conftest import TEST_OWNER_ID

    record_id = prepare_style(identity_session_factory, TEST_OWNER_ID, "BAIMIAO")[1]
    run_style(identity_session_factory, "BAIMIAO", record_id, "合成")
    candidate_id, _ = _candidate(identity_session_factory)
    login_authenticated(identity_client)
    # 当前测试库只有一个 Web 身份；通过直接改成另一 owner 验证服务层隔离，
    # 不伪造第二个已登录会话。
    with identity_session_factory() as session:
        candidate = session.get(StyleCandidate, candidate_id)
        candidate.owner_id = "another-owner"
        session.commit()
    csrf = read_csrf(identity_client.get("/settings").text)
    response = identity_client.post(
        f"/styles/{candidate_id}/discard", data={"csrf_token": csrf},
    )
    assert response.status_code == 404


def test_web_adoption_requires_visible_replace_ack_and_keeps_candidate(
    identity_client, identity_session_factory, initialized_owner
):
    from app.review.models import ReviewDraft
    from tests.identity.conftest import TEST_OWNER_ID
    from tests.review.test_archive_service import make_candidate

    with identity_session_factory() as session:
        record, _run, _fact = make_candidate(session, TEST_OWNER_ID, text="事实草稿原文")
        record_id = record.id
        session.commit()
    job_id, _ = prepare_style(
        identity_session_factory, TEST_OWNER_ID, "BAIMIAO",
        record_id=record_id, label="replace-web",
    )
    run_style(identity_session_factory, "BAIMIAO", record_id, "风格候选", job_id)
    candidate_id, _ = _candidate(identity_session_factory)
    csrf = login_authenticated(identity_client)

    page = identity_client.get("/styles")
    assert page.status_code == 200
    assert f'name="acknowledge_replace" value="yes"' in page.text

    blocked = identity_client.post(
        f"/styles/{candidate_id}/adopt", follow_redirects=False,
        data={"csrf_token": csrf, "form_key": "adopt-web-1"},
    )
    assert blocked.status_code == 409
    assert "STYLE_REPLACE_ACK_REQUIRED" in blocked.text
    assert f'value="{csrf}"' in blocked.text
    assert 'name="acknowledge_replace" value="yes"' in blocked.text
    with identity_session_factory() as session:
        assert session.get(StyleCandidate, candidate_id).status == "PENDING"

    adopted = identity_client.post(
        f"/styles/{candidate_id}/adopt", follow_redirects=False,
        data={
            "csrf_token": csrf, "form_key": "adopt-web-1",
            "acknowledge_replace": "yes",
        },
    )
    assert adopted.status_code == 303
    with identity_session_factory() as session:
        candidate = session.get(StyleCandidate, candidate_id)
        assert candidate.status == "ADOPTED"
        draft = session.get(ReviewDraft, candidate.adopted_draft_id)
        assert draft.source_record_id == record_id


def test_only_latest_style_batch_is_current_but_history_is_retained(
    identity_client, identity_session_factory, initialized_owner
):
    from app.day.selection import DaySelectionService
    from tests.identity.conftest import TEST_OWNER_ID
    from tests.review.test_archive_service import make_candidate

    owner_id = TEST_OWNER_ID
    with identity_session_factory() as session:
        record, _run, _fact = make_candidate(session, owner_id)
        record.record_date = "2026-08-01"
        record_id = record.id
        session.commit()

    first_job, _ = prepare_style(
        identity_session_factory, owner_id, "BAIMIAO",
        record_id=record_id, label="batch-old",
    )
    run_style(identity_session_factory, "BAIMIAO", record_id, "旧批次", first_job)
    second_job, _ = prepare_style(
        identity_session_factory, owner_id, "BAIMIAO",
        record_id=record_id, label="batch-new",
    )
    run_style(identity_session_factory, "BAIMIAO", record_id, "新批次", second_job)
    other_job, _ = prepare_style(
        identity_session_factory, owner_id, "XINI",
        record_id=record_id, label="other-style",
    )
    run_style(identity_session_factory, "XINI", record_id, "细腻", other_job)

    with identity_session_factory() as session:
        all_candidates = session.query(StyleCandidate).order_by(StyleCandidate.created_at).all()
        old_id, new_id, other_id = [item.id for item in all_candidates]
        row = next(
            item for item in DaySelectionService(session).workspace_rows(owner_id, "2026-08-01")
            if item["record"].id == record_id
        )
        current_ids = {item.id for item in row["candidates"]}
        assert old_id not in current_ids
        assert new_id in current_ids
        assert other_id in current_ids
        assert session.get(StyleCandidate, old_id) is not None

    login_authenticated(identity_client)
    day_page = identity_client.get(f"/days/2026-08-01/compare?record={record_id}")
    assert f'data-candidate-id="{old_id}"' not in day_page.text
    assert f'data-candidate-id="{new_id}"' in day_page.text
    styles_page = identity_client.get("/styles")
    assert f'id="candidate-{old_id}"' not in styles_page.text.split("历史候选", 1)[0]
    assert f'id="candidate-{new_id}"' in styles_page.text
    assert "旧候选仍未采用" not in styles_page.text

    preview = identity_client.post(
        "/analysis/grants/preview",
        data={
            "csrf_token": read_csrf(styles_page.text),
            "action": "STYLE_REWRITE", "record_ids": record_id,
            "style": "BAIMIAO", "source_type": "ORIGINAL",
        },
    )
    assert preview.status_code == 200
    assert "旧候选仍未采用，继续将保留历史但只展示最新批次" in preview.text


def test_old_style_batch_cannot_be_adopted_or_confirmed_by_forged_post(
    identity_session_factory, owner_id
):
    from app.day.selection import DaySelectionService, SelectionChoice
    from app.review.models import ReviewDraft
    from app.styles.service import StyleCandidateService
    from tests.review.test_archive_service import make_candidate

    with identity_session_factory() as session:
        record, _run, _fact = make_candidate(session, owner_id)
        record_id = record.id
        session.commit()
    for label, text in (("old", "旧批次文本"), ("new", "新批次文本")):
        job, _ = prepare_style(
            identity_session_factory, owner_id, "BAIMIAO",
            record_id=record_id, label=label,
        )
        run_style(identity_session_factory, "BAIMIAO", record_id, text, job)
    with identity_session_factory() as session:
        candidates = session.query(StyleCandidate).order_by(StyleCandidate.created_at).all()
        old_id, new_id = candidates[0].id, candidates[-1].id
        service = StyleCandidateService(session)
        with pytest.raises(StyleError) as old_adopt:
            service.adopt_to_review(owner_id, old_id, idempotency_key="forged-old-adopt")
        assert old_adopt.value.code == "STYLE_CANDIDATE_NOT_CURRENT"
        session.rollback()
        assert session.get(StyleCandidate, old_id).status == "PENDING"

        draft = DaySelectionService(session)._review_with_draft(owner_id, record_id).get_draft(
            owner_id, record_id
        )
        session.commit()
        with pytest.raises(Exception) as old_select:
            DaySelectionService(session).confirm_choice(owner_id, SelectionChoice(
                record_id=record_id, text="旧批次文本", draft_version=draft.version,
                confirm_key="forged-old-select", candidate_id=old_id,
                acknowledge_replace=True, preserve_unknown=True,
            ))
        assert getattr(old_select.value, "code", "") == "DAY_STYLE_NOT_CURRENT"
        session.rollback()
        assert session.get(StyleCandidate, old_id).status == "PENDING"
        assert session.query(ReviewDraft).one().status == "DRAFT"
        assert session.get(StyleCandidate, new_id).status == "PENDING"
        latest_draft_id = StyleCandidateService(session).adopt_to_review(
            owner_id, new_id, idempotency_key="latest-can-still-adopt",
            acknowledge_replace=True,
        )
        session.commit()
        assert session.get(StyleCandidate, new_id).status == "ADOPTED"
        assert session.get(ReviewDraft, latest_draft_id) is not None


def test_style_idempotency_key_is_bound_to_candidate_and_text(
    identity_session_factory, owner_id
):
    from app.review.models import ReviewDraft
    from tests.review.test_archive_service import make_candidate

    with identity_session_factory() as session:
        first, _run, _fact = make_candidate(session, owner_id, text="第一个事实来源")
        first_id = first.id
        second, _run2, _fact2 = make_candidate(session, owner_id, text="第二个事实来源")
        second_id = second.id
        session.commit()
    for record_id, label, text in (
        (first_id, "binding-one", "第一段风格文本"),
        (second_id, "binding-two", "第二段风格文本"),
    ):
        job, _ = prepare_style(
            identity_session_factory, owner_id, "BAIMIAO",
            record_id=record_id, label=label,
        )
        run_style(identity_session_factory, "BAIMIAO", record_id, text, job)
    with identity_session_factory() as session:
        ids = [item.id for item in session.query(StyleCandidate).order_by(StyleCandidate.created_at).all()]
        first_candidate, second_candidate = ids
        service = StyleCandidateService(session)
        draft_id = service.adopt_to_review(
            owner_id, first_candidate, idempotency_key="shared-style-key",
            acknowledge_replace=True,
        )
        session.commit()
        first_draft_version = session.get(ReviewDraft, draft_id).version
        replay = service.adopt_to_review(
            owner_id, first_candidate, idempotency_key="shared-style-key",
        )
        assert replay == draft_id
        with pytest.raises(StyleError) as changed_text:
            service.adopt_to_review(
                owner_id, first_candidate, idempotency_key="shared-style-key",
                text="同键不同文本", acknowledge_replace=True,
            )
        assert changed_text.value.code == "STYLE_IDEMPOTENCY_REUSED"
        session.rollback()
        with pytest.raises(StyleError) as other_candidate:
            service.adopt_to_review(
                owner_id, second_candidate, idempotency_key="shared-style-key",
                acknowledge_replace=True,
            )
        assert other_candidate.value.code == "STYLE_IDEMPOTENCY_REUSED"
        session.rollback()
        assert session.get(StyleCandidate, first_candidate).status == "ADOPTED"
        assert session.get(StyleCandidate, second_candidate).status == "PENDING"
        assert session.get(ReviewDraft, draft_id).version == first_draft_version


def test_knowledge_and_strict_records_excluded_from_style_grant(session_factory):
    from app.grants.service import GrantError, GrantService
    from tests.grants.factories import create_record, create_test_policy

    with session_factory() as session:
        owner = "owner-style-scope"
        create_test_policy(session, owner)
        knowledge = create_record(session, owner, kind="KNOWLEDGE")
        strict = create_record(session, owner, privacy="STRICT")
        with pytest.raises(GrantError) as caught:
            GrantService(session).preview(
                owner, "STYLE_REWRITE", [knowledge.id, strict.id],
                options={"style": "BAIMIAO", "source_type": "ORIGINAL"},
            )
        assert caught.value.code == "GRANT_INVALID_SELECTION"


def test_invalid_model_scope_and_style_mismatch_fail_without_candidate(
    session_factory, owner_id
):
    from app.jobs.models import AnalysisJob
    from app.jobs.service import JobService
    from app.jobs.worker import SingleWorker
    from app.model_gateway.base import ModelResponse
    from app.model_gateway.fake import FakeModelGateway
    from app.styles.handler import StyleAttemptHandler

    _job_id, record_id = prepare_style(session_factory, owner_id, "BAIMIAO")
    wrong = json.dumps({
        "schema_version": "style-candidate-v1", "record_id": record_id,
        "input_hash": "a" * 64, "style": "YOUMO", "text": "错误风格",
        "uncertainty_note": None,
    })
    gateway = FakeModelGateway([lambda request: ModelResponse(content=wrong)])
    SingleWorker(
        session_factory, StyleAttemptHandler(session_factory, gateway=gateway),
        rethrow_handler_errors=True,
    ).run_once()
    with session_factory() as session:
        assert session.query(StyleCandidate).count() == 0
        from app.jobs.models import AnalysisItem

        job = session.query(AnalysisJob).one()
        item = session.query(AnalysisItem).one()
        assert job.status == "FAILED_FINAL"
        assert item.status == "FAILED_FINAL"
        assert item.error_code == "STYLE_OUTPUT_SCOPE_MISMATCH"


def test_deleting_record_removes_style_text_but_job_metadata_remains(session_factory, owner_id, tmp_path):
    from app.deletion.service import DeletionScope, DeletionService
    from app.jobs.models import AnalysisJob

    _job_id, record_id = prepare_style(session_factory, owner_id, "BAIMIAO")
    run_style(session_factory, "BAIMIAO", record_id, "不能残留的风格秘密")
    with session_factory() as session:
        service = DeletionService(
            session, manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
        )
        operation = service.execute(
            owner_id, DeletionScope("RECORDS", (record_id,)), "delete-style-1"
        )
        session.commit()
        assert operation.status == "COMMITTED"
        assert session.query(StyleCandidate).count() == 0
        from app.styles.models import StyleRun

        assert session.query(StyleRun).count() == 0
        assert session.query(AnalysisJob).count() == 1


def test_archive_source_requires_current_version_and_no_archive_rejected(session_factory, owner_id):
    from app.grants.service import GrantError, GrantService
    from tests.grants.factories import create_record, create_test_policy

    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        with pytest.raises(GrantError) as caught:
            GrantService(session).preview(
                owner_id, "STYLE_REWRITE", [record.id],
                options={"style": "BAIMIAO", "source_type": "ARCHIVE"},
            )
        assert caught.value.code == "GRANT_INVALID_SELECTION"
