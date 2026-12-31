from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.knowledge.models import (
    KNOWLEDGE_TYPE_ORIGIN,
    KNOWLEDGE_TYPES,
    ORIGIN_CLASSES,
    KnowledgeItem,
    KnowledgeTag,
    KnowledgeTagPreset,
)
from app.search.queries import MAX_QUERY_CHARS

SOURCE_FIELDS = (
    "source_title", "source_author", "source_reference", "source_version",
    "page_or_location", "source_note",
)


class KnowledgeError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class KnowledgeSourceInput:
    title: str = ""
    author: str = ""
    reference: str = ""
    version: str = ""
    location: str = ""
    note: str = ""


class KnowledgeService:
    def __init__(self, session: Session, clock=utc_now):
        self.session = session
        self.clock = clock

    def create_from_record(
        self, owner_id: str, record_id: str, *, knowledge_type: str,
        origin_class: str | None = None, source: KnowledgeSourceInput | None = None,
        tags: list[str] | None = None, confirm: bool = True,
    ) -> KnowledgeItem:
        record = self.session.scalar(select(SourceRecord).where(
            SourceRecord.id == record_id, SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
        ))
        if record is None:
            raise KnowledgeError("KNOWLEDGE_RECORD_NOT_FOUND")
        if record.privacy_level != "NORMAL":
            raise KnowledgeError("KNOWLEDGE_RECORD_STRICT")
        if record.record_kind == "MEMORY":
            raise KnowledgeError("KNOWLEDGE_RECORD_IS_MEMORY")
        if knowledge_type not in KNOWLEDGE_TYPES:
            raise KnowledgeError("KNOWLEDGE_TYPE_INVALID")
        expected_origin = KNOWLEDGE_TYPE_ORIGIN[knowledge_type]
        origin = origin_class or expected_origin
        if origin not in ORIGIN_CLASSES:
            raise KnowledgeError("KNOWLEDGE_ORIGIN_REQUIRED")
        if origin != expected_origin:
            raise KnowledgeError("KNOWLEDGE_ORIGIN_MISMATCH")
        existing = self.session.scalar(select(KnowledgeItem).where(
            KnowledgeItem.source_record_id == record_id
        ))
        if existing is not None:
            raise KnowledgeError("KNOWLEDGE_ALREADY_EXISTS")
        source = source or KnowledgeSourceInput()
        values = self._source_values(source)
        if knowledge_type != "BOOK_EXCERPT" and any(values.values()):
            raise KnowledgeError("KNOWLEDGE_SOURCE_NOT_ALLOWED")
        now = self.clock()
        has_source = any(values.values())
        item = KnowledgeItem(
            id=new_uuid(), owner_id=owner_id, source_record_id=record_id,
            knowledge_type=knowledge_type, origin_class=origin,
            **values, source_status="USER_PROVIDED" if has_source else "UNKNOWN",
            review_status="CONFIRMED" if confirm else "DRAFT",
            created_at=now, updated_at=now,
        )
        self.session.add(item)
        record.record_kind = "KNOWLEDGE"
        tag_names = self._normalize_tags(tags or [])
        for name in tag_names:
            self.session.add(KnowledgeTag(
                id=new_uuid(), knowledge_item_id=item.id, owner_id=owner_id,
                name=name, status="CONFIRMED", origin="USER", reviewed_at=now,
                created_at=now,
            ))
        self._upsert_presets(owner_id, tag_names, now=now)
        self.session.flush()
        return item

    def list_backfill_records(self, owner_id: str) -> list[SourceRecord]:
        """List only explicit KNOWLEDGE records that have no KnowledgeItem yet."""
        return list(self.session.scalars(select(SourceRecord).outerjoin(
            KnowledgeItem, KnowledgeItem.source_record_id == SourceRecord.id
        ).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
            SourceRecord.record_kind == "KNOWLEDGE",
            KnowledgeItem.id.is_(None),
        ).order_by(SourceRecord.record_date.desc(), SourceRecord.received_at.desc())).all())

    def backfill_from_knowledge_record(
        self, owner_id: str, record_id: str, *, knowledge_type: str,
        origin_class: str | None, source: KnowledgeSourceInput, tags: list[str],
    ) -> KnowledgeItem:
        record = self.session.scalar(select(SourceRecord).where(
            SourceRecord.id == record_id, SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
        ))
        if record is None or record.record_kind != "KNOWLEDGE":
            raise KnowledgeError("KNOWLEDGE_RECORD_NOT_FOUND")
        return self.create_from_record(
            owner_id, record_id, knowledge_type=knowledge_type,
            origin_class=origin_class, source=source, tags=tags, confirm=True,
        )

    def get(self, owner_id: str, item_id: str) -> KnowledgeItem:
        item = self.session.scalar(select(KnowledgeItem).where(
            KnowledgeItem.id == item_id, KnowledgeItem.owner_id == owner_id
        ))
        if item is None:
            raise KnowledgeError("KNOWLEDGE_NOT_FOUND")
        return item

    def update_classification(
        self, owner_id: str, item_id: str, *, knowledge_type: str, origin_class: str,
    ) -> KnowledgeItem:
        item = self.get(owner_id, item_id)
        if knowledge_type not in KNOWLEDGE_TYPES:
            raise KnowledgeError("KNOWLEDGE_TYPE_INVALID")
        expected_origin = KNOWLEDGE_TYPE_ORIGIN[knowledge_type]
        origin = origin_class or expected_origin
        if origin not in ORIGIN_CLASSES:
            raise KnowledgeError("KNOWLEDGE_ORIGIN_REQUIRED")
        if origin != expected_origin:
            raise KnowledgeError("KNOWLEDGE_ORIGIN_MISMATCH")
        item.knowledge_type = knowledge_type
        item.origin_class = origin
        item.updated_at = self.clock()
        self.session.flush()
        return item

    def update_source(
        self, owner_id: str, item_id: str, source: KnowledgeSourceInput,
        *, confirm_unknown: bool = False,
    ) -> KnowledgeItem:
        item = self.get(owner_id, item_id)
        if item.knowledge_type != "BOOK_EXCERPT":
            raise KnowledgeError("KNOWLEDGE_SOURCE_NOT_ALLOWED")
        values = self._source_values(source)
        legacy_fields = (
            "source_reference", "source_version", "page_or_location", "source_note",
        )
        has_legacy = any(values.get(field) for field in legacy_fields)
        for field, value in values.items():
            if field in legacy_fields and not has_legacy:
                # 新界面只提交书名/作者；未提交旧扩展字段时保留历史值不动。
                continue
            setattr(item, field, value or None)
        if any(values.values()):
            item.source_status = "USER_CONFIRMED"
        elif confirm_unknown:
            item.source_status = "USER_CONFIRMED"
        else:
            item.source_status = "UNKNOWN"
        item.updated_at = self.clock()
        self.session.flush()
        return item

    def add_confirmed_tags(self, owner_id: str, item_id: str, tags: list[str]):
        item = self.get(owner_id, item_id)
        now = self.clock()
        tag_names = self._normalize_tags(tags)
        for name in tag_names:
            existing = self.session.scalar(select(KnowledgeTag).where(
                KnowledgeTag.knowledge_item_id == item.id,
                KnowledgeTag.name == name,
            ))
            if existing is None:
                self.session.add(KnowledgeTag(
                    id=new_uuid(), knowledge_item_id=item.id, owner_id=owner_id,
                    name=name, status="CONFIRMED", origin="USER",
                    reviewed_at=now, created_at=now,
                ))
            elif existing.status != "CONFIRMED":
                existing.status = "CONFIRMED"
                existing.origin = "USER"
                existing.reviewed_at = now
        self._upsert_presets(owner_id, tag_names, now=now)
        self.session.flush()

    def _upsert_presets(
        self, owner_id: str, tag_names: list[str], *, now=None
    ) -> None:
        if not tag_names:
            return
        existing_names = set(self.session.scalars(
            select(KnowledgeTagPreset.name).where(
                KnowledgeTagPreset.owner_id == owner_id,
                KnowledgeTagPreset.name.in_(tag_names),
            )
        ).all())
        timestamp = now or self.clock()
        for name in tag_names:
            if name in existing_names:
                continue
            self.session.add(KnowledgeTagPreset(
                id=new_uuid(), owner_id=owner_id, name=name, created_at=timestamp,
            ))
            existing_names.add(name)

    def list_preset_tags(self, owner_id: str) -> list[KnowledgeTagPreset]:
        return list(self.session.scalars(select(KnowledgeTagPreset).where(
            KnowledgeTagPreset.owner_id == owner_id
        ).order_by(KnowledgeTagPreset.name, KnowledgeTagPreset.id)).all())

    def list_confirmed_tags(self, owner_id: str) -> list[str]:
        rows = self.session.scalars(select(KnowledgeTag.name).where(
            KnowledgeTag.owner_id == owner_id,
            KnowledgeTag.status == "CONFIRMED",
        ).distinct().order_by(KnowledgeTag.name)).all()
        return list(rows)

    def review_ai_tag(self, owner_id: str, tag_id: str, decision: str) -> KnowledgeTag:
        if decision not in {"confirm", "reject"}:
            raise KnowledgeError("KNOWLEDGE_TAG_DECISION_INVALID")
        tag = self.session.get(KnowledgeTag, tag_id)
        if tag is None or tag.owner_id != owner_id:
            raise KnowledgeError("KNOWLEDGE_TAG_NOT_FOUND")
        if tag.origin != "AI":
            raise KnowledgeError("KNOWLEDGE_TAG_NOT_AI_CANDIDATE")
        if tag.status != "CANDIDATE":
            raise KnowledgeError("KNOWLEDGE_TAG_ALREADY_REVIEWED")
        tag.status = "CONFIRMED" if decision == "confirm" else "REJECTED"
        tag.reviewed_at = self.clock()
        self.session.flush()
        return tag

    def remove_tag(self, owner_id: str, tag_id: str):
        tag = self.session.get(KnowledgeTag, tag_id)
        if tag is None or tag.owner_id != owner_id:
            raise KnowledgeError("KNOWLEDGE_TAG_NOT_FOUND")
        self.session.delete(tag)
        self.session.flush()

    @staticmethod
    def _normalize_tags(tags: list[str]) -> list[str]:
        result = []
        for raw in tags:
            name = " ".join(raw.strip().split())
            if not name or len(name) > 50:
                raise KnowledgeError("KNOWLEDGE_TAG_INVALID")
            if name not in result:
                result.append(name)
        if len(result) > 30:
            raise KnowledgeError("KNOWLEDGE_TAG_TOO_MANY")
        return result

    @staticmethod
    def _source_values(source: KnowledgeSourceInput) -> dict[str, str | None]:
        mapping = {
            "source_title": source.title, "source_author": source.author,
            "source_reference": source.reference, "source_version": source.version,
            "page_or_location": source.location, "source_note": source.note,
        }
        limits = {
            "source_title": 300, "source_author": 200, "source_reference": 500,
            "source_version": 100, "page_or_location": 100, "source_note": 500,
        }
        for field, value in mapping.items():
            if not isinstance(value, str) or len(value) > limits[field]:
                raise KnowledgeError("KNOWLEDGE_SOURCE_INVALID")
            mapping[field] = value.strip() or None
        return mapping

    def search(
        self, owner_id: str, *, knowledge_type: str | None = None,
        source: str | None = None, tag: str | None = None,
        keyword: str | None = None, include_unconfirmed: bool = False,
        date_from=None, date_to=None,
    ) -> list[tuple[KnowledgeItem, SourceRecord]]:
        if keyword is not None and (
            not isinstance(keyword, str)
            or len(keyword.strip()) > MAX_QUERY_CHARS
        ):
            raise KnowledgeError("KNOWLEDGE_QUERY_TOO_LONG")
        conditions = [KnowledgeItem.owner_id == owner_id]
        if not include_unconfirmed:
            conditions.append(KnowledgeItem.review_status == "CONFIRMED")
        if knowledge_type:
            if knowledge_type not in KNOWLEDGE_TYPES:
                raise KnowledgeError("KNOWLEDGE_TYPE_INVALID")
            conditions.append(KnowledgeItem.knowledge_type == knowledge_type)
        if source:
            needle = f"%{source.strip()}%"
            conditions.append(or_(
                KnowledgeItem.source_title.like(needle),
                KnowledgeItem.source_author.like(needle),
            ))
        if date_from is not None:
            conditions.append(SourceRecord.record_date >= date_from)
        if date_to is not None:
            conditions.append(SourceRecord.record_date <= date_to)
        query = select(KnowledgeItem, SourceRecord).join(
            SourceRecord, SourceRecord.id == KnowledgeItem.source_record_id
        ).where(
            *conditions,
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
        )
        if tag:
            query = query.join(KnowledgeTag, KnowledgeTag.knowledge_item_id == KnowledgeItem.id).where(
                KnowledgeTag.name == tag.strip(),
                KnowledgeTag.status == "CONFIRMED",
            )
        if keyword and keyword.strip():
            needle = keyword.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(SourceRecord.current_text.like(f"%{needle}%", escape="\\"))
        query = query.order_by(KnowledgeItem.created_at.desc()).distinct()
        return [(item, record) for item, record in self.session.execute(query).all()]
