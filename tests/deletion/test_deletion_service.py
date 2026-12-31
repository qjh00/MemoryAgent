from __future__ import annotations

import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from app.deletion.service import DeletionError, DeletionScope, DeletionService
from app.exports.service import ExportScope, ExportService
from app.capture.models import SourceRecord
from app.review.models import CurrentArchive
from app.review.service import ReviewService
from tests.exports.test_export_service import make_archive


def test_cancel_preview_and_archive_only_keep_record(
    session_factory, owner_id, tmp_path
):
    with session_factory() as session:
        record, archive = make_archive(session, owner_id)
        original_hash = record.content_hash
        service = DeletionService(
            session, manifest_path=tmp_path / "deletions.jsonl", export_root=tmp_path / "exports"
        )
        scope = DeletionScope("RECORDS", record_ids=(record.id,), mode="ARCHIVE")
        preview = service.preview(owner_id, scope)
        assert preview["record_count"] == 1
        assert preview["archive_count"] == 1
        assert service.execute(owner_id, scope, "archive-delete-1") is not None
        session.commit()
        assert record.deleted_at is None
        assert record.content_hash == original_hash
        with pytest.raises(Exception) as caught:
            ReviewService(session).get_archive(owner_id, record.id)
        assert caught.value.code == "ARCHIVE_NOT_FOUND"
        assert service.preview(owner_id, scope)["archive_count"] == 0


def test_record_deletion_purges_content_candidates_and_archive_and_writes_safe_tombstone(
    session_factory, owner_id, tmp_path
):
    manifest = tmp_path / "deletions.jsonl"
    with session_factory() as session:
        record, archive = make_archive(session, owner_id, text="虚拟秘密原话XYZ", confirm_text="虚拟正式档案ABC")
        record.event_time_text = "虚拟秘密事件时间"
        session.commit()
        service = DeletionService(session, manifest_path=manifest, export_root=tmp_path / "exports")
        scope = DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD")
        operation = service.execute(owner_id, scope, "record-delete-1")
        session.commit()
        service.sync_manifest(operation.id)
        session.commit()
        assert operation.status == "COMMITTED"
        assert operation.manifest_synced is True
        assert record.deleted_at is not None
        assert "虚拟秘密" not in record.current_text
        assert record.event_time_text is None
        assert record.event_time_value is None
        with pytest.raises(Exception):
            ReviewService(session).get_archive(owner_id, record.id)
        from app.review.models import ArchiveSourceLink, CurrentArchive, ReviewDraft
        from app.workflows.models import FactCandidate, FactExtractionRun

        assert session.query(CurrentArchive).count() == 0
        assert session.query(ArchiveSourceLink).count() == 0
        assert session.query(ReviewDraft).count() == 0
        assert session.query(FactCandidate).count() == 0
        assert session.query(FactExtractionRun).count() == 0
        raw = manifest.read_text(encoding="utf-8")
        assert record.id in raw
        assert "虚拟秘密" not in raw and "XYZ" not in raw and "ABC" not in raw
        event = json.loads(raw.splitlines()[0])
        assert event["schema_version"] == "deletion-manifest-v1"
        assert event["tombstones"][0]["target_type"] == "RECORD"


def test_idempotent_replay_conflict_and_cross_owner(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=tmp_path
        )
        scope = DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD")
        first = service.execute(owner_id, scope, "same-delete-key")
        session.commit()
        replay = service.execute(owner_id, scope, "same-delete-key")
        assert replay.id == first.id
        with pytest.raises(DeletionError) as caught:
            service.execute(
                owner_id,
                DeletionScope("DAY", record_day=date(2026, 12, 14), mode="RECORD"),
                "same-delete-key",
            )
        assert caught.value.code == "DELETION_IDEMPOTENCY_REUSED"
        with pytest.raises(DeletionError) as caught:
            service.execute("f" * 36, scope, "other-owner")
        assert caught.value.code in {"DELETION_NOT_VISIBLE", "DELETION_EMPTY_SCOPE"}


def test_record_scope_rejects_more_than_500_ids_before_lookup(
    session_factory, owner_id, tmp_path
):
    with session_factory() as session:
        service = DeletionService(
            session,
            manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
        )
        scope = DeletionScope(
            "RECORDS", record_ids=tuple(f"r{i:033d}" for i in range(501))
        )
        with pytest.raises(DeletionError) as caught:
            service.preview(owner_id, scope)
        assert caught.value.code == "DELETION_SCOPE_INVALID"


def test_all_requires_exact_phrase_and_day_scope(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        first, _ = make_archive(session, owner_id)
        second, _ = make_archive(session, owner_id, text="另一条合成记录")
        service = DeletionService(
            session,
            manifest_path=tmp_path / "log.jsonl",
            export_root=tmp_path,
            backup_root=tmp_path / "backup",
        )
        with pytest.raises(DeletionError) as caught:
            service.execute(
                owner_id, DeletionScope("ALL", mode="RECORD"), "all-wrong", confirmation="删除"
            )
        assert caught.value.code == "DELETION_CONFIRMATION_REQUIRED"
        operation = service.execute(
            owner_id, DeletionScope("ALL", mode="RECORD"), "all-right", confirmation="删除全部"
        )
        session.commit()
        assert operation.record_count == 2
        assert service.preview(
            owner_id, DeletionScope("ALL", mode="RECORD")
        )["record_count"] == 0


def test_export_containing_deleted_text_is_revoked_and_file_removed(
    session_factory, owner_id, tmp_path
):
    export_root = tmp_path / "exports"
    with session_factory() as session:
        record, _archive = make_archive(session, owner_id)
        export_service = ExportService(session, export_root=export_root)
        export_job = export_service.create(
            owner_id, ExportScope("RECORDS", record_ids=(record.id,)), "before-delete"
        )
        session.commit()
        zip_path, _ = export_service.get_download(owner_id, export_job.id)
        assert zip_path.exists()
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=export_root
        )
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "delete-with-export",
        )
        session.commit()
        service.cleanup_after_commit(operation.id)
        session.commit()
        assert not zip_path.exists()
        session.expire_all()
        from app.exports.models import ExportJob

        revoked = session.get(ExportJob, export_job.id)
        assert revoked.status == "REVOKED"
        with pytest.raises(Exception):
            ExportService(session, export_root=export_root).get_download(owner_id, export_job.id)


def test_deleted_record_fails_existing_grant_scope_check(
    session_factory, owner_id, tmp_path
):
    from app.grants.service import GrantError, GrantService
    from tests.jobs.factories import make_confirmed_grant

    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        grant = make_confirmed_grant(session, owner_id, records=[record])
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=tmp_path
        )
        service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "stop-pending-job",
        )
        session.commit()
        with pytest.raises(GrantError) as caught:
            GrantService(session).assert_scope_current(grant)
        assert caught.value.code == "GRANT_SCOPE_CHANGED"


def test_export_cleanup_failure_is_reported_partial(
    session_factory, owner_id, tmp_path, monkeypatch
):
    export_root = tmp_path / "exports"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        export_service = ExportService(session, export_root=export_root)
        job = export_service.create(
            owner_id, ExportScope("RECORDS", record_ids=(record.id,)), "locked-export"
        )
        session.commit()
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=export_root
        )
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "locked-export-delete",
        )
        session.commit()

        def fail_unlink(*args, **kwargs):
            raise PermissionError("synthetic locked zip")

        monkeypatch.setattr(Path, "unlink", fail_unlink)
        service.cleanup_after_commit(operation.id)
        session.commit()
        assert operation.cleanup_status == "PARTIAL_FAILURE"
        assert operation.error_code == "EXPORT_CLEANUP_FAILED"
        # 物理文件删除失败也必须先撤销下载权限，不能继续暴露旧 ZIP。
        session.refresh(job)
        assert job.status == "REVOKED"
        assert job.file_path is None
        from app.exports.service import ExportError

        with pytest.raises(ExportError) as denied:
            ExportService(session, export_root=export_root).get_download(owner_id, job.id)
        assert denied.value.code == "EXPORT_NOT_READY"


def test_manifest_failure_is_pending_and_retry_is_idempotent(
    session_factory, owner_id, tmp_path, monkeypatch
):
    manifest = tmp_path / "log.jsonl"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        service = DeletionService(session, manifest_path=manifest, export_root=tmp_path)
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "manifest-retry",
        )
        session.commit()

        def broken_append(path, payload):
            raise OSError("synthetic read-only manifest")

        monkeypatch.setattr(service, "_append_manifest", broken_append)
        with pytest.raises(OSError):
            service.sync_manifest(operation.id)
        session.rollback()
        operation = session.get(type(operation), operation.id)
        assert operation.manifest_synced is False
        monkeypatch.undo()
        service.sync_manifest(operation.id)
        session.commit()
        service.sync_manifest(operation.id)
        session.commit()
        assert len(manifest.read_text(encoding="utf-8").splitlines()) == 1


def test_sqlite_file_residual_is_measured_not_promised_erased(
    session_factory, owner_id, tmp_path
):
    secret = "SQLITE_PAGE_RESIDUE_SECRET_7f3a"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id, text=secret, confirm_text=secret + "_ARCHIVE")
        service = DeletionService(
            session, manifest_path=tmp_path / "log.jsonl", export_root=tmp_path
        )
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "residual-check",
        )
        session.commit()
        database_url = session.bind.url.database
    # 不 checkpoint、不 VACUUM；这里只观察普通删除后的真实文件边界。
    database = Path(database_url)
    files = [database]
    for suffix in ("-wal", "-shm"):
        candidate = Path(str(database) + suffix)
        if candidate.exists():
            files.append(candidate)
    residuals = {
        file.name: secret.encode("utf-8") in file.read_bytes()
        for file in files if file.is_file()
    }
    assert database.is_file()
    # 无论是否残留，都不能把该实验解释成“磁盘已彻底擦除”。
    assert set(residuals).issubset({database.name, database.name + "-wal", database.name + "-shm"})
    print("SQLITE_RESIDUAL_OBSERVED", residuals)


def test_restore_replay_prevents_old_backup_content_resurrection(
    session_factory, owner_id, tmp_path
):
    manifest = tmp_path / "log.jsonl"
    with session_factory() as session:
        record, archive = make_archive(session, owner_id, text="备份中旧原话秘密")
        archive_id = archive.id
        service = DeletionService(session, manifest_path=manifest, export_root=tmp_path)
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "before-restore",
        )
        session.commit()
        service.sync_manifest(operation.id)
        session.commit()
        # 用独立会话模拟旧备份恢复，避免当前 ORM 身份映射掩盖真实插入。
        record_id = record.id
        created_at = record.created_at
        old_hash = record.content_hash
        session.expunge_all()
        with session_factory() as restored:
            restored.execute(
                SourceRecord.__table__.update().where(SourceRecord.id == record_id).values(
                    current_text="备份中旧原话秘密", deleted_at=None,
                )
            )
            restored.execute(CurrentArchive.__table__.insert().values(
                id=archive_id, owner_id=owner_id, source_record_id=record_id,
                current_text="备份中旧正式版", event_time_json={}, uncertainty_json=[],
                source_content_hash=old_hash, draft_version=1, version=1,
                confirmed_at=created_at, created_at=created_at, updated_at=created_at,
                confirm_key="old-backup",
            ))
            restored.commit()
        from app.deletion.restore import replay_manifest_file

        record = session.get(SourceRecord, record_id)
        result = replay_manifest_file(session, manifest)
        session.commit()
        assert result["records"] >= 1
        assert "备份中旧原话秘密" not in record.current_text
        assert record.deleted_at is not None
        assert session.query(CurrentArchive).count() == 0
        # 重放第二次不报错；本次没有恢复旧正文，因此变更计数为 0。
        second = replay_manifest_file(session, manifest)
        assert second["records"] == 0
        assert record.deleted_at is not None
