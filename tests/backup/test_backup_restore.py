from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.backup.service import BackupError, BackupService
from app.db.base import utc_now
from app.deletion.service import DeletionScope, DeletionService
from tests.exports.test_export_service import make_archive


def test_online_backup_integrity_hash_and_daily_idempotency(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    root = tmp_path / "backup"
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    with session_factory() as session:
        make_archive(session, owner_id)
        session.commit()
    service = BackupService(database, root, clock=lambda: now)
    first = service.create_backup(reason="DAILY")
    second = service.create_backup(reason="DAILY")
    assert first.backup_id == second.backup_id
    assert Path(first.database_path).is_file()
    manifest = json.loads(Path(first.manifest_path).read_text(encoding="utf-8"))
    assert manifest["encrypted"] is False
    # 从数据库动态读取 head 版本，避免 Alembic 迁移升级后硬编码版本漂移
    conn = sqlite3.connect(first.database_path)
    try:
        expected_head = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        conn.close()
    assert manifest["alembic_revision"] == expected_head, (
        f"manifest alembic_revision={manifest['alembic_revision']} "
        f"!= expected head={expected_head}"
    )
    raw = Path(first.database_path).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == manifest["sha256"]
    connection = sqlite3.connect(first.database_path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("SELECT count(*) FROM source_record").fetchone()[0] == 1
    finally:
        connection.close()


def test_backup_replicates_verified_database_and_manifest_to_second_root(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
        session.commit()
    primary = tmp_path / "backup"
    secondary = tmp_path / "second-disk"
    service = BackupService(database, primary, secondary_root=secondary)
    backup = service.create_backup(reason="MANUAL")
    target_db = secondary / Path(backup.database_path).name
    target_manifest = secondary / Path(backup.manifest_path).name
    assert target_db.is_file() and target_manifest.is_file()
    assert hashlib.sha256(target_db.read_bytes()).hexdigest() == json.loads(
        Path(backup.manifest_path).read_text(encoding="utf-8")
    )["sha256"]
    assert target_manifest.read_bytes() == Path(backup.manifest_path).read_bytes()


def test_daily_reuse_still_repairs_missing_secondary_copy(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
        session.commit()
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    primary = tmp_path / "backup"
    secondary = tmp_path / "second-disk"
    first = BackupService(database, primary, clock=lambda: now).create_backup(reason="DAILY")
    assert not secondary.exists()

    reused = BackupService(
        database, primary, clock=lambda: now, secondary_root=secondary
    ).create_backup(reason="DAILY")
    assert reused.backup_id == first.backup_id
    assert (secondary / Path(first.database_path).name).is_file()
    assert (secondary / Path(first.manifest_path).name).is_file()


def test_secondary_copy_failure_makes_backup_fail(session_factory, owner_id, tmp_path):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
        session.commit()
    secondary_file = tmp_path / "not-a-directory"
    secondary_file.write_text("x", encoding="utf-8")
    service = BackupService(
        database, tmp_path / "backup", secondary_root=secondary_file
    )
    with pytest.raises(BackupError) as caught:
        service.create_backup(reason="MANUAL")
    assert caught.value.code == "BACKUP_SECONDARY_COPY_FAILED"


def test_backup_with_concurrent_writer_is_integrity_checked(
    session_factory, owner_id, tmp_path
):
    import threading

    from tests.grants.factories import create_record

    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
        session.commit()
    start = threading.Barrier(2)
    errors = []

    def write_records():
        try:
            start.wait(timeout=5)
            with session_factory() as session:
                for index in range(20):
                    create_record(session, owner_id, text=f"并发备份合成记录 {index}")
                    if index % 5 == 0:
                        session.commit()
                session.commit()
        except Exception as exc:  # 传递线程异常，避免假通过
            errors.append(exc)

    thread = threading.Thread(target=write_records)
    thread.start()
    start.wait(timeout=5)
    service = BackupService(database, tmp_path / "backup")
    backup = service.create_backup(reason="MANUAL")
    thread.join(timeout=30)
    assert not thread.is_alive()
    assert not errors
    verified = service.verify_backup(backup.manifest_path)
    assert verified["integrity"] == "ok"
    connection = sqlite3.connect(backup.database_path)
    try:
        count = connection.execute("SELECT count(*) FROM source_record").fetchone()[0]
        assert 1 <= count <= 21
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_corrupt_backup_and_hash_mismatch_are_rejected(session_factory, owner_id, tmp_path):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
    service = BackupService(database, tmp_path / "backup")
    backup = service.create_backup(reason="MANUAL")
    path = Path(backup.database_path)
    path.write_bytes(b"not a sqlite database")
    with pytest.raises(BackupError) as caught:
        service.verify_backup(backup.manifest_path)
    assert caught.value.code in {
        "BACKUP_SIZE_MISMATCH", "BACKUP_CHECKSUM_MISMATCH", "BACKUP_CORRUPT"
    }


def test_retention_deletes_only_expired_valid_system_backups(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    root = tmp_path / "backup"
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    with session_factory() as session:
        make_archive(session, owner_id)
    old = BackupService(database, root, clock=lambda: now - timedelta(days=8)).create_backup(reason="DAILY")
    recent = BackupService(database, root, clock=lambda: now - timedelta(days=1)).create_backup(reason="DAILY")
    user_file = root / "do-not-delete.sqlite3"
    user_file.write_bytes(b"user data")
    broken = root / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    result = BackupService(database, root, clock=lambda: now).apply_retention()
    assert not Path(old.database_path).exists()
    assert not Path(old.manifest_path).exists()
    assert Path(recent.database_path).exists()
    assert user_file.exists()
    assert broken.exists()
    assert result["deleted"] == 1
    assert result["errors"] >= 1


def test_retention_applies_seven_days_to_secondary_without_touching_user_files(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    primary = tmp_path / "primary-backup"
    secondary = tmp_path / "secondary-backup"
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    with session_factory() as session:
        make_archive(session, owner_id)

    old = BackupService(
        database, primary, clock=lambda: now - timedelta(days=8),
        secondary_root=secondary,
    ).create_backup(reason="DAILY")
    old_secondary = secondary / Path(old.database_path).name
    assert old_secondary.is_file()
    recent = BackupService(
        database, primary, clock=lambda: now - timedelta(days=1),
        secondary_root=secondary,
    ).create_backup(reason="DAILY")
    unrelated = secondary / "personal-file.sqlite3"
    unrelated.write_bytes(b"must not be deleted")

    result = BackupService(
        database, primary, clock=lambda: now, secondary_root=secondary
    ).apply_retention()

    assert not Path(old.database_path).exists()
    assert not Path(old.manifest_path).exists()
    assert not old_secondary.exists()
    assert not (secondary / Path(old.manifest_path).name).exists()
    assert Path(recent.database_path).is_file()
    assert (secondary / Path(recent.database_path).name).is_file()
    assert unrelated.read_bytes() == b"must not be deleted"
    assert result["deleted"] == 2
    assert result["retained"] == 2
    assert result["errors"] == 0
    assert result["secondary"]["deleted"] == 1


def test_isolated_restore_replays_deletion_and_writes_safe_report(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    backup_root = tmp_path / "backup"
    isolation = tmp_path / "restore"
    manifest_log = tmp_path / "deletion-log" / "deletions.jsonl"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id, text="恢复测试秘密QWER")
        deletion = DeletionService(
            session, manifest_path=manifest_log, export_root=tmp_path / "exports"
        )
        operation = deletion.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record.id,), mode="RECORD"),
            "before-backup",
        )
        deletion.sync_manifest(operation.id)
        session.commit()
    # 删除后再备份；恢复后还需模拟旧备份复活，才能验证重放确实生效。
    service = BackupService(database, backup_root)
    backup = service.create_backup(reason="MANUAL")
    from app.backup.restore import RestoreService

    restored = RestoreService(
        backup.manifest_path, isolation, deletion_manifest=manifest_log
    ).restore()
    assert restored["status"] == "READY_ISOLATED"
    assert Path(restored["database_path"]).is_file()
    report = Path(restored["report_path"]).read_text(encoding="utf-8")
    assert "恢复测试秘密QWER" not in report
    assert restored["checks"]["integrity"] == "ok"
    assert restored["checks"]["deletion_replay"]["tombstones"] >= 1


def test_restore_pre_delete_backup_replays_later_record_and_archive_deletions(
    session_factory, owner_id, tmp_path
):
    import sqlite3

    from app.backup.restore import RestoreService

    database = Path(session_factory.kw["bind"].url.database)
    backup_root = tmp_path / "backup"
    manifest_log = tmp_path / "deletion-log" / "deletions.jsonl"
    record_secret = "删除前旧备份原话不得复活ZXCV"
    archive_secret = "仅删档案后旧备份正式版不得复活QWER"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id, text=record_secret, confirm_text="记录删除前正式版")
        archive_only, archive = make_archive(
            session, owner_id, text="仅删档案的原话必须保留", confirm_text=archive_secret
        )
        record_id, archive_only_id = record.id, archive_only.id
        archive_id = archive.id
        session.commit()

    # 关键顺序：先确认旧备份确实含正文，再执行删除。
    before = BackupService(database, backup_root).create_backup(reason="MANUAL")
    connection = sqlite3.connect(before.database_path)
    try:
        assert connection.execute(
            "SELECT current_text FROM source_record WHERE id = ?", (record_id,)
        ).fetchone()[0] == record_secret
        assert connection.execute(
            "SELECT current_text FROM current_archive WHERE id = ?", (archive_id,)
        ).fetchone()[0] == archive_secret
    finally:
        connection.close()

    with session_factory() as session:
        deletion = DeletionService(
            session, manifest_path=manifest_log, export_root=tmp_path / "exports"
        )
        record_operation = deletion.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(record_id,), mode="RECORD"),
            "after-backup-record-delete",
        )
        deletion.sync_manifest(record_operation.id)
        session.commit()
        archive_operation = deletion.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(archive_only_id,), mode="ARCHIVE"),
            "after-backup-archive-delete",
        )
        deletion.sync_manifest(archive_operation.id)
        session.commit()

    restored = RestoreService(
        before.manifest_path, tmp_path / "isolated", deletion_manifest=manifest_log
    ).restore()
    assert restored["status"] == "READY_ISOLATED"
    assert restored["checks"]["deletion_replay"]["records"] == 1
    # 整条记录删除连带 1 份档案，加上仅档案删除 1 份。
    assert restored["checks"]["deletion_replay"]["archives"] == 2
    assert restored["checks"]["current_archives"] == 0
    connection = sqlite3.connect(restored["database_path"])
    try:
        restored_text, restored_deleted = connection.execute(
            "SELECT current_text, deleted_at FROM source_record WHERE id = ?", (record_id,)
        ).fetchone()
        assert restored_text == "[记录已删除]"
        assert restored_deleted is not None
        retained_text, retained_deleted = connection.execute(
            "SELECT current_text, deleted_at FROM source_record WHERE id = ?", (archive_only_id,)
        ).fetchone()
        assert retained_text == "仅删档案的原话必须保留"
        assert retained_deleted is None
        assert connection.execute(
            "SELECT count(*) FROM current_archive WHERE id = ?", (archive_id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT count(*) FROM current_archive WHERE source_record_id = ?", (record_id,)
        ).fetchone()[0] == 0
    finally:
        connection.close()


def test_restore_rejects_empty_or_incomplete_manifest_for_deleted_backup(
    session_factory, owner_id, tmp_path
):
    from app.backup.restore import RestoreService

    database = Path(session_factory.kw["bind"].url.database)
    manifest_log = tmp_path / "deletions.jsonl"
    with session_factory() as session:
        record, _ = make_archive(session, owner_id)
        deletion = DeletionService(
            session, manifest_path=manifest_log, export_root=tmp_path / "exports"
        )
        operation = deletion.execute(
            owner_id, DeletionScope("RECORDS", record_ids=(record.id,)), "deleted-watermark"
        )
        deletion.sync_manifest(operation.id)
        session.commit()
    backup = BackupService(database, tmp_path / "backup").create_backup(reason="MANUAL")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        RestoreService(
            backup.manifest_path, tmp_path / "isolated-empty", deletion_manifest=empty
        ).restore()
    assert "INCOMPLETE" in str(caught.value)
    assert not (tmp_path / "isolated-empty").exists()


def test_restore_without_deletion_history_allows_empty_manifest(
    session_factory, owner_id, tmp_path
):
    from app.backup.restore import RestoreService

    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
    backup = BackupService(database, tmp_path / "backup").create_backup(reason="MANUAL")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    result = RestoreService(
        backup.manifest_path, tmp_path / "isolated", deletion_manifest=empty
    ).restore()
    assert result["status"] == "READY_ISOLATED"


def test_cli_backup_and_isolated_restore_use_only_explicit_temp_database(
    session_factory, owner_id, tmp_path, monkeypatch, capsys
):
    from app.cli import main

    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("MEMORY_AGENT_DATABASE_PATH", str(database))
    backup_root = tmp_path / "cli-backup"
    code = main(["backup-now", "--reason", "MANUAL", "--backup-root", str(backup_root)])
    assert code == 0
    output = capsys.readouterr()
    assert output.out.startswith("BACKUP_READY")
    manifests = list(backup_root.glob("*.json"))
    assert len(manifests) == 1
    # 恢复 CLI 对不存在清单返回安全错误，不打印数据库正文。
    missing = tmp_path / "missing.json"
    code = main([
        "restore-isolated", "--manifest", str(missing),
        "--isolation-dir", str(tmp_path / "isolated"),
        "--deletion-manifest", str(tmp_path / "deletion.jsonl"),
    ])
    assert code == 2
    output = capsys.readouterr()
    assert "RESTORE_FAILED" in output.err
    assert "正式版" not in output.out + output.err


def test_restore_rejects_old_schema_without_automatic_upgrade(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
    service = BackupService(database, tmp_path / "backup")
    backup = service.create_backup(reason="MANUAL")
    connection = sqlite3.connect(backup.database_path)
    try:
        connection.execute("UPDATE alembic_version SET version_num='0015_knowledge_event_links'")
        connection.commit()
    finally:
        connection.close()
    # 同步重算 hash/size，确保失败确实来自版本而不是完整性校验。
    manifest = json.loads(backup.manifest_path.read_text(encoding="utf-8"))
    manifest["sha256"] = hashlib.sha256(backup.database_path.read_bytes()).hexdigest()
    manifest["size"] = backup.database_path.stat().st_size
    backup.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    from app.backup.restore import RestoreService

    with pytest.raises(BackupError) as caught:
        RestoreService(
            backup.manifest_path, tmp_path / "isolated",
            deletion_manifest=tmp_path / "deletion.jsonl",
        ).restore()
    assert caught.value.code == "BACKUP_SCHEMA_MISMATCH"


def test_restore_requires_manifest_and_rejects_schema_mismatch(
    session_factory, owner_id, tmp_path
):
    database = Path(session_factory.kw["bind"].url.database)
    with session_factory() as session:
        make_archive(session, owner_id)
    service = BackupService(database, tmp_path / "backup")
    backup = service.create_backup(reason="MANUAL")
    from app.backup.restore import RestoreService

    with pytest.raises(BackupError) as caught:
        RestoreService(
            backup.manifest_path, tmp_path / "isolated",
            deletion_manifest=tmp_path / "missing.jsonl",
        ).restore()
    assert caught.value.code == "RESTORE_DELETION_MANIFEST_MISSING"
