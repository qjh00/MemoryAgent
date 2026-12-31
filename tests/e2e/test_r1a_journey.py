from __future__ import annotations

import json
import zipfile
from pathlib import Path

from app.backup.restore import RestoreService
from app.backup.service import BackupService
from app.deletion.service import DeletionScope, DeletionService
from app.exports.service import ExportScope, ExportService
from app.model_gateway.base import ModelResponse
from app.model_gateway.fake import FakeModelGateway
from app.review.service import ReviewService
from tests.workflows.test_fact import extraction_json, prepare_job, run_fact_job


def test_r1a_invalid_model_output_cannot_become_archive(session_factory, owner_id):
    from app.jobs.models import AnalysisJob
    from app.review.models import CurrentArchive
    from app.workflows.models import FactCandidate

    text = "E2E无效输出合成记录"
    job_id, record_id = prepare_job(session_factory, owner_id, text)
    gateway = FakeModelGateway([ModelResponse(content='{"schema_version": "wrong"}')])
    run_fact_job(session_factory, job_id, gateway)
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.status == "FAILED_FINAL"
        assert session.query(FactCandidate).count() == 0
        assert session.query(CurrentArchive).count() == 0
        review = ReviewService(session)
        try:
            review.initialize_from_latest_run(owner_id, record_id)
        except Exception as exc:
            assert getattr(exc, "code", "") in {"REVIEW_NO_CANDIDATES", "REVIEW_NO_PENDING_CANDIDATE", "REVIEW_RUN_NOT_FOUND"}
        else:
            raise AssertionError("invalid model output unexpectedly initialized review")


def test_r1a_model_timeout_preserves_record_and_new_grant_can_retry_and_confirm(
    session_factory, owner_id
):
    from app.jobs.models import AnalysisJob
    from app.jobs.service import JobService
    from app.model_gateway.base import ErrorClass, ModelGatewayError
    from app.capture.models import SourceRecord
    from app.review.models import CurrentArchive
    from app.workflows.models import FactCandidate

    text = "E2E超时重试合成记录：昨天和小甲在西湖边。"
    first_job_id, record_id = prepare_job(session_factory, owner_id, text)
    with session_factory() as session:
        first_job = session.get(AnalysisJob, first_job_id)
        first_job.max_attempts = 1
        session.commit()

    timeout_gateway = FakeModelGateway([
        lambda request: (_ for _ in ()).throw(ModelGatewayError(ErrorClass.TRANSIENT))
    ])
    run_fact_job(session_factory, first_job_id, timeout_gateway)
    with session_factory() as session:
        first_job = session.get(AnalysisJob, first_job_id)
        assert first_job.status == "FAILED_FINAL"
        assert first_job.error_code == "ALL_ITEMS_FAILED"
        assert first_job.items[0].error_code == "MAX_ATTEMPTS_EXHAUSTED"
        assert session.get(SourceRecord, record_id).current_text == text
        assert session.query(FactCandidate).count() == 0
        assert session.query(CurrentArchive).count() == 0

    with session_factory() as session:
        from tests.jobs.factories import make_confirmed_grant

        record = session.get(SourceRecord, record_id)
        second_grant = make_confirmed_grant(session, owner_id, records=[record])
        second_job = JobService(session).create(
            owner_id, second_grant.id, max_attempts=1, idempotency_key="fact-retry-e2e-2"
        )
        session.commit()
        second_job_id = second_job.id

    success_gateway = FakeModelGateway([
        lambda request: ModelResponse(
            content=extraction_json(record_id, request.input_data["text"])
        )
    ])
    run_fact_job(session_factory, second_job_id, success_gateway)
    with session_factory() as session:
        assert session.get(AnalysisJob, second_job_id).status == "SUCCEEDED"
        review = ReviewService(session)
        draft = review.initialize_from_latest_run(owner_id, record_id)
        archive = review.confirm(
            owner_id, record_id, text=draft.text, version=draft.version,
            confirm_key="e2e-timeout-retry-confirm",
        )
        session.commit()
        assert archive.source_record_id == record_id
        assert session.query(CurrentArchive).count() == 1


def test_r1a_synthetic_capture_to_archive_export_delete_and_isolated_restore(
    session_factory, owner_id, tmp_path
):
    text = "E2E合成记录：昨天和小甲在杭州西湖边散步。"
    job_id, record_id = prepare_job(session_factory, owner_id, text)
    gateway = FakeModelGateway([
        lambda request: ModelResponse(
            content=extraction_json(record_id, request.input_data["text"]),
            input_tokens=12, output_tokens=34,
        )
    ])
    run_fact_job(session_factory, job_id, gateway)
    assert gateway.call_count == 1

    with session_factory() as session:
        review = ReviewService(session)
        draft = review.initialize_from_latest_run(owner_id, record_id)
        archive = review.confirm(
            owner_id, record_id, text=draft.text, version=draft.version,
            confirm_key="e2e-confirm-1",
        )
        archive_id = archive.id
        session.commit()

    export_root = tmp_path / "exports"
    with session_factory() as session:
        exporter = ExportService(session, export_root=export_root)
        export = exporter.create(
            owner_id, ExportScope("RECORDS", record_ids=(record_id,)), "e2e-export"
        )
        session.commit()
        zip_path, _ = exporter.get_download(owner_id, export.id)
        with zipfile.ZipFile(zip_path) as zf:
            markdown = zf.read("records/001.md").decode("utf-8")
            assert text in markdown
            assert "昨天和小甲在杭州西湖边散步" in markdown

    manifest_log = tmp_path / "deletion-log" / "deletions.jsonl"
    with session_factory() as session:
        deletion = DeletionService(
            session, manifest_path=manifest_log, export_root=export_root
        )
        operation = deletion.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record_id,), mode="RECORD"),
            "e2e-delete",
        )
        deletion.sync_manifest(operation.id)
        deletion.cleanup_after_commit(operation.id)
        session.commit()
        assert not zip_path.exists()

    database = Path(session_factory.kw["bind"].url.database)
    backup = BackupService(database, tmp_path / "backup").create_backup(reason="MANUAL")
    restored = RestoreService(
        backup.manifest_path, tmp_path / "isolated", deletion_manifest=manifest_log
    ).restore()
    assert restored["status"] == "READY_ISOLATED"
    assert restored["checks"]["record_rows"] == 1
    assert restored["checks"]["visible_records"] == 0
    assert restored["checks"]["current_archives"] == 0
    assert restored["checks"]["deletion_replay"]["tombstones"] >= 1
    report = Path(restored["report_path"]).read_text(encoding="utf-8")
    assert text not in report
    assert archive_id
    assert job_id
    # 隔离库是删除后快照；再模拟旧备份正文恢复，重放必须清除。
    from app.db.session import create_database_engine, create_session_factory
    from app.capture.models import SourceRecord

    engine = create_database_engine(restored["database_path"])
    try:
        factory = create_session_factory(engine)
        with factory() as session:
            record = session.get(SourceRecord, record_id)
            assert record.current_text == "[记录已删除]"
            assert record.deleted_at is not None
    finally:
        engine.dispose()
