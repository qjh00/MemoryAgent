from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_RECORD_MAX_CHARS
from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.review.models import ArchiveSourceLink, CurrentArchive, ReviewDraft
from app.workflows.models import FactCandidate, FactExtractionRun

DRAFT_STATUSES = ("DRAFT", "LATER", "REJECTED", "CONFIRMED")


class ReviewError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ReviewService:
    def __init__(self, session: Session, clock=utc_now) -> None:
        self.session = session
        self.clock = clock

    def _record(self, owner_id: str, record_id: str) -> SourceRecord:
        record = self.session.scalar(select(SourceRecord).where(
            SourceRecord.id == record_id, SourceRecord.owner_id == owner_id
        ))
        if record is None or record.deleted_at is not None:
            raise ReviewError("REVIEW_NOT_FOUND")
        return record

    def get_draft(self, owner_id: str, record_id: str) -> ReviewDraft:
        self._record(owner_id, record_id)
        draft = self.session.scalar(select(ReviewDraft).where(
            ReviewDraft.owner_id == owner_id,
            ReviewDraft.source_record_id == record_id,
        ))
        if draft is None:
            raise ReviewError("REVIEW_DRAFT_NOT_FOUND")
        return draft

    def get_archive(self, owner_id: str, record_id: str) -> CurrentArchive:
        self._record(owner_id, record_id)
        archive = self.session.scalar(select(CurrentArchive).where(
            CurrentArchive.owner_id == owner_id,
            CurrentArchive.source_record_id == record_id,
        ))
        if archive is None:
            raise ReviewError("ARCHIVE_NOT_FOUND")
        return archive

    def initialize_from_latest_run(self, owner_id: str, record_id: str) -> ReviewDraft:
        record = self._record(owner_id, record_id)
        existing = self.session.scalar(select(ReviewDraft).where(
            ReviewDraft.source_record_id == record_id
        ))
        if existing is not None:
            return existing
        run = self.session.scalar(
            select(FactExtractionRun).where(
                FactExtractionRun.source_record_id == record_id,
                FactExtractionRun.status == "CANDIDATES_PENDING",
            ).order_by(FactExtractionRun.created_at.desc()).limit(1)
        )
        if run is None:
            raise ReviewError("REVIEW_NO_CANDIDATES")
        candidates = self.session.scalars(
            select(FactCandidate).where(FactCandidate.run_id == run.id)
            .order_by(FactCandidate.created_at, FactCandidate.event_key)
        ).all()
        if not candidates:
            raise ReviewError("REVIEW_NO_CANDIDATES")
        text = "\n\n".join(c.statement for c in candidates)
        uncertainties = [
            {
                "type": "TIME",
                "event_key": c.event_key,
                "status": c.payload_json["time"]["precision"],
                "text": c.payload_json["time"]["text"],
                "note": c.payload_json.get("uncertainty_note"),
            }
            for c in candidates
            if c.payload_json["time"]["precision"] in {"UNKNOWN", "YEAR", "MONTH"}
            or c.payload_json.get("uncertainty_note")
        ]
        draft = ReviewDraft(
            id=new_uuid(), owner_id=owner_id, source_record_id=record.id,
            run_id=run.id, status="DRAFT", text=text,
            uncertainty_json=uncertainties, source_content_hash=record.content_hash,
            version=1, created_at=self.clock(), updated_at=self.clock(),
        )
        self.session.add(draft)
        self.session.flush()
        return draft

    def save(
        self, owner_id: str, record_id: str, *, text: str, version: int,
        action: str = "SAVE",
    ) -> ReviewDraft:
        draft = self.get_draft(owner_id, record_id)
        if action not in {"SAVE", "LATER", "REJECT"}:
            raise ReviewError("REVIEW_ACTION_INVALID")
        self._validate_text(text)
        if draft.version != version:
            raise ReviewError("REVIEW_DRAFT_CONFLICT")
        if draft.status == "CONFIRMED" and action != "SAVE":
            raise ReviewError("REVIEW_ALREADY_CONFIRMED")
        draft.text = text
        draft.status = {"SAVE": "DRAFT", "LATER": "LATER", "REJECT": "REJECTED"}[action]
        draft.version += 1
        draft.updated_at = self.clock()
        self.session.flush()
        return draft

    def confirm(
        self, owner_id: str, record_id: str, *, text: str, version: int,
        confirm_key: str, acknowledge_overwrite: bool = False,
        preserve_unknown: bool = False,
    ) -> CurrentArchive:
        if not (1 <= len(confirm_key) <= 200):
            raise ReviewError("REVIEW_CONFIRM_KEY_INVALID")
        self._validate_text(text)
        record = self._record(owner_id, record_id)
        draft = self.get_draft(owner_id, record_id)
        existing = self.session.scalar(select(CurrentArchive).where(
            CurrentArchive.source_record_id == record_id,
            CurrentArchive.owner_id == owner_id,
        ))
        if existing is not None and hmac.compare_digest(existing.confirm_key, confirm_key):
            # archive.draft_version 保存确认后的版本（表单 version + 1）。
            # 重放必须与本次请求的确认前版本比较，否则同一表单永远冲突。
            if (
                existing.current_text != text
                # 网页重放携带确认前版本（archive.draft_version - 1）；
                # 已刷新的 ORM 对象可能携带确认后版本。只兼容这两个值。
                or version not in {existing.draft_version - 1, existing.draft_version}
            ):
                raise ReviewError("REVIEW_IDEMPOTENCY_REUSED")
            return existing
        if draft.version != version:
            raise ReviewError("REVIEW_DRAFT_CONFLICT")
        if draft.status == "REJECTED":
            raise ReviewError("REVIEW_DRAFT_REJECTED")
        if record.privacy_level != "NORMAL" or record.content_hash != draft.source_content_hash:
            raise ReviewError("REVIEW_SOURCE_CHANGED")
        if existing is not None and not acknowledge_overwrite:
            raise ReviewError("REVIEW_OVERWRITE_ACK_REQUIRED")
        if draft.uncertainty_json and not preserve_unknown:
            raise ReviewError("REVIEW_UNKNOWN_ACK_REQUIRED")

        uncertainty = list(draft.uncertainty_json)
        changed = self.session.execute(
            update(ReviewDraft)
            .where(ReviewDraft.id == draft.id, ReviewDraft.version == version)
            .values(
                text=text, status="CONFIRMED", version=ReviewDraft.version + 1,
                reviewed_at=self.clock(), updated_at=self.clock(),
            )
        )
        if changed.rowcount != 1:
            raise ReviewError("REVIEW_DRAFT_CONFLICT")
        self.session.expire(draft)
        now = self.clock()
        if existing is None:
            existing = CurrentArchive(
                id=new_uuid(), owner_id=owner_id, source_record_id=record_id,
                current_text=text, event_time_json={}, uncertainty_json=uncertainty,
                source_content_hash=record.content_hash, draft_version=version + 1,
                version=1, confirmed_at=now, confirm_key=confirm_key,
                created_at=now, updated_at=now,
            )
            self.session.add(existing)
            self.session.flush()
        else:
            existing.current_text = text
            existing.uncertainty_json = uncertainty
            existing.source_content_hash = record.content_hash
            existing.draft_version = version + 1
            existing.version += 1
            existing.confirmed_at = now
            existing.confirm_key = confirm_key
            existing.updated_at = now
            for link in list(existing.source_links):
                self.session.delete(link)
            self.session.flush()
        self._replace_links(existing, draft, record, text)
        self.session.flush()
        return existing

    def _replace_links(self, archive, draft, record, text) -> None:
        candidates = self.session.scalars(
            select(FactCandidate).where(FactCandidate.run_id == draft.run_id)
        ).all() if draft.run_id else []
        remaining = text
        for candidate in candidates:
            if candidate.statement not in remaining:
                continue
            remaining = remaining.replace(candidate.statement, "", 1)
            for evidence in candidate.payload_json["evidence"]:
                quote = evidence["quote"]
                status = "LOCATABLE" if quote in record.current_text else "STALE"
                self.session.add(ArchiveSourceLink(
                    archive_id=archive.id, source_record_id=record.id,
                    candidate_id=candidate.id, evidence_status=status,
                    start=evidence["start"], end=evidence["end"], quote=quote,
                    content_hash=record.content_hash, is_user_added=False,
                ))
        # 无法逐字匹配模型 statement 的部分，一律视为用户编辑/补充。
        if remaining.strip() or not candidates:
            self.session.add(ArchiveSourceLink(
                archive_id=archive.id, source_record_id=record.id,
                candidate_id=None, evidence_status="USER_EDITED",
                start=None, end=None, quote=None,
                content_hash=record.content_hash, is_user_added=True,
            ))

    @staticmethod
    def _validate_text(text: str) -> None:
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > Q07_RECORD_MAX_CHARS
        ):
            raise ReviewError("REVIEW_TEXT_INVALID")
