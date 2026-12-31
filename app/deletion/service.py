from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.audit.service import AuditService
from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.deletion.models import DeletionOperation, DeletionTombstone
from app.exports.models import ExportJob
from app.jobs.models import AnalysisItem
from app.review.models import ArchiveSourceLink, CurrentArchive, ReviewDraft
from app.workflows.models import FactCandidate, FactExtractionRun

DELETED_TEXT = "[记录已删除]"
MAX_BATCH = 500
DELETION_SECTIONS = {
    "unclassified": "消息分类",
    "daily": "每日小记整理",
    "recall": "回忆拾取整理",
    "knowledge": "知识目录整理",
}
_ARCHIVE_ONLY_SECTIONS = {"daily", "recall"}


class DeletionError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class DeletionScope:
    scope_type: str
    record_ids: tuple[str, ...] = ()
    record_day: date | None = None
    mode: str = "RECORD"
    section: str | None = None

    def canonical(self) -> dict:
        payload = {
            "scope_type": self.scope_type,
            "record_ids": list(self.record_ids),
            "record_day": self.record_day.isoformat() if self.record_day else None,
            "mode": self.mode,
        }
        if self.section is not None:
            payload["section"] = self.section
        return payload

    def request_hash(self) -> str:
        raw = json.dumps(self.canonical(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


class DeletionService:
    def __init__(
        self,
        session,
        *,
        manifest_path: Path,
        export_root: Path,
        clock=utc_now,
        backup_service=None,
        backup_root: Path | str | None = None,
        database_path: Path | str | None = None,
        secondary_root: Path | str | None = None,
    ) -> None:
        self.session = session
        self.manifest_path = Path(manifest_path)
        self.export_root = Path(export_root)
        self.clock = clock
        self.backup_service = backup_service
        self.backup_root = Path(backup_root) if backup_root is not None else None
        self.database_path = Path(database_path) if database_path is not None else None
        self.secondary_root = secondary_root

    def _pre_delete_backup(self) -> None:
        """Create a restorable snapshot before new DAY/ALL deletion writes.

        The current Session must not hold a write transaction: the independent
        SQLite backup connection cannot include those uncommitted changes, and
        continuing the same deletion transaction afterwards would make the
        recovery point ambiguous. Read-only SQLAlchemy autobegin is allowed.
        """
        from app.backup.service import BackupService

        if self.session.new or self.session.dirty or self.session.deleted:
            raise DeletionError("DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION")
        try:
            connection = self.session.connection()
            dbapi_connection = connection.connection.dbapi_connection
            in_transaction = dbapi_connection.in_transaction
        except (AttributeError, SQLAlchemyError) as exc:
            raise DeletionError("DELETION_BACKUP_TRANSACTION_UNREADABLE") from exc
        if in_transaction:
            raise DeletionError("DELETION_BACKUP_REQUIRES_CLEAN_TRANSACTION")

        try:
            backup_service = self.backup_service
            if backup_service is None:
                database_path = self.database_path
                if database_path is None:
                    bind = self.session.get_bind()
                    database = bind.url.database
                    if not database or database == ":memory:":
                        raise DeletionError("DELETION_BACKUP_DATABASE_PATH_UNAVAILABLE")
                    database_path = Path(database)
                backup_root = self.backup_root
                if backup_root is None:
                    # 与 CLI 备份及负责人规则一致：默认始终使用本项目根 backup/。
                    # 显式 backup_root（隔离演练/测试）仍优先，不根据 data/demo 推算。
                    project_root = Path(__file__).resolve().parents[2]
                    backup_root = project_root / "backup"
                backup_service = BackupService(
                    database_path, backup_root, secondary_root=self.secondary_root
                )
            backup = backup_service.create_backup(reason="PRE_HIGH_IMPACT")
            verify_backup = getattr(backup_service, "verify_backup", None)
            if callable(verify_backup):
                verify_backup(backup.manifest_path)
        except DeletionError:
            raise
        except Exception as exc:
            # 不向 Web/CLI 暴露备份绝对路径、SQLite 细节或数据库正文。
            raise DeletionError("DELETION_BACKUP_FAILED") from exc

    def _records(self, owner_id: str, scope: DeletionScope) -> list[SourceRecord]:
        if scope.mode not in {"RECORD", "ARCHIVE"}:
            raise DeletionError("DELETION_MODE_INVALID")
        if scope.section is not None:
            if scope.section not in DELETION_SECTIONS:
                raise DeletionError("DELETION_SECTION_INVALID")
            if scope.mode == "ARCHIVE" and scope.section not in _ARCHIVE_ONLY_SECTIONS:
                raise DeletionError("DELETION_MODE_INVALID")
        query = select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            # 严格私密记录只能在隐私管理页查看或解除，不进入整理/删除范围。
            SourceRecord.privacy_level == "NORMAL",
        )
        if scope.section == "unclassified":
            query = query.where(SourceRecord.record_kind == "UNCLASSIFIED")
        elif scope.section == "daily":
            query = query.where(
                SourceRecord.record_kind == "MEMORY",
                SourceRecord.memory_category == "DAILY_NOTE",
            )
        elif scope.section == "recall":
            query = query.where(
                SourceRecord.record_kind == "MEMORY",
                SourceRecord.memory_category == "RECALL",
            )
        elif scope.section == "knowledge":
            query = query.where(SourceRecord.record_kind == "KNOWLEDGE")
        if scope.scope_type == "DAY":
            if scope.record_day is None:
                raise DeletionError("DELETION_SCOPE_INVALID")
            query = query.where(SourceRecord.record_date == scope.record_day.isoformat())
        elif scope.scope_type == "ALL":
            pass
        elif scope.scope_type == "RECORDS":
            ids = scope.record_ids
            if not ids or len(ids) > MAX_BATCH or len(set(ids)) != len(ids):
                raise DeletionError("DELETION_SCOPE_INVALID")
            query = query.where(SourceRecord.id.in_(ids))
        else:
            raise DeletionError("DELETION_SCOPE_INVALID")
        records = list(self.session.scalars(query.order_by(SourceRecord.id)).all())
        if scope.scope_type == "RECORDS" and len(records) != len(scope.record_ids):
            if scope.section is not None:
                raise DeletionError("DELETION_SECTION_SCOPE_INVALID")
            raise DeletionError("DELETION_NOT_VISIBLE")
        return records

    def _archives(self, owner_id: str, records: list[SourceRecord]):
        if not records:
            return []
        return list(self.session.scalars(select(CurrentArchive).where(
            CurrentArchive.owner_id == owner_id,
            CurrentArchive.source_record_id.in_([record.id for record in records]),
        )).all())

    def preview(self, owner_id: str, scope: DeletionScope) -> dict:
        records = self._records(owner_id, scope)
        archives = self._archives(owner_id, records)
        return {
            "record_count": len(records),
            "archive_count": len(archives),
            "mode": scope.mode,
            "requires_phrase": scope.scope_type == "ALL",
            "section": scope.section,
            "section_label": DELETION_SECTIONS.get(scope.section or "", ""),
            "warning": (
                "原话、草稿、候选、当前档案和来源引文将从当前界面移除；没有回收站。"
                if scope.mode == "RECORD"
                else "只删除当前正式档案及来源关联，原话和未确认草稿保留。"
            ),
        }

    def execute(
        self, owner_id: str, scope: DeletionScope, idempotency_key: str,
        *, confirmation: str = "",
    ) -> DeletionOperation:
        if not (1 <= len(idempotency_key) <= 200):
            raise DeletionError("DELETION_KEY_INVALID")
        if scope.scope_type == "ALL" and confirmation != "删除全部":
            raise DeletionError("DELETION_CONFIRMATION_REQUIRED")
        request_hash = scope.request_hash()
        existing = self.session.scalar(select(DeletionOperation).where(
            DeletionOperation.owner_id == owner_id,
            DeletionOperation.idempotency_key == idempotency_key,
        ))
        if existing is not None:
            if existing.request_hash != request_hash:
                raise DeletionError("DELETION_IDEMPOTENCY_REUSED")
            return existing
        # 幂等重放不计数；频率限制只针对会产生新操作的删除请求。
        from datetime import timedelta

        now = self.clock()
        recent_count = self.session.scalar(
            select(func.count(DeletionOperation.id)).where(
                DeletionOperation.owner_id == owner_id,
                DeletionOperation.created_at >= now - timedelta(seconds=60),
            )
        ) or 0
        if recent_count >= 10:
            raise DeletionError("BULK_OPERATION_RATE_LIMITED")
        records = self._records(owner_id, scope)
        if not records:
            raise DeletionError("DELETION_EMPTY_SCOPE")
        archives = self._archives(owner_id, records)
        if scope.mode == "ARCHIVE" and not archives:
            raise DeletionError("DELETION_EMPTY_SCOPE")
        if scope.scope_type in {"DAY", "ALL"}:
            # 所有预览、确认、幂等、频率和可见性校验均已完成；此处尚未写入
            # DeletionOperation/Tombstone。备份失败必须阻断后续全部删除动作。
            self._pre_delete_backup()
        operation = DeletionOperation(
            id=new_uuid(), owner_id=owner_id, scope_type=scope.scope_type,
            mode=scope.mode, request_hash=request_hash, idempotency_key=idempotency_key,
            status="COMMITTED", record_count=len(records), archive_count=len(archives),
            cleanup_status="PENDING", manifest_synced=False, completed_at=now,
            created_at=now, updated_at=now,
        )
        self.session.add(operation)
        self.session.flush()
        targets = archives if scope.mode == "ARCHIVE" else records
        for target in targets:
            target_type = "ARCHIVE" if scope.mode == "ARCHIVE" else "RECORD"
            target_id = target.id
            record_id = target.source_record_id if scope.mode == "ARCHIVE" else target.id
            self.session.add(DeletionTombstone(
                id=new_uuid(), operation_id=operation.id, owner_id=owner_id,
                target_type=target_type, target_id=target_id, record_id=record_id,
                deleted_at=now, created_at=now,
            ))
        self._apply(owner_id, records, archives, scope.mode, now, operation.id)
        AuditService(self.session).record(
            owner_id=owner_id, actor_type="USER", action="DATA_DELETED",
            entity_type="DELETION_OPERATION", entity_id=operation.id,
            metadata={
                "record_count": len(records), "count": len(archives),
                "status": scope.mode, "decision": scope.scope_type,
            },
        )
        self.session.flush()
        return operation

    def _apply(self, owner_id, records, archives, mode, now, operation_id) -> None:
        record_ids = [record.id for record in records]
        archive_ids = [archive.id for archive in archives]
        if archive_ids:
            self.session.query(ArchiveSourceLink).filter(
                ArchiveSourceLink.archive_id.in_(archive_ids)
            ).delete(synchronize_session=False)
            self.session.query(CurrentArchive).filter(
                CurrentArchive.id.in_(archive_ids)
            ).delete(synchronize_session=False)
        if mode == "ARCHIVE":
            from app.styles.models import StyleCandidate, StyleRun

            archive_record_ids = [archive.source_record_id for archive in archives]
            if archive_record_ids:
                run_ids = [row[0] for row in self.session.query(StyleRun.id).filter(
                    StyleRun.source_record_id.in_(archive_record_ids),
                    StyleRun.source_type == "ARCHIVE",
                ).all()]
                if run_ids:
                    self.session.query(StyleCandidate).filter(
                        StyleCandidate.run_id.in_(run_ids)
                    ).delete(synchronize_session=False)
                    self.session.query(StyleRun).filter(
                        StyleRun.id.in_(run_ids)
                    ).delete(synchronize_session=False)
            self.session.flush()
            return
        from app.knowledge.models import KnowledgeItem, KnowledgeTag
        from app.people.models import Person, PersonMention
        from app.styles.models import StyleCandidate, StyleRun

        knowledge_ids = [row[0] for row in self.session.query(KnowledgeItem.id).filter(
            KnowledgeItem.source_record_id.in_(record_ids)
        ).all()]
        if knowledge_ids:
            self.session.query(KnowledgeTag).filter(
                KnowledgeTag.knowledge_item_id.in_(knowledge_ids)
            ).delete(synchronize_session=False)
            self.session.query(KnowledgeItem).filter(
                KnowledgeItem.id.in_(knowledge_ids)
            ).delete(synchronize_session=False)
        mention_person_ids = [row[0] for row in self.session.query(PersonMention.person_id).filter(
            PersonMention.source_record_id.in_(record_ids)
        ).distinct().all()]
        self.session.query(PersonMention).filter(
            PersonMention.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        if mention_person_ids:
            still_used = {row[0] for row in self.session.query(PersonMention.person_id).filter(
                PersonMention.person_id.in_(mention_person_ids)
            ).distinct().all()}
            orphan_ids = [person_id for person_id in mention_person_ids if person_id not in still_used]
            if orphan_ids:
                self.session.query(Person).filter(Person.id.in_(orphan_ids)).delete(
                    synchronize_session=False
                )
        style_run_ids = [row[0] for row in self.session.query(StyleRun.id).filter(
            StyleRun.source_record_id.in_(record_ids)
        ).all()]
        if style_run_ids:
            self.session.query(StyleCandidate).filter(
                StyleCandidate.run_id.in_(style_run_ids)
            ).delete(synchronize_session=False)
        self.session.query(StyleCandidate).filter(
            StyleCandidate.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        self.session.query(StyleRun).filter(
            StyleRun.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        self.session.query(ReviewDraft).filter(
            ReviewDraft.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        run_ids = [row[0] for row in self.session.query(FactExtractionRun.id).filter(
            FactExtractionRun.source_record_id.in_(record_ids)
        ).all()]
        if run_ids:
            self.session.query(FactCandidate).filter(
                FactCandidate.run_id.in_(run_ids)
            ).delete(synchronize_session=False)
        self.session.query(FactCandidate).filter(
            FactCandidate.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        self.session.query(FactExtractionRun).filter(
            FactExtractionRun.source_record_id.in_(record_ids)
        ).delete(synchronize_session=False)
        self.session.query(AnalysisItem).filter(
            AnalysisItem.source_record_id.in_(record_ids)
        ).update({AnalysisItem.result_ref: None}, synchronize_session=False)
        for record in records:
            record.current_text = DELETED_TEXT
            record.content_hash = hashlib.sha256(DELETED_TEXT.encode("utf-8")).hexdigest()
            record.content_version += 1
            record.version += 1
            record.event_time_precision = "UNKNOWN"
            record.event_time_value = None
            record.event_time_text = None
            record.event_time_status = "NONE"
            record.deleted_at = now
            record.delete_scope_id = operation_id
        self.session.flush()

    def manifest_event(self, operation: DeletionOperation) -> dict:
        tombstones = list(self.session.scalars(select(DeletionTombstone).where(
            DeletionTombstone.operation_id == operation.id
        )).all())
        return {
            "schema_version": "deletion-manifest-v1",
            "operation_id": operation.id,
            "owner_id": operation.owner_id,
            "deleted_at": operation.completed_at.isoformat() if operation.completed_at else None,
            "tombstones": [
                {
                    "tombstone_id": item.id,
                    "target_type": item.target_type,
                    "target_id": item.target_id,
                    "record_id": item.record_id,
                    "deleted_at": item.deleted_at.isoformat(),
                }
                for item in tombstones
            ],
        }

    def _append_manifest(self, path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())

    def sync_manifest(self, operation_id: str) -> DeletionOperation:
        operation = self.session.get(DeletionOperation, operation_id)
        if operation is None:
            raise DeletionError("DELETION_NOT_FOUND")
        if not operation.manifest_synced:
            self._append_manifest(self.manifest_path, self.manifest_event(operation))
            operation.manifest_synced = True
            operation.updated_at = self.clock()
            self.session.flush()
        return operation

    def cleanup_after_commit(self, operation_id: str) -> DeletionOperation:
        operation = self.session.get(DeletionOperation, operation_id)
        if operation is None:
            raise DeletionError("DELETION_NOT_FOUND")
        record_ids = [row[0] for row in self.session.query(DeletionTombstone.record_id).filter(
            DeletionTombstone.operation_id == operation_id
        ).all()]
        jobs = list(self.session.scalars(select(ExportJob).where(
            ExportJob.owner_id == operation.owner_id,
            ExportJob.status.in_(["READY", "DOWNLOADED"]),
        )).all())
        failed = False
        for job in jobs:
            # manifest_json 不含完整记录 ID 列表，因此保守撤销该 owner 全部未过期导出；
            # 这是高影响删除后的安全默认，不解析 ZIP 或重新读取私人正文。
            path = None
            if job.file_path:
                root = self.export_root.resolve()
                candidate = (self.export_root / job.file_path).resolve()
                if root in candidate.parents and candidate.suffix == ".zip":
                    path = candidate
            # 先在数据库撤销访问权限，再尽力删除物理文件；即使文件被占用，
            # 也不能让仍在有效期内的旧 ZIP 继续通过下载授权检查。
            job.status = "REVOKED"
            job.file_path = None
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                    path.parent.rmdir()
                except OSError:
                    failed = True
        operation.cleanup_status = "PARTIAL_FAILURE" if failed else "COMPLETED"
        operation.error_code = "EXPORT_CLEANUP_FAILED" if failed else None
        operation.updated_at = self.clock()
        self.session.flush()
        return operation
