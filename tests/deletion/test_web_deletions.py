from __future__ import annotations

import sqlite3

from app.backup.service import BackupError, BackupService
from app.capture.models import SourceRecord
from app.deletion.models import DeletionOperation
from tests.exports.test_export_service import make_archive
from tests.identity.conftest import TEST_PASSWORD, TEST_SECRET, login_authenticated


def test_web_preview_confirm_delete_and_search_hides_content(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    identity_client.app.state.export_root = tmp_path / "exports"
    identity_client.app.state.deletion_manifest_path = tmp_path / "deletions.jsonl"
    with identity_session_factory() as session:
        record, _ = make_archive(session, initialized_owner, text="网页删除测试秘密QWER")
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    preview = identity_client.post("/deletions/preview", data={
        "csrf_token": csrf, "scope_type": "RECORDS", "mode": "RECORD",
        "record_ids": record_id, "section": "daily",
    })
    assert preview.status_code == 200
    assert "1 条记录" in preview.text
    confirmed = identity_client.post("/deletions", data={
        "csrf_token": csrf, "scope_type": "RECORDS", "mode": "RECORD",
        "record_ids": record_id, "idempotency_key": "web-delete-1",
        "section": "daily",
    }, follow_redirects=False)
    assert confirmed.status_code == 303
    detail = identity_client.get(confirmed.headers["location"])
    assert detail.status_code == 200
    assert "已追加同步" in detail.text
    search = identity_client.get("/search?q=QWER")
    assert search.status_code == 200
    assert "网页删除测试秘密QWER" not in search.text
    review = identity_client.get(f"/reviews/{record_id}", follow_redirects=False)
    assert review.status_code == 404
    assert (tmp_path / "deletions.jsonl").is_file()


def test_new_day_delete_preview_does_not_replay_old_operation_for_new_record(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    import re

    identity_client.app.state.export_root = tmp_path / "exports"
    identity_client.app.state.deletion_manifest_path = tmp_path / "deletions.jsonl"
    identity_client.app.state.deletion_backup_root = tmp_path / "backup"
    with identity_session_factory() as session:
        first, _ = make_archive(session, initialized_owner, text="第一次日删除合成记录")
        first_id = first.id
        session.commit()
    csrf = login_authenticated(identity_client)
    data = {
        "csrf_token": csrf, "scope_type": "DAY", "mode": "RECORD",
        "record_day": "2026-12-14", "section": "daily",
    }

    first_preview = identity_client.post("/deletions/preview", data=data)
    first_key = re.search(r'name="idempotency_key" value="([^"]+)"', first_preview.text).group(1)
    first_form = {**data, "idempotency_key": first_key}
    deleted = identity_client.post("/deletions", data=first_form, follow_redirects=False)
    replay = identity_client.post("/deletions", data=first_form, follow_redirects=False)
    assert deleted.status_code == replay.status_code == 303
    assert deleted.headers["location"] == replay.headers["location"]

    with identity_session_factory() as session:
        second, _ = make_archive(session, initialized_owner, text="第一次删除后新增的合成记录")
        second_id = second.id
        session.commit()

    second_preview = identity_client.post("/deletions/preview", data=data)
    second_key = re.search(r'name="idempotency_key" value="([^"]+)"', second_preview.text).group(1)
    assert second_key != first_key
    second_deleted = identity_client.post(
        "/deletions", data={**data, "idempotency_key": second_key}, follow_redirects=False
    )
    assert second_deleted.status_code == 303
    assert second_deleted.headers["location"] != deleted.headers["location"]
    with identity_session_factory() as session:
        assert session.get(SourceRecord, first_id).deleted_at is not None
        assert session.get(SourceRecord, second_id).deleted_at is not None
        assert session.query(DeletionOperation).count() == 2


def test_all_delete_wrong_phrase_is_rejected(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    identity_client.app.state.deletion_manifest_path = tmp_path / "log.jsonl"
    identity_client.app.state.deletion_backup_root = tmp_path / "backup"
    with identity_session_factory() as session:
        record, _ = make_archive(session, initialized_owner)
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    response = identity_client.post("/deletions", data={
        "csrf_token": csrf, "scope_type": "ALL", "mode": "RECORD",
        "idempotency_key": "wrong-all", "confirmation": "删除",
        "section": "daily",
    })
    assert response.status_code == 400
    assert not (tmp_path / "backup").exists()
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).deleted_at is None


def test_web_day_delete_creates_verified_backup_before_commit(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    identity_client.app.state.deletion_manifest_path = tmp_path / "deletions.jsonl"
    backup_root = tmp_path / "backup"
    identity_client.app.state.deletion_backup_root = backup_root
    with identity_session_factory() as session:
        record, _ = make_archive(session, initialized_owner, text="网页日删除前备份秘密")
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    session_cookie = identity_client.cookies.get("memory_session")
    response = identity_client.post("/deletions", data={
        "csrf_token": csrf, "scope_type": "DAY", "mode": "RECORD",
        "record_day": "2026-12-14", "idempotency_key": "web-day-backup",
        "section": "daily",
    }, follow_redirects=False)
    assert response.status_code == 303, response.text
    manifests = list(backup_root.glob("*.json"))
    assert len(manifests) == 1
    verifier = BackupService(identity_client.app.state.settings.database_path, backup_root)
    verified = verifier.verify_backup(manifests[0])
    assert verified["manifest"]["reason"] == "PRE_HIGH_IMPACT"
    backup_bytes = verified["database_path"].read_bytes()
    assert TEST_PASSWORD.encode() not in backup_bytes
    assert TEST_SECRET.encode() not in backup_bytes
    assert session_cookie.encode() not in backup_bytes
    assert csrf.encode() not in backup_bytes
    connection = sqlite3.connect(verified["database_path"])
    try:
        assert connection.execute(
            "SELECT deleted_at FROM source_record WHERE id = ?", (record_id,)
        ).fetchone()[0] is None
    finally:
        connection.close()
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).deleted_at is not None
        assert session.query(DeletionOperation).count() == 1


def test_web_backup_failure_is_safe_and_does_not_delete_or_revoke_export(
    identity_client, identity_session_factory, initialized_owner, tmp_path, monkeypatch
):
    from app.exports.service import ExportScope, ExportService

    export_root = tmp_path / "exports"
    identity_client.app.state.deletion_manifest_path = tmp_path / "deletions.jsonl"
    identity_client.app.state.deletion_backup_root = tmp_path / "backup"
    identity_client.app.state.export_root = export_root
    with identity_session_factory() as session:
        record, _ = make_archive(session, initialized_owner, text="网页备份失败保留原话")
        record_id = record.id
        exports = ExportService(session, export_root=export_root)
        job = exports.create(
            initialized_owner,
            ExportScope("RECORDS", record_ids=(record_id,)),
            "web-export-before-backup-failure",
        )
        session.commit()
        zip_path, _ = exports.get_download(initialized_owner, job.id)
        job_id = job.id

    def fail_backup(*_args, **_kwargs):
        raise BackupError("BACKUP_SOURCE_MISSING")

    monkeypatch.setattr(BackupService, "create_backup", fail_backup)
    csrf = login_authenticated(identity_client)
    response = identity_client.post("/deletions", data={
        "csrf_token": csrf, "scope_type": "ALL", "mode": "RECORD",
        "idempotency_key": "web-all-backup-failure", "confirmation": "删除全部",
        "section": "daily",
    })
    assert response.status_code == 503
    assert "本次删除和导出撤销均未执行" in response.text
    assert "BACKUP_SOURCE_MISSING" not in response.text
    assert str(tmp_path) not in response.text
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).deleted_at is None
        assert session.query(DeletionOperation).count() == 0
        from app.exports.models import ExportJob

        job = session.get(ExportJob, job_id)
        assert job.status == "READY"
        assert job.file_path is not None
    assert zip_path.is_file()


def test_web_high_impact_csrf_failure_precedes_backup(
    identity_client, identity_session_factory, initialized_owner, tmp_path, monkeypatch
):
    identity_client.app.state.deletion_backup_root = tmp_path / "backup"
    with identity_session_factory() as session:
        record, _ = make_archive(session, initialized_owner)
        record_id = record.id
        session.commit()

    def unexpected_backup(*_args, **_kwargs):
        raise AssertionError("CSRF failure must be rejected before backup")

    monkeypatch.setattr(BackupService, "create_backup", unexpected_backup)
    csrf = login_authenticated(identity_client)
    response = identity_client.post("/deletions", data={
        "csrf_token": csrf + "-invalid", "scope_type": "ALL", "mode": "RECORD",
        "idempotency_key": "web-all-csrf", "confirmation": "删除全部",
        "section": "daily",
    })
    assert response.status_code == 403
    assert not (tmp_path / "backup").exists()
    with identity_session_factory() as session:
        assert session.get(SourceRecord, record_id).deleted_at is None


def test_deletion_requires_login_and_forged_operation_404(identity_client, initialized_owner):
    csrf = login_authenticated(identity_client)
    assert identity_client.get("/deletions/" + "0" * 36).status_code == 404
    anonymous = identity_client
    anonymous.cookies.clear()
    response = anonymous.post("/deletions/preview", data={
        "scope_type": "ALL", "mode": "RECORD",
    }, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
