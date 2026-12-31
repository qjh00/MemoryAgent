from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.backup.service import BackupError, BackupService
from app.capture.models import SourceRecord
from app.db.models import AppUser
from app.deletion.models import DeletionOperation, DeletionTombstone
from app.deletion.service import DeletionError, DeletionScope, DeletionService
from app.exports.models import ExportJob
from app.exports.service import ExportScope, ExportService
from tests.exports.test_export_service import make_archive

RECORD_DAY = date(2026, 12, 14)
OTHER_OWNER = "other-deletion-owner"


def _scope(scope_type: str) -> DeletionScope:
    if scope_type == "DAY":
        return DeletionScope("DAY", record_day=RECORD_DAY, mode="RECORD")
    return DeletionScope("ALL", mode="RECORD")


def _service(session, tmp_path: Path) -> DeletionService:
    return DeletionService(
        session,
        manifest_path=tmp_path / "deletions.jsonl",
        export_root=tmp_path / "exports",
        backup_root=tmp_path / "backup",
    )


def _add_other_owner(session) -> None:
    session.add(AppUser(id=OTHER_OWNER, display_name=None, status="ACTIVE"))
    session.commit()


def test_default_pre_delete_backup_uses_project_root_for_demo_database(
    session_factory, owner_id, tmp_path, monkeypatch
):
    captured = {}

    class FakeBackup:
        manifest_path = tmp_path / "verified-manifest.json"

    class FakeBackupService:
        def __init__(self, database_path, backup_root, secondary_root=None):
            captured["backup_root"] = Path(backup_root)

        def create_backup(self, reason):
            captured["reason"] = reason
            return FakeBackup()

        def verify_backup(self, manifest_path):
            return {"verified": True}

    monkeypatch.setattr("app.backup.service.BackupService", FakeBackupService)
    with session_factory() as session:
        make_archive(session, owner_id)
        service = DeletionService(
            session,
            manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
            database_path=Path.cwd() / "data" / "demo" / "t14-demo.sqlite3",
        )
        scope = DeletionScope("DAY", record_day=RECORD_DAY, mode="RECORD")
        service.preview(owner_id, scope)
        service.execute(owner_id, scope, "default-project-backup")

    assert captured["reason"] == "PRE_HIGH_IMPACT"
    assert captured["backup_root"] == Path(__file__).resolve().parents[2] / "backup"


@pytest.mark.parametrize("scope_type", ["DAY", "ALL"])
def test_high_impact_delete_has_verified_pre_delete_backup_and_owner_scope(
    session_factory, owner_id, tmp_path, scope_type
):
    database = Path(session_factory.kw["bind"].url.database)
    backup_root = tmp_path / "backup"
    with session_factory() as session:
        first, _ = make_archive(session, owner_id, text="高影响备份前原话一")
        second, _ = make_archive(
            session, owner_id, text="高影响备份前原话二", day=RECORD_DAY + timedelta(days=1)
        )
        _add_other_owner(session)
        other, _ = make_archive(session, OTHER_OWNER, text="其他 owner 的合成记录")
        first_id, second_id, other_id = first.id, second.id, other.id
        operation = _service(session, tmp_path).execute(
            owner_id,
            _scope(scope_type),
            f"backup-success-{scope_type}",
            confirmation="删除全部",
        )
        session.commit()
        assert operation.record_count == (1 if scope_type == "DAY" else 2)
        replay = _service(session, tmp_path).execute(
            owner_id,
            _scope(scope_type),
            f"backup-success-{scope_type}",
            confirmation="删除全部",
        )
        assert replay.id == operation.id
        assert session.get(type(other), other_id).deleted_at is None
        if scope_type == "DAY":
            assert session.get(type(second), second_id).deleted_at is None

    manifests = list(backup_root.glob("*.json"))
    assert len(manifests) == 1
    verifier = BackupService(database, backup_root)
    verified = verifier.verify_backup(manifests[0])
    assert verified["manifest"]["reason"] == "PRE_HIGH_IMPACT"
    assert verified["manifest"]["encrypted"] is False
    assert verified["deletion_watermark"]["operation_count"] == 0

    connection = sqlite3.connect(verified["database_path"])
    try:
        rows = dict(connection.execute(
            "SELECT id, deleted_at FROM source_record WHERE id IN (?, ?, ?)",
            (first_id, second_id, other_id),
        ).fetchall())
        assert rows[first_id] is None
        assert rows[other_id] is None
        if scope_type == "DAY":
            assert rows[second_id] is None
        else:
            assert second_id in rows
    finally:
        connection.close()


@pytest.mark.parametrize("scope_type", ["DAY", "ALL"])
def test_secondary_backup_failure_blocks_high_impact_delete(
    session_factory, owner_id, tmp_path, scope_type
):
    secondary_file = tmp_path / "secondary-not-directory"
    secondary_file.write_text("not a directory", encoding="utf-8")
    with session_factory() as session:
        record, _ = make_archive(session, owner_id, text="第二备份失败不得删除的合成记录")
        record_id = record.id
        service = DeletionService(
            session,
            manifest_path=tmp_path / "deletions.jsonl",
            export_root=tmp_path / "exports",
            backup_root=tmp_path / "backup",
            secondary_root=secondary_file,
        )
        with pytest.raises(DeletionError) as caught:
            service.execute(
                owner_id,
                _scope(scope_type),
                f"secondary-backup-failure-{scope_type}",
                confirmation="删除全部",
            )
        assert caught.value.code == "DELETION_BACKUP_FAILED"
        session.rollback()
        assert session.get(SourceRecord, record_id).deleted_at is None
        assert session.query(DeletionOperation).count() == 0


@pytest.mark.parametrize("scope_type", ["DAY", "ALL"])
def test_backup_failure_blocks_database_delete_and_export_revocation(
    session_factory, owner_id, tmp_path, monkeypatch, scope_type
):
    export_root = tmp_path / "exports"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id, text="备份失败不得删除的原话")
        record_id = record.id
        exports = ExportService(session, export_root=export_root)
        job = exports.create(
            owner_id, ExportScope("RECORDS", record_ids=(record_id,)), "export-before-failed-backup"
        )
        session.commit()
        zip_path, _ = exports.get_download(owner_id, job.id)
        job_id = job.id

        def fail_backup(*_args, **_kwargs):
            raise BackupError("BACKUP_SOURCE_MISSING")

        monkeypatch.setattr(BackupService, "create_backup", fail_backup)
        with pytest.raises(DeletionError) as caught:
            _service(session, tmp_path).execute(
                owner_id,
                _scope(scope_type),
                f"backup-failure-{scope_type}",
                confirmation="删除全部",
            )
        assert caught.value.code == "DELETION_BACKUP_FAILED"
        session.rollback()

        refreshed = session.get(SourceRecord, record_id)
        assert refreshed.deleted_at is None
        assert refreshed.current_text == "备份失败不得删除的原话"
        assert session.query(DeletionOperation).count() == 0
        assert session.query(DeletionTombstone).count() == 0
        refreshed_job = session.get(ExportJob, job_id)
        assert refreshed_job.status == "READY"
        assert refreshed_job.file_path is not None
        assert zip_path.is_file()
        assert not (tmp_path / "deletions.jsonl").exists()


def test_single_record_delete_does_not_create_backup(
    session_factory, owner_id, tmp_path, monkeypatch
):
    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        record_id = record.id

        def unexpected_backup(*_args, **_kwargs):
            raise AssertionError("single-record deletion must not require a backup")

        monkeypatch.setattr(BackupService, "create_backup", unexpected_backup)
        operation = _service(session, tmp_path).execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record_id,), mode="RECORD"),
            "single-record-no-backup",
        )
        session.commit()
        assert operation.record_count == 1
        assert not (tmp_path / "backup").exists()


def test_uncommitted_write_is_not_mixed_into_pre_delete_backup(
    session_factory, owner_id, tmp_path, monkeypatch
):
    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        session.execute(
            SourceRecord.__table__.update()
            .where(SourceRecord.id == record.id)
            .values(current_text="未提交的其他修改")
        )

        def unexpected_backup(*_args, **_kwargs):
            raise AssertionError("uncommitted transaction must be rejected before backup")

        monkeypatch.setattr(BackupService, "create_backup", unexpected_backup)
        with pytest.raises(DeletionError) as caught:
            _service(session, tmp_path).execute(
                owner_id, _scope("DAY"), "clean-transaction-required"
            )
        assert caught.value.code == "DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION"
        session.rollback()
        session.expire_all()
        assert session.get(SourceRecord, record.id).deleted_at is None
