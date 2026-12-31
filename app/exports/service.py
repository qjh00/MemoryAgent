from __future__ import annotations

import csv
import hashlib
import io
import json
import shutil
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.jobs.models import AnalysisItem, ModelCall
from app.review.models import ArchiveSourceLink, CurrentArchive, ReviewDraft

EXPORT_SCHEMA = "memory-export-v2"
URL_TTL = timedelta(minutes=15)
EXPORT_SECTIONS = ("DAILY", "RECALL", "KNOWLEDGE")
EXPORT_FORMATS = ("MARKDOWN", "CSV", "JSON")
EXPORT_SECTION_LIMIT = 500
EXPORT_SECTION_LABELS = {
    "DAILY": "每日小记",
    "RECALL": "回忆拾取",
    "KNOWLEDGE": "知识目录",
}


class ExportError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ExportScope:
    scope_type: str
    record_ids: tuple[str, ...] = ()
    record_day: date | None = None
    sections: tuple[str, ...] = ()
    date_from: date | None = None
    date_to: date | None = None
    export_format: str = "MARKDOWN"

    def canonical(self) -> dict:
        base = {
            "scope_type": self.scope_type,
            "record_ids": list(self.record_ids),
            "record_day": self.record_day.isoformat() if self.record_day else None,
        }
        if self.scope_type == "SECTION_RANGE":
            base.update({
                "sections": sorted(set(self.sections)),
                "date_from": self.date_from.isoformat() if self.date_from else None,
                "date_to": self.date_to.isoformat() if self.date_to else None,
                "export_format": self.export_format,
            })
        return base

    def request_hash(self) -> str:
        raw = json.dumps(self.canonical(), sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()


class ExportService:
    def __init__(
        self, session: Session, *, export_root: Path, clock=utc_now
    ) -> None:
        self.session = session
        self.export_root = Path(export_root)
        self.clock = clock

    @staticmethod
    def _normalized_sections(scope: ExportScope) -> tuple[str, ...]:
        sections = tuple(dict.fromkeys(scope.sections))
        if not sections or any(section not in EXPORT_SECTIONS for section in sections):
            raise ExportError("EXPORT_SECTIONS_INVALID")
        if scope.export_format not in EXPORT_FORMATS:
            raise ExportError("EXPORT_FORMAT_INVALID")
        if (
            scope.date_from is not None and scope.date_to is not None
            and scope.date_from > scope.date_to
        ):
            raise ExportError("EXPORT_DATE_RANGE_INVALID")
        return sections

    def _resolve_section_records(
        self, owner_id: str, scope: ExportScope, *, enforce_limit: bool
    ) -> list[SourceRecord]:
        from sqlalchemy import and_, or_

        sections = self._normalized_sections(scope)
        section_conditions = []
        if "DAILY" in sections:
            section_conditions.append(and_(
                SourceRecord.record_kind == "MEMORY",
                SourceRecord.memory_category == "DAILY_NOTE",
            ))
        if "RECALL" in sections:
            section_conditions.append(and_(
                SourceRecord.record_kind == "MEMORY",
                SourceRecord.memory_category == "RECALL",
            ))
        if "KNOWLEDGE" in sections:
            section_conditions.append(SourceRecord.record_kind == "KNOWLEDGE")

        query = select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
            or_(*section_conditions),
        )
        if scope.date_from is not None:
            query = query.where(SourceRecord.record_date >= scope.date_from)
        if scope.date_to is not None:
            query = query.where(SourceRecord.record_date <= scope.date_to)
        records = list(self.session.scalars(
            query.order_by(SourceRecord.record_date, SourceRecord.received_at, SourceRecord.id)
        ).all())
        if enforce_limit and len(records) > EXPORT_SECTION_LIMIT:
            raise ExportError("EXPORT_RANGE_TOO_LARGE")
        return records

    def resolve_records(self, owner_id: str, scope: ExportScope) -> list[SourceRecord]:
        if scope.scope_type == "SECTION_RANGE":
            return self._resolve_section_records(owner_id, scope, enforce_limit=True)
        if scope.scope_type == "DAY":
            if scope.record_day is None:
                raise ExportError("EXPORT_SCOPE_INVALID")
            return list(self.session.scalars(
                select(SourceRecord).where(
                    SourceRecord.owner_id == owner_id,
                    SourceRecord.deleted_at.is_(None),
                    SourceRecord.privacy_level == "NORMAL",
                    SourceRecord.record_date == scope.record_day,
                ).order_by(SourceRecord.received_at, SourceRecord.id)
            ).all())
        if not scope.record_ids or len(scope.record_ids) > 50:
            raise ExportError("EXPORT_SCOPE_SIZE_INVALID")
        if len(set(scope.record_ids)) != len(scope.record_ids):
            raise ExportError("EXPORT_SCOPE_DUPLICATE_ID")
        records = list(self.session.scalars(select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.id.in_(scope.record_ids),
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
        )).all())
        if len(records) != len(scope.record_ids):
            raise ExportError("EXPORT_SCOPE_NOT_VISIBLE")
        by_id = {record.id: record for record in records}
        return [by_id[record_id] for record_id in scope.record_ids]

    @staticmethod
    def _section_for_record(record: SourceRecord) -> str | None:
        if record.record_kind == "KNOWLEDGE":
            return "KNOWLEDGE"
        if record.record_kind == "MEMORY" and record.memory_category == "RECALL":
            return "RECALL"
        if record.record_kind == "MEMORY" and record.memory_category == "DAILY_NOTE":
            return "DAILY"
        return None

    def _preview_summary(self, owner_id: str, records: list[SourceRecord]) -> dict:
        archive_count = sum(
            self.session.scalar(select(CurrentArchive.id).where(
                CurrentArchive.source_record_id == record.id
            )) is not None
            for record in records
        )
        unknown_time_count = sum(record.event_time_precision == "UNKNOWN" for record in records)
        conflict_count = sum(record.event_time_status == "CONFLICT" for record in records)
        from app.knowledge.models import KnowledgeItem

        knowledge_count = len(records) and len(list(self.session.scalars(
            select(KnowledgeItem.id).where(
                KnowledgeItem.owner_id == owner_id,
                KnowledgeItem.source_record_id.in_([record.id for record in records]),
            )
        ).all()))
        return {
            "record_count": len(records),
            "archive_count": archive_count,
            "knowledge_count": knowledge_count,
            "original_only_count": len(records) - archive_count,
            "unknown_time_count": unknown_time_count,
            "conflict_count": conflict_count,
        }

    def preview(self, owner_id: str, scope: ExportScope) -> dict:
        if scope.scope_type == "SECTION_RANGE":
            records = self._resolve_section_records(owner_id, scope, enforce_limit=False)
            summary = self._preview_summary(owner_id, records)
            counts = {section: 0 for section in EXPORT_SECTIONS}
            for record in records:
                section = self._section_for_record(record)
                if section in counts:
                    counts[section] += 1
            knowledge_item_count = summary["knowledge_count"]
            summary.update({
                "sections": list(dict.fromkeys(scope.sections)),
                "section_counts": counts,
                "daily_count": counts["DAILY"],
                "recall_count": counts["RECALL"],
                "knowledge_count": counts["KNOWLEDGE"],
                "knowledge_item_count": knowledge_item_count,
                "date_from": scope.date_from.isoformat() if scope.date_from else "",
                "date_to": scope.date_to.isoformat() if scope.date_to else "",
                "export_format": scope.export_format,
                "max_records": EXPORT_SECTION_LIMIT,
                "too_large": len(records) > EXPORT_SECTION_LIMIT,
            })
            summary.update(self._preview_includes())
            return summary

        records = self.resolve_records(owner_id, scope)
        summary = self._preview_summary(owner_id, records)
        summary.update(self._preview_includes())
        return summary

    @staticmethod
    def _preview_includes() -> dict:
        return {
            "includes": ["所选记录的原话与当前正式版（如有）", "记录日/事件时间/记录子类型", "未知/冲突标记", "来源关联", "模型运行元数据", "仅随本次所选来源记录导出的知识正文、来源（书名/作者）与标签；不会额外夹带其他知识", "关联人物档案资料（含手工人物，含手机号等字段）"],
            "excludes": ["密钥/令牌/密码", "完整提示词", "已拒绝/稍后草稿正文", "旧确认版", "已删除知识", "飞书平台副本/附件", "严格私密记录"],
        }

    def create(
        self, owner_id: str, scope: ExportScope, idempotency_key: str
    ):
        from app.exports.models import ExportJob

        if not (1 <= len(idempotency_key) <= 200):
            raise ExportError("EXPORT_KEY_INVALID")
        request_hash = scope.request_hash()
        existing = self.session.scalar(select(ExportJob).where(
            ExportJob.owner_id == owner_id,
            ExportJob.idempotency_key == idempotency_key,
        ))
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ExportError("EXPORT_IDEMPOTENCY_REUSED")
            return existing
        records = self.resolve_records(owner_id, scope)
        if not records:
            raise ExportError("EXPORT_EMPTY_SCOPE")
        now = self.clock()
        export_id = new_uuid()
        job = ExportJob(
            id=export_id, owner_id=owner_id, status="RUNNING",
            scope_type=scope.scope_type, request_hash=request_hash,
            idempotency_key=idempotency_key, record_count=len(records),
            created_at=now,
        )
        self.session.add(job)
        self.session.flush()
        directory = self.export_root / export_id
        directory.mkdir(parents=True, exist_ok=False)
        zip_path = directory / f"memory-export-{export_id}.zip"
        try:
            manifest, index, knowledge_entries, person_entries = self._build_documents(
                job, records, scope
            )
            with zipfile.ZipFile(zip_path, "x", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
                )
                archive.writestr(
                    "index.json",
                    json.dumps(index, ensure_ascii=False, indent=2, sort_keys=True),
                )
                self._write_section_artifacts(
                    archive, scope, records, index["records"], knowledge_entries, manifest
                )
                for position, entry in enumerate(index["records"], start=1):
                    archive.writestr(
                        f"records/{position:03d}.md", entry["markdown"]
                    )
                archive.writestr(
                    "knowledge/index.json",
                    json.dumps({"schema_version": EXPORT_SCHEMA, "entries": knowledge_entries},
                               ensure_ascii=False, indent=2, sort_keys=True),
                )
                for position, entry in enumerate(knowledge_entries, start=1):
                    archive.writestr(
                        f"knowledge/{position:03d}.md", entry.pop("markdown")
                    )
                archive.writestr(
                    "persons/index.json",
                    json.dumps({"schema_version": EXPORT_SCHEMA, "entries": person_entries},
                               ensure_ascii=False, indent=2, sort_keys=True),
                )
                for position, entry in enumerate(person_entries, start=1):
                    archive.writestr(
                        f"persons/{position:03d}.md", entry.pop("markdown")
                    )
            job.status = "READY"
            job.file_path = f"{export_id}/{zip_path.name}"
            job.expires_at = now + URL_TTL
            job.manifest_json = {
                key: value for key, value in manifest.items() if key != "records"
            }
            self.session.flush()
        except Exception:
            job.status = "FAILED"
            job.error_code = "EXPORT_GENERATION_FAILED"
            self.session.flush()
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return job

    def _build_documents(self, job, records, scope: ExportScope | None = None):
        entries = []
        for position, record in enumerate(records, start=1):
            archive = self.session.scalar(select(CurrentArchive).where(
                CurrentArchive.source_record_id == record.id
            ))
            draft = self.session.scalar(select(ReviewDraft).where(
                ReviewDraft.source_record_id == record.id
            ))
            links = []
            if archive is not None:
                links = list(self.session.scalars(select(ArchiveSourceLink).where(
                    ArchiveSourceLink.archive_id == archive.id
                )).all())
            calls = list(self.session.scalars(
                select(ModelCall).join(
                    AnalysisItem, AnalysisItem.id == ModelCall.item_id
                ).where(AnalysisItem.source_record_id == record.id)
                .order_by(ModelCall.created_at, ModelCall.id)
            ).all())
            entry = {
                "position": position,
                "record_id": record.id,
                "record_date": str(record.record_date),
                "received_at": str(record.received_at) if record.received_at else None,
                "record_kind": record.record_kind,
                "memory_category": record.memory_category,
                "privacy_level": record.privacy_level,
                "source_type": record.source_type,
                "event_time": {
                    "precision": record.event_time_precision,
                    "value": record.event_time_value,
                    "text": record.event_time_text,
                    "status": record.event_time_status,
                },
                "content_version": record.content_version,
                "content_hash": record.content_hash,
                "original_text": record.current_text,
                "archive": None if archive is None else {
                    "archive_id": archive.id,
                    "text": archive.current_text,
                    "version": archive.version,
                    "confirmed_at": str(archive.confirmed_at),
                    "uncertainty": archive.uncertainty_json,
                    "source_content_hash": archive.source_content_hash,
                },
                "review_status": draft.status if draft else "PENDING",
                "sources": [
                    {
                        "candidate_id": link.candidate_id,
                        "status": link.evidence_status,
                        "start": link.start,
                        "end": link.end,
                        "quote": link.quote,
                        "content_hash": link.content_hash,
                        "is_user_added": link.is_user_added,
                    }
                    for link in links
                ],
                "model_run_metadata": [
                    {
                        "call_id": call.id,
                        "job_id": call.job_id,
                        "item_id": call.item_id,
                        "status": call.status,
                        "model": call.model,
                        "prompt_id": call.prompt_id,
                        "prompt_version": call.prompt_version,
                        "prompt_sha256": call.prompt_sha256,
                        "schema_version": call.schema_version,
                        "input_tokens": call.input_tokens,
                        "output_tokens": call.output_tokens,
                        "error_class": call.error_class,
                    }
                    for call in calls
                ],
            }
            entry["markdown"] = self._render_markdown(entry)
            entries.append(entry)
        knowledge_entries = self._build_knowledge_documents(
            job.owner_id, [record.id for record in records]
        )
        person_entries = self._build_person_documents(
            job.owner_id, [record.id for record in records]
        )
        scope_data = {
            "scope_type": job.scope_type, "request_hash": job.request_hash,
        }
        section_counts = None
        if scope is not None and scope.scope_type == "SECTION_RANGE":
            normalized_sections = sorted(set(scope.sections))
            scope_data.update({
                "sections": normalized_sections,
                "date_from": scope.date_from.isoformat() if scope.date_from else None,
                "date_to": scope.date_to.isoformat() if scope.date_to else None,
                "export_format": scope.export_format,
            })
            section_counts = {section: 0 for section in EXPORT_SECTIONS}
            for record in records:
                section = self._section_for_record(record)
                if section in section_counts:
                    section_counts[section] += 1
        manifest = {
            "schema_version": EXPORT_SCHEMA,
            "export_id": job.id,
            "generated_at": str(job.created_at),
            "scope": json.loads(json.dumps(scope_data)),
            "record_count": len(records),
            "knowledge_count": len(knowledge_entries),
            "person_count": len(person_entries),
            "content_manifest": {
                "original_text": True,
                "current_archive": True,
                "source_links": True,
                "model_run_metadata_without_payloads": True,
                "discarded_draft_text": False,
                "old_archive_versions": False,
                "knowledge_entries": True,
                "person_profiles": True,
                "feishu_platform_copies": False,
                "attachments": False,
            },
            "records": [
                {key: value for key, value in entry.items()
                 if key not in {"original_text", "archive", "sources", "model_run_metadata", "markdown"}}
                for entry in entries
            ],
        }
        if section_counts is not None:
            manifest["section_counts"] = section_counts
        # 只标记选定后在当前会话观察到的软删除；不声称能识别其他连接的并发删除。
        manifest["partial_deletion"] = any(record.deleted_at is not None for record in records)
        index = {
            "schema_version": EXPORT_SCHEMA, "records": entries, "persons": person_entries,
        }
        return manifest, index, knowledge_entries, person_entries

    def _build_person_documents(self, owner_id: str, source_record_ids: list[str]):
        from sqlalchemy import exists

        from app.people.models import Person, PersonMention

        by_person: dict[str, tuple[Person, set[str]]] = {}
        if source_record_ids:
            rows = self.session.execute(
                select(Person, PersonMention.source_record_id).join(
                    PersonMention, PersonMention.person_id == Person.id
                ).where(
                    Person.owner_id == owner_id,
                    PersonMention.source_record_id.in_(source_record_ids),
                )
            ).all()
            for person, record_id in rows:
                _existing, record_ids = by_person.get(person.id, (person, set()))
                record_ids.add(record_id)
                by_person[person.id] = (person, record_ids)
        manual_persons = list(self.session.scalars(select(Person).where(
            Person.owner_id == owner_id,
            Person.identity_status == "CONFIRMED",
            ~exists(select(PersonMention.id).where(PersonMention.person_id == Person.id)),
        ).order_by(Person.display_name, Person.id)).all())
        for person in manual_persons:
            by_person.setdefault(person.id, (person, set()))
        entries = []
        ordered = sorted(
            by_person.values(), key=lambda item: (item[0].display_name, item[0].id)
        )
        for position, (person, record_ids) in enumerate(ordered, start=1):
            entry = {
                "position": position,
                "person_id": person.id,
                "display_name": person.display_name,
                "gender": person.gender,
                "relationship": person.relationship,
                "birthday": person.birthday,
                "zodiac": person.zodiac,
                "personality": person.personality,
                "phone": person.phone,
                "mention_record_ids": sorted(record_ids),
                "identity_status": person.identity_status,
                "profile_source": "MENTION" if record_ids else "MANUAL",
                "updated_at": str(person.updated_at),
            }
            lines = [
                f"# 人物 {position:03d}：{person.display_name}", "",
                f"- 人物 ID：{person.id}",
                f"- 称呼：{person.display_name}",
                f"- 性别：{person.gender or '未知'}",
                f"- 与我的关系：{person.relationship or '未知'}",
                f"- 生日：{person.birthday or '未知'}",
                f"- 星座：{person.zodiac or '未知'}",
                f"- 性格：{person.personality or '未知'}",
                f"- 电话：{person.phone or '未知'}",
                f"- 关联记录 ID：{', '.join(sorted(record_ids)) or '无（手工人物）'}",
                "",
            ]
            entry["markdown"] = "\n".join(lines)
            entries.append(entry)
        return entries

    def _build_knowledge_documents(self, owner_id: str, source_record_ids: list[str]):
        from app.knowledge.models import KnowledgeItem, KnowledgeTag

        if not source_record_ids:
            return []
        rows = list(self.session.execute(select(KnowledgeItem, SourceRecord).join(
            SourceRecord, SourceRecord.id == KnowledgeItem.source_record_id
        ).where(
            KnowledgeItem.owner_id == owner_id,
            KnowledgeItem.source_record_id.in_(source_record_ids),
            SourceRecord.deleted_at.is_(None),
        ).order_by(KnowledgeItem.created_at, KnowledgeItem.id)).all())
        entries = []
        for position, (item, record) in enumerate(rows, start=1):
            tags = list(self.session.scalars(select(KnowledgeTag).where(
                KnowledgeTag.knowledge_item_id == item.id
            ).order_by(KnowledgeTag.name, KnowledgeTag.id)).all())
            entry = {
                "position": position,
                "knowledge_item_id": item.id,
                "source_record_id": record.id,
                "record_date": str(record.record_date),
                "content_version": record.content_version,
                "content_hash": record.content_hash,
                "text": record.current_text,
                "knowledge_type": item.knowledge_type,
                "origin_class": item.origin_class,
                "review_status": item.review_status,
                "source": {
                    "title": item.source_title, "author": item.source_author,
                    "reference": item.source_reference, "version": item.source_version,
                    "location": item.page_or_location, "note": item.source_note,
                    "status": item.source_status,
                },
                "tags": [{"name": tag.name, "status": tag.status, "origin": tag.origin} for tag in tags],
            }
            confirmed_tags = [tag.name for tag in tags if tag.status == "CONFIRMED"]
            candidate_tags = [f"{tag.name}({tag.status}/{tag.origin})" for tag in tags if tag.status != "CONFIRMED"]
            lines = [
                f"# 知识条目 {position:03d}", "", f"- 知识条目 ID：{item.id}",
                f"- 来源记录 ID：{record.id}", f"- 记录日：{record.record_date}",
                f"- 类型：{item.knowledge_type}", f"- 来源属性：{item.origin_class}",
                f"- 正式状态：{item.review_status}", f"- 来源状态：{item.source_status}",
                "", "## 正文（逐字读取来源记录）", "", record.current_text, "",
                "## 来源字段（空白表示未知，不代表已联网核实）", "",
                f"- 作者：{item.source_author or '未知'}",
                f"- 标题：{item.source_title or '未知'}",
                f"- 出处：{item.source_reference or '未知'}",
                f"- 版本：{item.source_version or '未知'}",
                f"- 位置：{item.page_or_location or '未知'}",
                f"- 备注：{item.source_note or '无'}", "",
                "## 标签", "", f"- 已确认：{', '.join(confirmed_tags) or '无'}",
                f"- 候选/其他状态：{', '.join(candidate_tags) or '无'}",
            ]
            entry["markdown"] = "\n".join(lines) + "\n"
            entries.append(entry)
        return entries

    def _write_section_artifacts(
        self, archive, scope: ExportScope, records, entries, knowledge_entries, manifest
    ) -> None:
        if scope.scope_type != "SECTION_RANGE":
            return
        entries_by_id = {entry["record_id"]: entry for entry in entries}
        knowledge_by_source: dict[str, list[dict]] = {}
        for item in knowledge_entries:
            knowledge_by_source.setdefault(item["source_record_id"], []).append(item)

        def tags_for(record_id: str) -> str:
            names = []
            for item in knowledge_by_source.get(record_id, []):
                names.extend(tag["name"] for tag in item.get("tags", []))
            return ";".join(dict.fromkeys(names))

        def title_for(record_id: str) -> str:
            titles = [
                item.get("source", {}).get("title") or ""
                for item in knowledge_by_source.get(record_id, [])
            ]
            return ";".join(title for title in titles if title)

        def csv_bytes(rows: list[SourceRecord]) -> bytes:
            buffer = io.StringIO()
            writer = csv.DictWriter(buffer, fieldnames=[
                "record_id", "record_date", "section", "record_kind", "memory_category",
                "source_type", "title", "tags", "text",
            ])
            writer.writeheader()
            for record in rows:
                writer.writerow({
                    "record_id": record.id,
                    "record_date": str(record.record_date),
                    "section": self._section_for_record(record) or "",
                    "record_kind": record.record_kind,
                    "memory_category": record.memory_category or "",
                    "source_type": record.source_type,
                    "title": title_for(record.id),
                    "tags": tags_for(record.id),
                    "text": record.current_text,
                })
            return ("\ufeff" + buffer.getvalue()).encode("utf-8")

        archive.writestr("index.csv", csv_bytes(records))
        selected_sections = [
            section for section in EXPORT_SECTIONS if section in scope.sections
        ]
        date_range = f"{scope.date_from or '不限'} 至 {scope.date_to or '不限'}"

        if scope.export_format == "CSV":
            for section in selected_sections:
                rows = [record for record in records if self._section_for_record(record) == section]
                archive.writestr(f"{section.lower()}.csv", csv_bytes(rows))
            return

        if scope.export_format == "JSON":
            archive.writestr("export.json", json.dumps({
                "schema_version": EXPORT_SCHEMA,
                "manifest": manifest,
                "records": entries,
                "knowledge": knowledge_entries,
            }, ensure_ascii=False, indent=2, sort_keys=True))
            return

        for section in selected_sections:
            section_records = [
                record for record in records if self._section_for_record(record) == section
            ]
            lines = [
                f"# {EXPORT_SECTION_LABELS[section]}导出", "",
                f"- 日期范围：{date_range}",
                f"- 记录数：{len(section_records)}",
                f"- 导出格式：Markdown", "",
            ]
            if section == "KNOWLEDGE":
                for record in section_records:
                    items = knowledge_by_source.get(record.id, [])
                    if items:
                        for item in items:
                            lines.append(item["markdown"])
                    else:
                        lines.append(entries_by_id[record.id]["markdown"])
            else:
                for record in section_records:
                    lines.append(entries_by_id[record.id]["markdown"])
            archive.writestr(f"{section.lower()}.md", "\n".join(lines))

    @staticmethod
    def _render_markdown(entry) -> str:
        lines = [
            f"# 记录 {entry['record_date']} · {entry['record_id']}",
            "",
            f"- 记录日（UTC+8）：{entry['record_date']}",
            f"- 事件时间：{entry['event_time']['text'] or entry['event_time']['value'] or '未知'}",
            f"- 事件精度/状态：{entry['event_time']['precision']} / {entry['event_time']['status']}",
            f"- 审核状态：{entry['review_status']}（仅状态，不导出未确认草稿正文）",
            f"- 内容版本：{entry['content_version']}",
            f"- 内容 SHA-256：{entry['content_hash']}",
            f"- 来源类型：{entry['source_type']}",
            "",
            "## 原话（逐字保存）", "", entry["original_text"], "",
        ]
        if entry["archive"]:
            lines += ["## 当前正式确认版", "", entry["archive"]["text"], ""]
            if entry["archive"]["uncertainty"]:
                lines += ["### 保留的不确定项", ""]
                for item in entry["archive"]["uncertainty"]:
                    lines.append(f"- {item.get('type')}: {item.get('status')} / {item.get('text')}")
                lines.append("")
        else:
            lines += ["## 当前正式确认版", "", "本条尚无用户确认的当前正式版；原话不因此被视为已确认事实。", ""]
        lines += ["## 来源关联", ""]
        if entry["sources"]:
            for source in entry["sources"]:
                lines.append(
                    f"- {source['status']} · 字符区间 {source['start']}—{source['end']}"
                    + (f" · 原文片段：{source['quote']}" if source["quote"] else " · 用户编辑/补充，无逐字原文区间")
                )
        else:
            lines.append("- 无正式档案来源关联。")
        lines += ["", "## 模型运行元数据（不含正文和完整提示词）", ""]
        for call in entry["model_run_metadata"]:
            lines.append(
                f"- {call['status']} · {call['prompt_id'] or '未调用'} {call['prompt_version'] or ''}"
                f" · sha256={call['prompt_sha256'] or '—'} · tokens={call['input_tokens']}/{call['output_tokens']}"
            )
        if not entry["model_run_metadata"]:
            lines.append("- 无模型调用记录。")
        return "\n".join(lines) + "\n"

    def get_download(self, owner_id: str, export_id: str) -> tuple[Path, object]:
        from app.exports.models import ExportJob

        job = self.session.get(ExportJob, export_id)
        if job is None or job.owner_id != owner_id:
            raise ExportError("EXPORT_NOT_FOUND")
        if job.status != "READY" or not job.file_path:
            raise ExportError("EXPORT_NOT_READY")
        if job.downloaded_at is not None:
            raise ExportError("EXPORT_ALREADY_DOWNLOADED")
        if job.expires_at is None or job.expires_at <= self.clock():
            job.status = "EXPIRED"
            self.session.flush()
            raise ExportError("EXPORT_EXPIRED")
        root = self.export_root.resolve()
        path = (self.export_root / job.file_path).resolve()
        if root not in path.parents or path.suffix != ".zip" or not path.is_file():
            raise ExportError("EXPORT_FILE_MISSING")
        return path, job
