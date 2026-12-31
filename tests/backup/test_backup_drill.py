from __future__ import annotations

import time
from pathlib import Path

from app.backup.restore import RestoreService
from app.backup.service import BackupService
from app.deletion.service import DeletionScope, DeletionService
from tests.grants.factories import create_record


def test_measured_small_synthetic_restore_drill(session_factory, owner_id, tmp_path):
    database = Path(session_factory.kw["bind"].url.database)
    manifest_log = tmp_path / "deletions.jsonl"
    with session_factory() as session:
        records = [create_record(session, owner_id, text=f"演练记录 {i}") for i in range(100)]
        deleted = records[0]
        session.commit()
        deletion = DeletionService(
            session, manifest_path=manifest_log, export_root=tmp_path / "exports"
        )
        operation = deletion.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(deleted.id,), mode="RECORD"),
            "timed-drill-delete",
        )
        deletion.sync_manifest(operation.id)
        session.commit()
    started = time.perf_counter()
    backup = BackupService(database, tmp_path / "backup").create_backup(reason="MANUAL")
    backup_seconds = time.perf_counter() - started
    started = time.perf_counter()
    result = RestoreService(
        backup.manifest_path, tmp_path / "isolated", deletion_manifest=manifest_log
    ).restore()
    restore_seconds = time.perf_counter() - started
    assert result["status"] == "READY_ISOLATED"
    assert result["checks"]["record_rows"] == 100
    assert result["checks"]["visible_records"] == 99
    print(
        "BACKUP_DRILL_MEASURED",
        {
            "records": 100,
            "bytes": Path(backup.database_path).stat().st_size,
            "backup_seconds": round(backup_seconds, 4),
            "isolated_restore_with_replay_seconds": round(restore_seconds, 4),
            "rpo_note": "single synthetic snapshot; no production schedule or continuous replication",
            "rto_note": "verification+copy+ORM replay only; no production switch",
        },
    )
