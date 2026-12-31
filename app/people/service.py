from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.people.models import Person, PersonMergeHistory, PersonMention
from app.workflows.models import FactCandidate


class PersonError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


GENDERS = ("MALE", "FEMALE", "OTHER")
RELATIONSHIP_CATEGORIES = (
    "FAMILY",
    "PARTNER",
    "FRIEND",
    "CLASSMATE",
    "TEACHER",
    "COLLEAGUE",
    "BUSINESS",
    "NEIGHBOR",
    "OTHER",
    "UNKNOWN",
)
RELATIONSHIP_CATEGORY_LABELS = {
    "FAMILY": "家人/亲属",
    "PARTNER": "伴侣",
    "FRIEND": "朋友",
    "CLASSMATE": "同学/校友",
    "TEACHER": "老师/师长",
    "COLLEAGUE": "同事/工作关系",
    "BUSINESS": "合作/客户",
    "NEIGHBOR": "邻里",
    "OTHER": "其他",
    "UNKNOWN": "未填写",
}
PROFILE_FIELD_LIMITS = {
    "nickname": 100,
    "relationship": 100,
    "birthday": 20,
    "zodiac": 20,
    "personality": 500,
    "phone": 50,
}
_BIRTHDAY_FULL_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_BIRTHDAY_MD_RE = re.compile(r"^(\d{2})-(\d{2})$")
_UNSET = object()


class PersonService:
    def __init__(self, session: Session, clock=utc_now):
        self.session = session
        self.clock = clock

    @staticmethod
    def normalize_relationship_category(value: str | None) -> str:
        category = (value or "UNKNOWN").strip().upper()
        if category not in RELATIONSHIP_CATEGORIES:
            raise PersonError("PERSON_RELATIONSHIP_CATEGORY_INVALID")
        return category or "UNKNOWN"

    @staticmethod
    def normalize_birthday_parts(
        year: str | None = None,
        month: str | None = None,
        day: str | None = None,
    ) -> str | None:
        raw_parts = [str(part or "").strip() for part in (year, month, day)]
        if not any(raw_parts):
            return None
        year_text, month_text, day_text = raw_parts
        if not month_text or not day_text:
            raise PersonError("PERSON_BIRTHDAY_INVALID")
        try:
            month_value = int(month_text)
            day_value = int(day_text)
            if year_text:
                year_value = int(year_text)
                if not 1900 <= year_value <= date.today().year:
                    raise ValueError
                return date(year_value, month_value, day_value).isoformat()
            if not 1 <= month_value <= 12 or not 1 <= day_value <= 31:
                raise ValueError
            # 用闰年校验 2 月 29 日；年份未知时保存 MM-DD。
            date(2000, month_value, day_value)
            return f"{month_value:02d}-{day_value:02d}"
        except (TypeError, ValueError):
            raise PersonError("PERSON_BIRTHDAY_INVALID") from None

    @staticmethod
    def _validate_profile_fields(fields: dict[str, str | None]) -> dict[str, str | None]:
        cleaned: dict[str, str | None] = {}
        for field, value in fields.items():
            if value is None:
                cleaned[field] = None
                continue
            if not isinstance(value, str):
                raise PersonError("PERSON_PROFILE_INVALID")
            value = value.strip()
            if field == "gender":
                if value and value not in GENDERS:
                    raise PersonError("PERSON_PROFILE_INVALID")
                cleaned[field] = value or None
                continue
            if field == "relationship_category":
                cleaned[field] = PersonService.normalize_relationship_category(value)
                continue
            if field == "birthday" and value:
                if _BIRTHDAY_FULL_RE.fullmatch(value):
                    try:
                        year, month, day = (int(part) for part in value.split("-"))
                        date(year, month, day)
                    except ValueError:
                        raise PersonError("PERSON_BIRTHDAY_INVALID") from None
                elif _BIRTHDAY_MD_RE.fullmatch(value):
                    try:
                        month, day = (int(part) for part in value.split("-"))
                        date(2000, month, day)
                    except ValueError:
                        raise PersonError("PERSON_BIRTHDAY_INVALID") from None
                else:
                    raise PersonError("PERSON_BIRTHDAY_INVALID")
            limit = PROFILE_FIELD_LIMITS[field]
            if len(value) > limit:
                raise PersonError("PERSON_PROFILE_INVALID")
            cleaned[field] = value or None
        return cleaned

    def create_manual(
        self,
        owner_id: str,
        display_name: str,
        *,
        nickname: str | None = None,
        relationship_category: str | None = None,
        gender: str | None = None,
        relationship: str | None = None,
        birthday: str | None = None,
        zodiac: str | None = None,
        personality: str | None = None,
        phone: str | None = None,
    ) -> Person:
        name = display_name.strip() if isinstance(display_name, str) else ""
        if not (1 <= len(name) <= 100):
            raise PersonError("PERSON_NAME_INVALID")
        profile = self._validate_profile_fields({
            "nickname": nickname,
            "relationship_category": relationship_category or "UNKNOWN",
            "gender": gender,
            "relationship": relationship,
            "birthday": birthday,
            "zodiac": zodiac,
            "personality": personality,
            "phone": phone,
        })
        now = self.clock()
        person = Person(
            id=new_uuid(), owner_id=owner_id, display_name=name,
            identity_status="CONFIRMED", canonical_person_id=None,
            confirmed_at=now, updated_at=now, created_at=now, **profile,
        )
        self.session.add(person)
        self.session.flush()
        from app.audit.service import AuditService

        AuditService(self.session).record(
            owner_id=owner_id, actor_type="USER", action="PERSON_CREATED",
            entity_type="PERSON", entity_id=person.id,
            metadata={
                "decision": "MANUAL_CREATE",
                "count": sum(1 for value in profile.values() if value is not None),
            },
        )
        return person

    def update_profile(self, owner_id: str, person_id: str, **fields) -> Person:
        person = self.get_person(owner_id, person_id)
        allowed = {"display_name", "gender", "relationship_category", *PROFILE_FIELD_LIMITS}
        unknown = set(fields) - allowed
        if unknown:
            raise PersonError("PERSON_PROFILE_INVALID")
        changed: list[str] = []
        if fields.get("display_name", _UNSET) is not _UNSET:
            name = fields["display_name"]
            name = name.strip() if isinstance(name, str) else ""
            if not (1 <= len(name) <= 100):
                raise PersonError("PERSON_NAME_INVALID")
            if person.display_name != name:
                person.display_name = name
                changed.append("display_name")
        profile_input = {
            field: fields[field] for field in fields
            if field in PROFILE_FIELD_LIMITS or field == "relationship_category"
        }
        profile = self._validate_profile_fields(profile_input)
        for field, value in profile.items():
            if getattr(person, field) != value:
                setattr(person, field, value)
                changed.append(field)
        if changed:
            person.updated_at = self.clock()
            self.session.flush()
            from app.audit.service import AuditService

            AuditService(self.session).record(
                owner_id=owner_id, actor_type="USER",
                action="PERSON_PROFILE_UPDATED",
                entity_type="PERSON", entity_id=person.id,
                metadata={"count": len(changed), "decision": "MANUAL_EDIT"},
            )
        return person

    def generate_from_fact_run(self, owner_id: str, run_id: str) -> int:
        """Create independent candidates; never merge equal names across records."""
        candidates = list(self.session.scalars(select(FactCandidate).where(
            FactCandidate.run_id == run_id,
            FactCandidate.status != "REJECTED",
        )).all())
        created = 0
        for fact in candidates:
            record = self.session.get(SourceRecord, fact.source_record_id)
            if (
                record is None or record.owner_id != owner_id
                or record.deleted_at is not None or record.privacy_level != "NORMAL"
            ):
                continue
            evidence = fact.payload_json.get("evidence", [])
            for name in fact.payload_json.get("people", []):
                location = self._locate(name, record.current_text, evidence)
                if location is None:
                    # 明确出现但无法定位的称谓不自动成为人物候选。
                    continue
                start, end = location
                existing = self.session.scalar(select(PersonMention).where(
                    PersonMention.source_record_id == record.id,
                    PersonMention.start_offset == start,
                    PersonMention.end_offset == end,
                ))
                if existing is not None:
                    continue
                person = Person(
                    id=new_uuid(), owner_id=owner_id, display_name=name,
                    identity_status="CANDIDATE", canonical_person_id=None,
                    updated_at=self.clock(), created_at=self.clock(),
                )
                self.session.add(person)
                self.session.add(PersonMention(
                    id=new_uuid(), person_id=person.id,
                    source_record_id=record.id, fact_candidate_id=fact.id,
                    content_version=record.content_version,
                    content_hash=record.content_hash,
                    start_offset=start, end_offset=end, mention_text=name,
                    status="CANDIDATE", created_at=self.clock(),
                ))
                created += 1
        self.session.flush()
        return created

    @staticmethod
    def _locate(name: str, text: str, evidence: list[dict]):
        for item in evidence:
            quote = item.get("quote", "")
            quote_start = item.get("start")
            if not isinstance(quote_start, int) or quote not in text:
                continue
            relative = quote.find(name)
            if relative < 0:
                continue
            start = quote_start + relative
            end = start + len(name)
            if text[start:end] == name:
                return start, end
        # evidence 偏移失效时不猜测全文位置。
        return None

    def get_person(self, owner_id: str, person_id: str) -> Person:
        person = self.session.scalar(select(Person).where(
            Person.id == person_id, Person.owner_id == owner_id
        ))
        if person is None:
            raise PersonError("PERSON_NOT_FOUND")
        return person

    def decide(
        self, owner_id: str, person_id: str, action: str,
        display_name: str | None = None,
    ) -> Person:
        person = self.get_person(owner_id, person_id)
        now = self.clock()
        if action == "confirm":
            name = (display_name or person.display_name).strip()
            if not (1 <= len(name) <= 100):
                raise PersonError("PERSON_NAME_INVALID")
            person.display_name = name
            person.identity_status = "CONFIRMED"
            person.confirmed_at = now
            status = "CONFIRMED"
        elif action == "ignore":
            person.identity_status = "IGNORED"
            person.confirmed_at = None
            status = "IGNORED"
        elif action == "later":
            person.identity_status = "LATER"
            person.confirmed_at = None
            status = "LATER"
        else:
            raise PersonError("PERSON_ACTION_INVALID")
        person.updated_at = now
        mentions = self.session.scalars(select(PersonMention).where(
            PersonMention.person_id == person.id,
            PersonMention.status != "STALE",
        )).all()
        for mention in mentions:
            mention.status = status
            mention.reviewed_at = now
        self.session.flush()
        return person

    def rename(self, owner_id: str, person_id: str, display_name: str) -> Person:
        person = self.get_person(owner_id, person_id)
        name = display_name.strip() if isinstance(display_name, str) else ""
        if not (1 <= len(name) <= 100):
            raise PersonError("PERSON_NAME_INVALID")
        person.display_name = name
        person.updated_at = self.clock()
        self.session.flush()
        return person

    def unlink(self, owner_id: str, mention_id: str):
        mention = self.session.get(PersonMention, mention_id)
        if mention is None:
            raise PersonError("PERSON_MENTION_NOT_FOUND")
        person = self.get_person(owner_id, mention.person_id)
        self.session.delete(mention)
        self.session.flush()
        return person.id

    def refresh_stale(self, owner_id: str, record_id: str):
        record = self.session.scalar(select(SourceRecord).where(
            SourceRecord.id == record_id, SourceRecord.owner_id == owner_id
        ))
        if record is None:
            raise PersonError("PERSON_RECORD_NOT_FOUND")
        mentions = self.session.scalars(select(PersonMention).where(
            PersonMention.source_record_id == record_id,
            PersonMention.status != "IGNORED",
        )).all()
        for mention in mentions:
            if mention.content_hash != record.content_hash or not (
                0 <= mention.start_offset < mention.end_offset <= len(record.current_text)
                and record.current_text[mention.start_offset:mention.end_offset] == mention.mention_text
            ):
                mention.status = "STALE"
        self.session.flush()

    def filter_records(
        self, owner_id: str, person_id: str | None = None,
        record_date: str | None = None,
    ) -> list[SourceRecord]:
        conditions = [
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.record_kind == "MEMORY",
            SourceRecord.privacy_level == "NORMAL",
        ]
        if record_date:
            conditions.append(SourceRecord.record_date == record_date)
        query = select(SourceRecord).where(*conditions)
        if person_id:
            person = self.get_person(owner_id, person_id)
            if person.identity_status != "CONFIRMED":
                return []
            query = query.join(PersonMention, PersonMention.source_record_id == SourceRecord.id).where(
                PersonMention.person_id == person.id,
                PersonMention.status == "CONFIRMED",
                PersonMention.content_hash == SourceRecord.content_hash,
            ).distinct()
        return list(self.session.scalars(query.order_by(SourceRecord.received_at.desc())).all())

    # ------------------------------------------------------------------
    # R2-B: 手动合并 + 撤销
    # ------------------------------------------------------------------

    MERGE_ALLOWED_STATUSES = {"CANDIDATE", "CONFIRMED"}

    def merge(
        self, owner_id: str, target_person_id: str, source_person_ids: list[str],
    ) -> tuple[str, int]:
        """Merge mentions from source Person(s) into target Person. Returns (merge_id, mentions_moved).

       幂等：相同 (owner, target, sorted source_ids) 组合重复调用返回已存在记录。
        source Person 本身不删除，只移动 PersonMention.person_id。
        """
        if not source_person_ids:
            raise PersonError("PERSON_MERGE_NO_SOURCE")
        if target_person_id in source_person_ids:
            raise PersonError("PERSON_MERGE_SELF")
        normalized_source_ids: list[str] = []
        seen = set()
        for raw_source_id in source_person_ids:
            sid = (raw_source_id or "").strip()
            if not sid or sid in seen:
                continue
            seen.add(sid)
            normalized_source_ids.append(sid)
        if not normalized_source_ids:
            raise PersonError("PERSON_MERGE_NO_SOURCE")
        # 1. 校验 target 存在且属同 owner
        target = self.get_person(owner_id, target_person_id)
        # 2. 校验 sources 存在、同 owner、状态合法
        sources: list[Person] = []
        for sid in normalized_source_ids:
            p = self.session.scalar(select(Person).where(
                Person.id == sid, Person.owner_id == owner_id,
            ))
            if p is None:
                raise PersonError("PERSON_NOT_FOUND")
            if p.identity_status not in self.MERGE_ALLOWED_STATUSES:
                raise PersonError("PERSON_MERGE_INVALID_STATUS")
            sources.append(p)

        # 3. 幂等检查：重复 ID 先归一化，避免同一组合生成不同指纹。
        sorted_sources = sorted(normalized_source_ids)
        source_hash = hashlib.sha256(json.dumps(sorted_sources).encode()).hexdigest()
        existing = self.session.scalar(select(PersonMergeHistory).where(
            PersonMergeHistory.owner_id == owner_id,
            PersonMergeHistory.target_person_id == target_person_id,
            PersonMergeHistory.source_hash == source_hash,
        ))
        if existing is not None:
            return existing.id, 0  # 幂等返回

        # 4. 快照所有将被移动的 mentions
        snapshot: list[dict] = []
        source_ids = [s.id for s in sources]
        mentions = self.session.scalars(select(PersonMention).where(
            PersonMention.person_id.in_(source_ids),
        )).all()
        for m in mentions:
            snapshot.append({"mention_id": m.id, "old_person_id": m.person_id})

        # 5. 执行移动
        for m in mentions:
            m.person_id = target_person_id

        # 6. 写合并历史
        history = PersonMergeHistory(
            id=new_uuid(),
            owner_id=owner_id,
            target_person_id=target_person_id,
            source_person_ids=json.dumps(sorted_sources),
            mention_snapshot=json.dumps(snapshot),
            source_hash=source_hash,
            created_at=self.clock(),
        )
        self.session.add(history)
        self.session.flush()
        return history.id, len(snapshot)

    def unmerge(self, owner_id: str, merge_id: str) -> int:
        """撤销一次合并。恢复 PersonMention.person_id 到快照原值。"""
        history = self.session.scalar(select(PersonMergeHistory).where(
            PersonMergeHistory.id == merge_id,
            PersonMergeHistory.owner_id == owner_id,
        ))
        if history is None:
            raise PersonError("MERGE_NOT_FOUND")

        snapshot = json.loads(history.mention_snapshot)
        restored = 0
        for item in snapshot:
            mention = self.session.get(PersonMention, item["mention_id"])
            if mention is not None:
                mention.person_id = item["old_person_id"]
                restored += 1

        self.session.delete(history)
        self.session.flush()
        return restored

    def list_merge_history(self, owner_id: str, limit: int = 20) -> list[PersonMergeHistory]:
        """列出 owner 的最近合并历史（供前端展示 + 撤销入口）。"""
        return list(self.session.scalars(select(PersonMergeHistory).where(
            PersonMergeHistory.owner_id == owner_id,
        ).order_by(PersonMergeHistory.created_at.desc()).limit(limit)).all())

    # ---- R2-C GraphRAG 人物关系网 ----

    def get_relation_graph(self, owner_id: str) -> dict:
        """返回 owner 的人物关系图：node 是 Person，edge 是共同提及次数。

        只统计 PersonMention.status=CONFIRMED 的关联；过滤掉 owner_id 不匹配的 Person。
        返回格式: {"nodes": [{"id","name"}], "edges": [{"source","target","weight"}]}
        """
        from sqlalchemy import func

        # 1. 拉所有 owner 的 Person
        people = list(self.session.scalars(select(Person).where(
            Person.owner_id == owner_id,
            Person.identity_status != "IGNORED",
        )).all())
        if not people:
            return {"nodes": [], "edges": []}

        # 2. 拉所有 CONFIRMED PersonMention + SourceRecord（只拉必要列）
        confirmed_mentions = list(self.session.execute(
            select(
                PersonMention.person_id,
                PersonMention.source_record_id,
            ).where(
                PersonMention.status == "CONFIRMED",
                PersonMention.person_id.in_([p.id for p in people]),
            )
        ).all())  # returns list of Row(person_id, source_record_id)

        # 3. 构建 record_id → set(person_ids) 映射
        from collections import defaultdict
        record_to_people: dict[str, set[str]] = defaultdict(set)
        for row in confirmed_mentions:
            record_to_people[row[1]].add(row[0])

        # 4. 计算边：同一条 record 里 person_id A 和 B 共同出现 → weight+1
        edge_weights: dict[frozenset[str], int] = defaultdict(int)
        for pids in record_to_people.values():
            if len(pids) < 2:
                continue
            pid_list = sorted(pids)
            for i in range(len(pid_list)):
                for j in range(i + 1, len(pid_list)):
                    edge_weights[frozenset({pid_list[i], pid_list[j]})] += 1

        # 5. 输出
        person_map = {p.id: p for p in people}
        nodes = [{"id": p.id, "name": p.display_name} for p in people]
        edges = [
            {"source": tuple(edge)[0], "target": tuple(edge)[1], "weight": w}
            for edge, w in edge_weights.items()
        ]
        return {"nodes": nodes, "edges": edges}

    def get_person_timeline(self, owner_id: str, person_id: str) -> list[dict]:
        """返回指定 Person 关联的所有 SourceRecord，按时间倒序。"""
        person = self.session.scalar(select(Person).where(
            Person.id == person_id, Person.owner_id == owner_id,
        ))
        if person is None:
            return []

        from sqlalchemy import func

        rows = self.session.execute(
            select(
                SourceRecord.id,
                SourceRecord.record_date,
                SourceRecord.current_text,
                func.count(PersonMention.id).label("mention_count"),
            ).join(
                PersonMention, PersonMention.source_record_id == SourceRecord.id,
            ).where(
                SourceRecord.owner_id == owner_id,
                SourceRecord.deleted_at.is_(None),
                PersonMention.person_id == person_id,
                PersonMention.status == "CONFIRMED",
            ).group_by(SourceRecord.id).order_by(SourceRecord.record_date.desc())
        ).all()

        return [
            {
                "record_id": row[0],
                "record_day": row[1],
                "text_preview": (row[2] or "")[:120],
                "mention_count": row[3],
            }
            for row in rows
        ]
