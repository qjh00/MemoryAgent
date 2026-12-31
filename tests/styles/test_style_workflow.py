from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.jobs.models import AnalysisItem, AnalysisJob
from app.jobs.service import JobService
from app.jobs.worker import SingleWorker
from app.model_gateway.base import ModelResponse
from app.model_gateway.fake import FakeModelGateway
from app.review.models import CurrentArchive
from app.styles.handler import StyleAttemptHandler
from app.styles.models import StyleCandidate, StyleRun
from app.styles.service import StyleCandidateService
from tests.grants.factories import create_record, create_test_policy

STYLES = ["BAIMIAO", "XINI", "YOUMO", "SHIYI"]


def style_json(record_id, text, style, input_hash="a" * 64):
    return json.dumps({
        "schema_version": "style-candidate-v1",
        "record_id": record_id, "input_hash": input_hash, "style": style,
        "text": text + "（风格候选）", "uncertainty_note": None,
    }, ensure_ascii=False)


def prepare_style(
    session_factory, owner_id, style, *, record=None, record_id=None,
    source_type="ORIGINAL", label="one",
):
    with session_factory() as session:
        if record_id is not None:
            from app.capture.models import SourceRecord

            record = session.get(SourceRecord, record_id)
        if record is None and record_id is None:
            create_test_policy(session, owner_id)
            record = create_record(session, owner_id, text="合成原话：昨天和小甲散步。")
            record.content_hash = "a" * 64
        # 直接走 GrantService，以持久化 style/source_type 选项并纳入授权指纹。
        from app.grants.service import GrantService

        preview = GrantService(session).preview(
            owner_id, "STYLE_REWRITE", [record.id],
            schema_version="style-candidate-v1",
            options={"style": style, "source_type": source_type},
        )
        grant = GrantService(session).confirm(
            owner_id, preview.id, preview.request_fingerprint,
            idempotency_key=f"style-grant-{label}-{style}-{record.id}-{source_type}",
        )
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1,
            idempotency_key=f"style-job-{label}-{style}-{record.id}-{source_type}",
        )
        session.commit()
        return job.id, record.id


def run_style(session_factory, style, record_id, text, job_id=None):
    gateway = FakeModelGateway([
        lambda request: ModelResponse(
            content=style_json(record_id, request.input_data["text"], style,
                               request.input_data["input_hash"]),
            input_tokens=10, output_tokens=20,
        )
    ])
    from app.jobs.dispatcher import ActionDispatcher

    handler = ActionDispatcher(session_factory, gateway=gateway)
    worker = SingleWorker(session_factory, handler, rethrow_handler_errors=True)
    if job_id is None:
        with session_factory() as session:
            job_ids = list(session.scalars(select(AnalysisJob.id).join(
                AnalysisItem, AnalysisItem.job_id == AnalysisJob.id
            ).where(
                AnalysisJob.action == "STYLE_REWRITE",
                AnalysisItem.source_record_id == record_id,
            )).all())
        assert len(job_ids) == 1, "pass job_id explicitly when a record has multiple style jobs"
        job_id = job_ids[0]
    assert worker.claim_one(job_id) == job_id
    worker.execute(job_id)
    return gateway


@pytest.mark.parametrize("style", STYLES)
def test_four_styles_create_candidates_without_touching_archive(session_factory, owner_id, style):
    job_id, record_id = prepare_style(session_factory, owner_id, style)
    run_style(session_factory, style, record_id, "合成原话", job_id)
    with session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        run = session.query(StyleRun).one()
        assert candidate.style == style
        assert candidate.status == "PENDING"
        assert run.prompt_id == f"memory.style.{style.lower()}"
        assert len(run.prompt_sha256) == 64
        assert session.query(CurrentArchive).count() == 0
        from app.jobs.models import AnalysisJob

        assert session.get(AnalysisJob, job_id).status == "SUCCEEDED"


def test_edit_adopt_only_updates_review_draft_and_discard_keeps_original(
    session_factory, owner_id
):
    from tests.review.test_archive_service import make_candidate

    with session_factory() as session:
        record, _run, _fact = make_candidate(session, owner_id)
        record.content_hash = "a" * 64
        record_id = record.id
        session.commit()
    style_job_id, _ = prepare_style(session_factory, owner_id, "BAIMIAO", record=record)
    run_style(session_factory, "BAIMIAO", record_id, "事实候选文本", style_job_id)
    from app.styles.service import StyleError

    with session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        candidate_id = candidate.id
        service = StyleCandidateService(session)
        service.edit(owner_id, candidate_id, "用户修改后的风格稿")
        session.commit()
        with pytest.raises(StyleError) as missing_ack:
            service.adopt_to_review(owner_id, candidate_id, idempotency_key="adopt-1")
        assert missing_ack.value.code == "STYLE_REPLACE_ACK_REQUIRED"
        session.rollback()
        candidate = session.get(StyleCandidate, candidate_id)
        draft_id = service.adopt_to_review(
            owner_id, candidate_id, idempotency_key="adopt-1",
            acknowledge_replace=True,
        )
        session.commit()
        assert candidate.status == "ADOPTED"
        assert candidate.adopted_draft_id == draft_id
        assert session.query(CurrentArchive).count() == 0
        from app.review.models import ReviewDraft

        draft = session.get(ReviewDraft, draft_id)
        assert draft.text == "用户修改后的风格稿"
        # 重复同键不新增第二次保存/版本递增。
        version = draft.version
        assert service.adopt_to_review(owner_id, candidate_id, idempotency_key="adopt-1") == draft_id
        session.commit()
        session.refresh(draft)
        assert draft.version == version


def test_style_cannot_bypass_missing_fact_candidates(session_factory, owner_id):
    from app.review.models import ReviewDraft
    from app.styles.service import StyleError

    job_id, record_id = prepare_style(session_factory, owner_id, "BAIMIAO")
    run_style(session_factory, "BAIMIAO", record_id, "合成", job_id)
    with session_factory() as session:
        candidate = session.query(StyleCandidate).one()
        with pytest.raises(StyleError) as caught:
            StyleCandidateService(session).adopt_to_review(
                owner_id, candidate.id, idempotency_key="without-facts"
            )
        assert caught.value.code == "REVIEW_NO_CANDIDATES"
        session.rollback()
        assert session.query(ReviewDraft).count() == 0
        assert session.query(CurrentArchive).count() == 0


def test_invalid_style_options_and_cross_owner_rejected(session_factory, owner_id):
    from app.grants.service import GrantError, GrantService

    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id)
        with pytest.raises(GrantError) as caught:
            GrantService(session).preview(
                owner_id, "STYLE_REWRITE", [record.id],
                options={"style": "IMITATE_AUTHOR", "source_type": "ORIGINAL"},
            )
        assert caught.value.code == "GRANT_INVALID_OPTIONS"
