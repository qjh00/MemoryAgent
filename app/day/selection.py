from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.db.base import new_uuid
from app.review.models import CurrentArchive, ReviewDraft
from app.review.service import ReviewService
from app.styles.models import StyleCandidate
from app.styles.service import StyleCandidateService
from app.workflows.models import FactCandidate, FactExtractionRun


class DaySelectionError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class SelectionChoice:
    record_id: str
    text: str
    draft_version: int
    confirm_key: str
    candidate_id: str | None = None
    acknowledge_overwrite: bool = False
    acknowledge_replace: bool = False
    preserve_unknown: bool = False
    pause_expressive: bool = False


class DaySelectionService:
    """One explicit record at a time; never merges or confirms a whole day."""

    def __init__(self, session: Session):
        self.session = session

    def record_ids_for_day(self, owner_id: str, record_day: str) -> list[str]:
        records = list(self.session.scalars(select(SourceRecord.id).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.record_date == record_day,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.record_kind == "MEMORY",
        ).order_by(SourceRecord.received_at, SourceRecord.id)).all())
        return list(records)

    @staticmethod
    def is_pending(row: dict) -> bool:
        # 没有事实草稿且无法初始化的记录没有可处理表单，不能堵住下一条。
        # “稍后”是用户主动暂缓，不应在同一轮立即又被当成下一条；仍可手动返回。
        draft = row["draft"]
        if draft is None:
            return row.get("can_initialize", False)
        # 旧档案存在不代表新草稿已处理；只有 CONFIRMED/REJECTED/LATER 才离开本轮队列。
        return draft.status == "DRAFT"

    @staticmethod
    def can_initialize(session: Session, owner_id: str, record_id: str) -> bool:
        run = session.scalar(select(FactExtractionRun).where(
            FactExtractionRun.source_record_id == record_id,
            FactExtractionRun.status == "CANDIDATES_PENDING",
        ).order_by(FactExtractionRun.created_at.desc()).limit(1))
        if run is None:
            return False
        return session.scalar(select(FactCandidate.id).where(
            FactCandidate.run_id == run.id,
        ).limit(1)) is not None

    def review_progress(self, rows: list[dict]) -> dict:
        counts = {
            "confirmed": 0, "later": 0, "rejected": 0, "pending": 0,
            "unavailable": 0, "archive_count": 0,
        }
        for row in rows:
            draft = row["draft"]
            if row["archive"] is not None:
                counts["archive_count"] += 1
            if self.is_pending(row):
                # 即使已有旧档案，只要草稿仍待核对，就不能算作本轮已处理完。
                counts["pending"] += 1
            elif draft is not None and draft.status == "LATER":
                counts["later"] += 1
            elif draft is not None and draft.status == "REJECTED":
                counts["rejected"] += 1
            elif draft is None:
                counts["unavailable"] += 1
            else:
                counts["confirmed"] += 1
        counts["total"] = len(rows)
        return counts

    @staticmethod
    def latest_candidates(candidates: list[StyleCandidate]) -> list[StyleCandidate]:
        """Keep the newest run per record+style without deleting prior history."""
        latest: dict[str, StyleCandidate] = {}
        for candidate in candidates:
            current = latest.get(candidate.style)
            if current is None or (candidate.created_at, candidate.id) > (
                current.created_at, current.id
            ):
                latest[candidate.style] = candidate
        return list(latest.values())

    def workspace_rows(self, owner_id: str, record_day: str) -> list[dict]:
        records = list(self.session.scalars(select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.record_date == record_day,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.record_kind == "MEMORY",
        ).order_by(SourceRecord.received_at, SourceRecord.id)).all())
        result = []
        for record in records:
            draft = self.session.scalar(select(ReviewDraft).where(
                ReviewDraft.source_record_id == record.id
            ))
            archive = self.session.scalar(select(CurrentArchive).where(
                CurrentArchive.source_record_id == record.id
            ))
            candidates = list(self.session.scalars(select(StyleCandidate).where(
                StyleCandidate.source_record_id == record.id,
                StyleCandidate.owner_id == owner_id,
            ).order_by(StyleCandidate.created_at, StyleCandidate.id)).all())
            current_candidates = [
                candidate for candidate in self.latest_candidates(candidates)
                if candidate.status in {"PENDING", "EDITED"}
            ]
            result.append({
                "record": record, "draft": draft, "archive": archive,
                "can_initialize": draft is None and self.can_initialize(
                    self.session, owner_id, record.id
                ),
                "candidates": current_candidates,
                "form_key": new_uuid(),
            })
        return result

    def confirm_choice(self, owner_id: str, choice: SelectionChoice):
        record = self.session.scalar(select(SourceRecord).where(
            SourceRecord.id == choice.record_id,
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.record_kind == "MEMORY",
        ))
        if record is None:
            raise DaySelectionError("DAY_RECORD_NOT_FOUND")
        existing = self.session.scalar(select(CurrentArchive).where(
            CurrentArchive.source_record_id == record.id,
            CurrentArchive.confirm_key == choice.confirm_key,
        ))
        if existing is not None:
            if existing.current_text != choice.text:
                raise DaySelectionError("DAY_IDEMPOTENCY_REUSED")
            style_replay = self.session.scalar(select(StyleCandidate).where(
                StyleCandidate.owner_id == owner_id,
                StyleCandidate.source_record_id == record.id,
                StyleCandidate.idempotency_key == f"day-confirm:{choice.confirm_key}",
            ))
            expected_candidate = style_replay.id if style_replay is not None else None
            if expected_candidate != choice.candidate_id:
                raise DaySelectionError("DAY_IDEMPOTENCY_REUSED")
            return existing
        review = ReviewService(self.session)
        from app.review.service import ReviewError

        try:
            draft = review.get_draft(owner_id, record.id)
        except ReviewError as exc:
            if exc.code != "REVIEW_DRAFT_NOT_FOUND":
                raise
            draft = review.initialize_from_latest_run(owner_id, record.id)
            if choice.draft_version == 0:
                choice = SelectionChoice(
                    record_id=choice.record_id, text=choice.text,
                    draft_version=draft.version, confirm_key=choice.confirm_key,
                    candidate_id=choice.candidate_id,
                    acknowledge_overwrite=choice.acknowledge_overwrite,
                    acknowledge_replace=choice.acknowledge_replace,
                    preserve_unknown=choice.preserve_unknown,
                    pause_expressive=choice.pause_expressive,
                )
        text = choice.text
        confirm_version = choice.draft_version
        if choice.candidate_id:
            candidate = self.session.scalar(select(StyleCandidate).where(
                StyleCandidate.id == choice.candidate_id,
                StyleCandidate.source_record_id == choice.record_id,
                StyleCandidate.owner_id == owner_id,
            ))
            if candidate is None or candidate.status not in {"PENDING", "EDITED"}:
                raise DaySelectionError("DAY_STYLE_NOT_AVAILABLE")
            latest = StyleCandidateService.latest_by_style(list(self.session.scalars(
                select(StyleCandidate).where(
                    StyleCandidate.owner_id == owner_id,
                    StyleCandidate.source_record_id == choice.record_id,
                    StyleCandidate.style == candidate.style,
                )
            ).all()))
            if latest[(choice.record_id, candidate.style)].id != candidate.id:
                raise DaySelectionError("DAY_STYLE_NOT_CURRENT")
            reused = self.session.scalar(select(StyleCandidate.id).where(
                StyleCandidate.owner_id == owner_id,
                StyleCandidate.id != candidate.id,
                StyleCandidate.idempotency_key == f"day-confirm:{choice.confirm_key}",
            ).limit(1))
            if reused is not None:
                raise DaySelectionError("DAY_IDEMPOTENCY_REUSED")
            if choice.pause_expressive and candidate.style in {"YOUMO", "SHIYI", "SHENCHEN"}:
                raise DaySelectionError("DAY_STYLE_PAUSED")
            if (
                draft.text.strip() and draft.text != text
                and draft.status != "CONFIRMED" and not choice.acknowledge_replace
            ):
                raise DaySelectionError("STYLE_REPLACE_ACK_REQUIRED")
            if text != (candidate.edited_text if candidate.status == "EDITED" else candidate.original_text):
                candidate.edited_text = text
                candidate.status = "EDITED"
                candidate.updated_at = review.clock()
            # 风格只能替换审核草稿，不能跳过事实候选初始化与确认检查。
            review.save(
                owner_id, record.id, text=text,
                version=choice.draft_version, action="SAVE",
            )
            confirm_version = choice.draft_version + 1
        archive = review.confirm(
            owner_id, record.id, text=choice.text, version=confirm_version,
            confirm_key=choice.confirm_key,
            acknowledge_overwrite=choice.acknowledge_overwrite,
            preserve_unknown=choice.preserve_unknown,
        )
        if choice.candidate_id:
            candidate = self.session.get(StyleCandidate, choice.candidate_id)
            candidate.status = "ADOPTED"
            candidate.decided_at = review.clock()
            candidate.idempotency_key = f"day-confirm:{choice.confirm_key}"
            for other in self.session.scalars(select(StyleCandidate).where(
                StyleCandidate.source_record_id == record.id,
                StyleCandidate.owner_id == owner_id,
                StyleCandidate.status.in_(["PENDING", "EDITED"]),
                StyleCandidate.id != candidate.id,
            )).all():
                other.status = "DISCARDED"
                other.decided_at = candidate.decided_at
        self.session.flush()
        return archive

    def _review_with_draft(self, owner_id: str, record_id: str):
        review = ReviewService(self.session)
        from app.review.service import ReviewError

        try:
            review.get_draft(owner_id, record_id)
        except ReviewError as exc:
            if exc.code != "REVIEW_DRAFT_NOT_FOUND":
                raise
            review.initialize_from_latest_run(owner_id, record_id)
        return review

    def later(self, owner_id: str, record_id: str, text: str | None, version: int):
        # 稍后只改变处理状态；保留数据库中的原草稿，请求文本不能借此改写正文。
        # text 参数仅保留旧调用签名兼容性，不参与保存。
        review = self._review_with_draft(owner_id, record_id)
        draft = review.get_draft(owner_id, record_id)
        return review.save(
            owner_id, record_id, text=draft.text, version=version, action="LATER"
        )

    def reject(self, owner_id: str, record_id: str, text: str, version: int):
        review = self._review_with_draft(owner_id, record_id)
        return review.save(owner_id, record_id, text=text, version=version, action="REJECT")

    def discard_style(self, owner_id: str, candidate_id: str, record_id: str | None = None):
        statement = select(StyleCandidate).where(
            StyleCandidate.id == candidate_id,
            StyleCandidate.owner_id == owner_id,
            StyleCandidate.status.in_(["PENDING", "EDITED"]),
        )
        if record_id is not None:
            statement = statement.where(StyleCandidate.source_record_id == record_id)
        candidate = self.session.scalar(statement)
        if candidate is None:
            raise DaySelectionError("DAY_STYLE_NOT_AVAILABLE")
        candidate.status = "DISCARDED"
        candidate.decided_at = ReviewService(self.session).clock()

        self.session.flush()
        return candidate
