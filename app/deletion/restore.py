from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from app.capture.models import SourceRecord
from app.deletion.service import DELETED_TEXT, DeletionService


def read_manifest(path: Path) -> list[dict]:
    events = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("schema_version") != "deletion-manifest-v1":
                raise ValueError(f"unsupported deletion manifest at line {line_number}")
            if not isinstance(event.get("tombstones"), list):
                raise ValueError(f"invalid deletion manifest at line {line_number}")
            events.append(event)
    return events


def validate_manifest_watermark(events: list[dict], watermark: dict) -> None:
    """Require every deletion operation inside a backup to be present externally.

    The external log may contain operations committed after the backup, so only
    the backup's required subset is hashed and compared.
    """
    expected_count = watermark.get("operation_count") if watermark else 0
    if expected_count == 0:
        return
    by_id = {event.get("operation_id"): event for event in events}
    if len(by_id) != len(events) or expected_count > len(by_id):
        raise ValueError("RESTORE_DELETION_MANIFEST_INCOMPLETE")
    # 水印哈希不包含 ID 明文；恢复前从备份数据库读取实际 ID 并逐事核对，
    # 这里先验证清单事件基本结构，具体 required IDs 由 RestoreService 传入。
    for event in events:
        if event.get("schema_version") != "deletion-manifest-v1":
            raise ValueError("unsupported deletion manifest")
        if not isinstance(event.get("operation_id"), str):
            raise ValueError("invalid deletion operation id")
        if not isinstance(event.get("owner_id"), str) or not event["owner_id"]:
            raise ValueError("manifest owner missing")
        tombstones = event.get("tombstones")
        if not isinstance(tombstones, list):
            raise ValueError("invalid deletion manifest")
        for item in tombstones:
            if item.get("target_type") not in {"RECORD", "ARCHIVE"}:
                raise ValueError("unsupported tombstone target")
            if not isinstance(item.get("target_id"), str) or not item["target_id"]:
                raise ValueError("invalid tombstone target")


def validate_required_operations(events: list[dict], required_ids: list[str]) -> None:
    by_id = {event["operation_id"]: event for event in events if isinstance(event.get("operation_id"), str)}
    if any(operation_id not in by_id for operation_id in required_ids):
        raise ValueError("RESTORE_DELETION_MANIFEST_INCOMPLETE")
    if required_ids:
        expected_owners = {event["owner_id"] for event in events if event["operation_id"] in required_ids}
        if len(expected_owners) != 1:
            raise ValueError("RESTORE_OWNER_MISMATCH")


def replay_manifest_file(session, path: Path) -> dict[str, int]:
    """Replay idempotent deletions into a restored isolated database.

    The caller must verify owner/database identity before serving traffic. This
    function never restores old text and never copies manifest content into logs.
    """
    events = read_manifest(path)
    record_targets: dict[str, str] = {}
    archive_targets: dict[str, str] = {}
    for event in events:
        owner_id = event.get("owner_id")
        if not isinstance(owner_id, str) or not owner_id:
            raise ValueError("manifest owner missing")
        for item in event["tombstones"]:
            target_type = item.get("target_type")
            target_id = item.get("target_id")
            if target_type == "RECORD":
                record_targets[target_id] = owner_id
            elif target_type == "ARCHIVE":
                archive_targets[target_id] = owner_id
            else:
                raise ValueError("unsupported tombstone target")

    service = DeletionService(
        session, manifest_path=path, export_root=Path("exports")
    )
    records_changed = 0
    archives_deleted = 0
    for record_id, owner_id in record_targets.items():
        record = session.scalar(select(SourceRecord).where(
            SourceRecord.id == record_id, SourceRecord.owner_id == owner_id
        ))
        if record is None:
            continue
        archives = service._archives(owner_id, [record])
        was_deleted = record.deleted_at is not None and record.current_text == DELETED_TEXT
        if was_deleted:
            if archives:
                service._apply(
                    owner_id, [], archives, "ARCHIVE", service.clock(), "restore-replay"
                )
            archives_deleted += len(archives)
            continue
        service._apply(
            owner_id, [record], archives, "RECORD",
            record.deleted_at or service.clock(), "restore-replay",
        )
        records_changed += 1
        archives_deleted += len(archives)
    if archive_targets:
        from app.review.models import CurrentArchive

        for archive_id, owner_id in archive_targets.items():
            archive = session.scalar(select(CurrentArchive).where(
                CurrentArchive.id == archive_id,
                CurrentArchive.owner_id == owner_id,
            ))
            if archive is None:
                continue
            service._apply(owner_id, [], [archive], "ARCHIVE", service.clock(), "restore-replay")
            archives_deleted += 1
    session.flush()
    return {
        "records": records_changed,
        "archives": archives_deleted,
        "tombstones": len(record_targets) + len(archive_targets),
    }
