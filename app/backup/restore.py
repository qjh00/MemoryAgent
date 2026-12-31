from __future__ import annotations

import json
import shutil
from pathlib import Path

from app.backup.service import BackupError, BackupService
from app.db.session import create_database_engine, create_session_factory
from app.deletion.restore import replay_manifest_file


class RestoreService:
    def __init__(
        self, manifest_path: Path | str, isolation_root: Path | str, *,
        deletion_manifest: Path | str,
    ):
        self.manifest_path = Path(manifest_path).resolve()
        self.isolation_root = Path(isolation_root).resolve()
        self.deletion_manifest = Path(deletion_manifest).resolve()

    def restore(self) -> dict:
        backup_root = self.manifest_path.parent
        verifier = BackupService(self.manifest_path.parent / "unused.sqlite3", backup_root)
        try:
            verified = verifier.verify_backup(self.manifest_path)
        except BackupError:
            raise
        if not self.deletion_manifest.is_file():
            raise BackupError("RESTORE_DELETION_MANIFEST_MISSING")
        import sqlite3

        from app.deletion.restore import (
            read_manifest,
            validate_manifest_watermark,
            validate_required_operations,
        )

        events = read_manifest(self.deletion_manifest)
        watermark = verified["manifest"].get("deletion_watermark") or {
            "operation_count": 0,
        }
        validate_manifest_watermark(events, watermark)
        connection = sqlite3.connect(verified["database_path"])
        try:
            required_ids = [row[0] for row in connection.execute(
                "SELECT id FROM deletion_operation ORDER BY id"
            ).fetchall()]
            db_owners = {row[0] for row in connection.execute(
                "SELECT DISTINCT owner_id FROM deletion_operation"
            ).fetchall()}
            required_tombstones = {}
            for operation_id, target_type, target_id in connection.execute(
                "SELECT operation_id, target_type, target_id FROM deletion_tombstone"
            ).fetchall():
                required_tombstones.setdefault(operation_id, set()).add(
                    (target_type, target_id)
                )
        except sqlite3.DatabaseError as exc:
            raise BackupError("RESTORE_DELETION_WATERMARK_UNREADABLE") from exc
        finally:
            connection.close()
        validate_required_operations(events, required_ids)
        events_by_id = {event["operation_id"]: event for event in events}
        for operation_id in required_ids:
            expected = required_tombstones.get(operation_id, set())
            actual = {
                (item["target_type"], item["target_id"])
                for item in events_by_id[operation_id]["tombstones"]
            }
            if not expected <= actual:
                raise BackupError("RESTORE_DELETION_MANIFEST_INCOMPLETE")
        if len(db_owners) > 1:
            raise BackupError("RESTORE_OWNER_MISMATCH")
        if db_owners:
            manifest_owners = {
                event["owner_id"] for event in events
                if event["operation_id"] in set(required_ids)
            }
            if manifest_owners != db_owners:
                raise BackupError("RESTORE_OWNER_MISMATCH")
        self.isolation_root.mkdir(parents=True, exist_ok=True)
        target = self.isolation_root / f"restore-{verified['manifest']['backup_id']}.sqlite3"
        if target.exists():
            raise BackupError("RESTORE_TARGET_EXISTS")
        shutil.copy2(verified["database_path"], target)
        engine = create_database_engine(target)
        try:
            factory = create_session_factory(engine)
            with factory() as session:
                replay = replay_manifest_file(session, self.deletion_manifest)
                session.commit()
                from sqlalchemy import func, select

                from app.capture.models import SourceRecord
                from app.review.models import ArchiveSourceLink, CurrentArchive

                records = session.scalar(select(func.count(SourceRecord.id)))
                visible_records = session.scalar(select(func.count(SourceRecord.id)).where(
                    SourceRecord.deleted_at.is_(None)
                ))
                archives = session.scalar(select(func.count(CurrentArchive.id)))
                links = session.scalar(select(func.count(ArchiveSourceLink.id)))
                owner_rows = session.execute(
                    select(SourceRecord.owner_id).distinct()
                ).scalars().all()
                if len(owner_rows) > 1:
                    raise BackupError("RESTORE_OWNER_MISMATCH")
        finally:
            engine.dispose()
        report = {
            "schema_version": "restore-report-v1",
            "status": "READY_ISOLATED",
            "backup_id": verified["manifest"]["backup_id"],
            "database_path": str(target),
            "checks": {
                "integrity": verified["integrity"],
                "alembic_revision": verified["alembic_revision"],
                "foreign_key_violations": verified["foreign_key_violations"],
                "deletion_manifest": "replayed",
                "deletion_replay": replay,
                "record_rows": records,
                "visible_records": visible_records,
                "current_archives": archives,
                "archive_source_links": links,
                "owner_count": len(owner_rows),
            },
            "production_switched": False,
            "encrypted": False,
        }
        report_path = self.isolation_root / f"restore-{verified['manifest']['backup_id']}.report.json"
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return {**report, "database_path": target, "report_path": report_path}
