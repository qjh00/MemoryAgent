from __future__ import annotations

import json
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.db.base import utc_now
from app.exports.service import ExportError, ExportScope, ExportService
from app.review.service import ReviewService
from tests.review.test_archive_service import make_candidate


def make_archive(session, owner_id, *, text="导出原话包含中文😊", confirm_text="正式版：蓝鲸", day=date(2026, 12, 14)):
    record, _run, candidate = make_candidate(session, owner_id, text=text)
    record.record_date = day
    service = ReviewService(session)
    draft = service.initialize_from_latest_run(owner_id, record.id)
    archive = service.confirm(
        owner_id, record.id, text=confirm_text, version=draft.version,
        confirm_key=f"export-{record.id}",
    )
    session.commit()
    return record, archive


def test_day_zip_is_standalone_utf8_and_excludes_sensitive_or_draft_text(
    session_factory, owner_id, tmp_path
):
    with session_factory() as session:
        record, archive = make_archive(session, owner_id)
        later, _run, _candidate = make_candidate(session, owner_id, text="稍后记录原话")
        later.record_date = date(2026, 12, 14)
        draft = ReviewService(session).initialize_from_latest_run(owner_id, later.id)
        ReviewService(session).save(
            owner_id, later.id, text="不应导出的稍后草稿秘密", version=draft.version,
            action="LATER",
        )
        session.commit()
        service = ExportService(session, export_root=tmp_path)
        preview = service.preview(owner_id, ExportScope("DAY", record_day=date(2026, 12, 14)))
        assert preview["record_count"] == 2
        assert preview["archive_count"] == 1
        job = service.create(
            owner_id, ExportScope("DAY", record_day=date(2026, 12, 14)), "export-day-1"
        )
        session.commit()
        path, _ = service.get_download(owner_id, job.id)
        assert path.is_file()
        with zipfile.ZipFile(path) as zf:
            assert zf.testzip() is None
            names = zf.namelist()
            assert "manifest.json" in names and "index.json" in names
            assert all(not name.startswith("/") and ".." not in Path(name).parts for name in names)
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            index = json.loads(zf.read("index.json").decode("utf-8"))
            markdown = zf.read("records/001.md").decode("utf-8")
            assert manifest["record_count"] == 2
            assert len(index["records"]) == 2
            assert "蓝鲸" in markdown
            assert "导出原话包含中文😊" in markdown
            assert "不应导出的稍后草稿秘密" not in zf.read("index.json").decode("utf-8")
            assert "PASSWORD" not in markdown.upper()
            assert "memory.fact.extract.v1.md" not in "".join(names)
            assert index["records"][0]["model_run_metadata"] == []


def test_explicit_scope_rejects_cross_owner_missing_and_empty(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        service = ExportService(session, export_root=tmp_path)
        with pytest.raises(ExportError) as caught:
            service.preview(owner_id, ExportScope("RECORDS", record_ids=(record.id, "x" * 36)))
        assert caught.value.code == "EXPORT_SCOPE_NOT_VISIBLE"
        with pytest.raises(ExportError) as caught:
            service.create(owner_id, ExportScope("DAY", record_day=date(2030, 1, 1)), "empty")
        assert caught.value.code == "EXPORT_EMPTY_SCOPE"
        with pytest.raises(ExportError) as caught:
            service.get_download("another-owner", record.id)
        assert caught.value.code == "EXPORT_NOT_FOUND"


def test_idempotency_expiry_and_path_containment(session_factory, owner_id, tmp_path):
    now = utc_now()
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        service = ExportService(session, export_root=tmp_path, clock=lambda: now)
        scope = ExportScope("RECORDS", record_ids=(record.id,))
        first = service.create(owner_id, scope, "same-key")
        session.commit()
        replay = service.create(owner_id, scope, "same-key")
        assert replay.id == first.id
        with pytest.raises(ExportError) as caught:
            service.create(
                owner_id, ExportScope("DAY", record_day=date(2026, 12, 13)), "same-key"
            )
        assert caught.value.code == "EXPORT_IDEMPOTENCY_REUSED"
        expired = ExportService(
            session, export_root=tmp_path, clock=lambda: now + timedelta(minutes=16)
        )
        with pytest.raises(ExportError) as caught:
            expired.get_download(owner_id, first.id)
        assert caught.value.code == "EXPORT_EXPIRED"


def test_scope_limits_duplicates_and_deleted_ids(session_factory, owner_id):
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        service = ExportService(session, export_root=Path("unused"))
        with pytest.raises(ExportError) as caught:
            service.resolve_records(owner_id, ExportScope("RECORDS", record_ids=()))
        assert caught.value.code == "EXPORT_SCOPE_SIZE_INVALID"
        with pytest.raises(ExportError) as caught:
            service.resolve_records(
                owner_id, ExportScope("RECORDS", record_ids=(record.id, record.id))
            )
        assert caught.value.code == "EXPORT_SCOPE_DUPLICATE_ID"
        with pytest.raises(ExportError) as caught:
            service.resolve_records(
                owner_id, ExportScope("RECORDS", record_ids=tuple("r" * 36 for _ in range(51)))
            )
        assert caught.value.code == "EXPORT_SCOPE_SIZE_INVALID"
        record.deleted_at = utc_now()
        session.flush()
        with pytest.raises(ExportError) as caught:
            service.preview(owner_id, ExportScope("RECORDS", record_ids=(record.id,)))
        assert caught.value.code == "EXPORT_SCOPE_NOT_VISIBLE"


def test_exactly_fifty_original_only_records_can_export(session_factory, owner_id, tmp_path):
    from tests.grants.factories import create_record

    with session_factory() as session:
        records = [create_record(session, owner_id, text=f"批量原话 {i}") for i in range(50)]
        session.commit()
        scope = ExportScope("RECORDS", record_ids=tuple(record.id for record in records))
        service = ExportService(session, export_root=tmp_path)
        preview = service.preview(owner_id, scope)
        assert preview["record_count"] == 50
        assert preview["archive_count"] == 0
        assert preview["original_only_count"] == 50
        job = service.create(owner_id, scope, "fifty-records")
        session.commit()
        path, _ = service.get_download(owner_id, job.id)
        with zipfile.ZipFile(path) as zf:
            markdown_names = [name for name in zf.namelist() if name.startswith("records/")]
            assert len(markdown_names) == 50
            assert "本条尚无用户确认的当前正式版" in zf.read("records/001.md").decode("utf-8")


def test_unknown_time_conflict_and_missing_or_escaping_file(
    session_factory, owner_id, tmp_path
):
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        record.event_time_precision = "FUZZY"
        record.event_time_value = None
        record.event_time_text = "大概那年冬天"
        record.event_time_status = "CONFLICT"
        session.flush()
        service = ExportService(session, export_root=tmp_path)
        scope = ExportScope("RECORDS", record_ids=(record.id,))
        preview = service.preview(owner_id, scope)
        assert preview["unknown_time_count"] == 0
        assert preview["conflict_count"] == 1
        job = service.create(owner_id, scope, "file-checks")
        session.commit()
        path, _ = service.get_download(owner_id, job.id)
        with zipfile.ZipFile(path) as zf:
            index = json.loads(zf.read("index.json").decode("utf-8"))
            assert index["records"][0]["event_time"]["status"] == "CONFLICT"
            assert "大概那年冬天" in zf.read("records/001.md").decode("utf-8")
        path.unlink()
        with pytest.raises(ExportError) as caught:
            service.get_download(owner_id, job.id)
        assert caught.value.code == "EXPORT_FILE_MISSING"
        job.file_path = "../../outside.zip"
        session.flush()
        with pytest.raises(ExportError) as caught:
            service.get_download(owner_id, job.id)
        assert caught.value.code == "EXPORT_FILE_MISSING"


def test_other_owner_cannot_access_or_replay_export(
    session_factory, owner_id, tmp_path
):
    from app.db.models import AppUser

    other_owner = "f" * 36
    with session_factory() as session:
        session.add(AppUser(id=other_owner, status="ACTIVE"))
        record, _archive = make_archive(session, owner_id)
        service = ExportService(session, export_root=tmp_path)
        scope = ExportScope("RECORDS", record_ids=(record.id,))
        job = service.create(owner_id, scope, "owner-only")
        session.commit()
        with pytest.raises(ExportError) as caught:
            service.get_download(other_owner, job.id)
        assert caught.value.code == "EXPORT_NOT_FOUND"
        with pytest.raises(ExportError) as caught:
            service.create(other_owner, scope, "owner-only")
        assert caught.value.code == "EXPORT_SCOPE_NOT_VISIBLE"


def test_failed_generation_marks_job_and_leaves_no_zip(
    session_factory, owner_id, tmp_path, monkeypatch
):
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        service = ExportService(session, export_root=tmp_path)

        def broken_documents(job, records, scope=None):
            raise OSError("synthetic disk full")

        monkeypatch.setattr(service, "_build_documents", broken_documents)
        with pytest.raises(OSError, match="synthetic disk full"):
            service.create(
                owner_id,
                ExportScope("RECORDS", record_ids=(record.id,)),
                "will-fail",
            )
        session.commit()
        from app.exports.models import ExportJob

        job = session.query(ExportJob).filter_by(idempotency_key="will-fail").one()
        assert job.status == "FAILED"
        assert job.error_code == "EXPORT_GENERATION_FAILED"
        assert job.file_path is None
        assert not list(tmp_path.glob("*/*.zip"))
