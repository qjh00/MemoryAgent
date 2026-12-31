from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.db.base import utc_now
from app.review.service import ReviewError, ReviewService
from app.styles.models import StyleCandidate


class StyleError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class StyleCandidateService:
    def __init__(self, session, clock=utc_now):
        self.session = session
        self.clock = clock

    def get_for_owner(self, owner_id: str, candidate_id: str) -> StyleCandidate:
        candidate = self.session.scalar(select(StyleCandidate).where(
            StyleCandidate.id == candidate_id,
            StyleCandidate.owner_id == owner_id,
        ))
        if candidate is None:
            raise StyleError("STYLE_CANDIDATE_NOT_FOUND")
        return candidate

    def edit(self, owner_id: str, candidate_id: str, text: str) -> StyleCandidate:
        candidate = self.get_for_owner(owner_id, candidate_id)
        if candidate.status not in {"PENDING", "EDITED"}:
            raise StyleError("STYLE_CANDIDATE_DECIDED")
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise StyleError("STYLE_TEXT_INVALID")
        candidate.edited_text = text
        candidate.status = "EDITED"
        candidate.updated_at = self.clock()
        self.session.flush()
        return candidate

    def discard(self, owner_id: str, candidate_id: str) -> StyleCandidate:
        candidate = self.get_for_owner(owner_id, candidate_id)
        if candidate.status == "ADOPTED":
            raise StyleError("STYLE_CANDIDATE_ALREADY_ADOPTED")
        if candidate.status != "DISCARDED":
            candidate.status = "DISCARDED"
            candidate.decided_at = self.clock()
            candidate.updated_at = candidate.decided_at
            self.session.flush()
        return candidate

    @staticmethod
    def latest_by_style(candidates: list[StyleCandidate]) -> dict[tuple[str, str], StyleCandidate]:
        latest: dict[tuple[str, str], StyleCandidate] = {}
        for candidate in candidates:
            key = (candidate.source_record_id, candidate.style)
            current = latest.get(key)
            if current is None or (candidate.created_at, candidate.id) > (
                current.created_at, current.id
            ):
                latest[key] = candidate
        return latest

    def adopt_to_review(
        self, owner_id: str, candidate_id: str, *, idempotency_key: str,
        acknowledge_replace: bool = False, text: str | None = None,
    ):
        """Put candidate text into ReviewDraft only; never writes CurrentArchive."""
        candidate = self.get_for_owner(owner_id, candidate_id)
        if not (1 <= len(idempotency_key) <= 200):
            raise StyleError("STYLE_KEY_INVALID")
        if text is not None:
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise StyleError("STYLE_TEXT_INVALID")
        if candidate.status == "ADOPTED":
            adopted_text = (
                candidate.edited_text if candidate.edited_text is not None
                else candidate.original_text
            )
            requested_text = text if text is not None else adopted_text
            if (
                candidate.idempotency_key == idempotency_key
                and requested_text == adopted_text
            ):
                return candidate.adopted_draft_id
            raise StyleError("STYLE_IDEMPOTENCY_REUSED")
        if candidate.status == "DISCARDED":
            raise StyleError("STYLE_CANDIDATE_DISCARDED")
        latest = self.latest_by_style(list(self.session.scalars(select(StyleCandidate).where(
            StyleCandidate.owner_id == owner_id,
            StyleCandidate.source_record_id == candidate.source_record_id,
            StyleCandidate.style == candidate.style,
        )).all()))
        if latest[(candidate.source_record_id, candidate.style)].id != candidate.id:
            raise StyleError("STYLE_CANDIDATE_NOT_CURRENT")
        text = text if text is not None else (
            candidate.edited_text if candidate.status == "EDITED" else candidate.original_text
        )
        same_key_other_candidate = self.session.scalar(select(StyleCandidate.id).where(
            StyleCandidate.owner_id == owner_id,
            StyleCandidate.id != candidate.id,
            StyleCandidate.idempotency_key == idempotency_key,
        ).limit(1))
        if same_key_other_candidate is not None:
            raise StyleError("STYLE_IDEMPOTENCY_REUSED")
        review = ReviewService(self.session)
        # 风格不是事实来源。必须已有可审核的事实候选草稿；没有候选、事实
        # 无效或任务失败时，不能借 STYLE_REWRITE 直接生成正式档案。
        try:
            draft = review.initialize_from_latest_run(owner_id, candidate.source_record_id)
        except ReviewError as exc:
            raise StyleError(exc.code) from exc
        if (
            draft.text.strip() and draft.text != text
            and draft.status != "CONFIRMED" and not acknowledge_replace
        ):
            raise StyleError("STYLE_REPLACE_ACK_REQUIRED")
        if text != (
            candidate.edited_text if candidate.status == "EDITED"
            else candidate.original_text
        ):
            candidate.edited_text = text
            candidate.status = "EDITED"
        saved = review.save(
            owner_id, candidate.source_record_id, text=text,
            version=draft.version, action="SAVE",
        )
        candidate.status = "ADOPTED"
        candidate.adopted_draft_id = saved.id
        candidate.idempotency_key = idempotency_key
        candidate.decided_at = self.clock()
        candidate.updated_at = candidate.decided_at
        self.session.flush()
        return saved.id
