from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.jobs.models import AnalysisItem
from app.review.models import CurrentArchive, ReviewDraft
from app.people.models import PersonMention
from app.knowledge.models import KnowledgeItem

FAILED_STATUSES = (
    "FAILED_FINAL", "FAILED_RETRYABLE", "UNKNOWN_OUTCOME",
    "SECURITY_BLOCKED", "BUDGET_BLOCKED", "CANCELLED",
)

STATUS_LABELS = {
    "PENDING": "待核对",
    "CONFIRMED": "已确认",
    "REJECTED": "已拒绝",
    "LATER": "稍后",
    "FAILED": "失败/阻断",
}


@dataclass(frozen=True)
class LibraryFilters:
    record_date: date | None = None
    date_from: date | None = None
    date_to: date | None = None
    event_from: date | None = None
    event_to: date | None = None
    status: str | None = None
    query: str | None = None
    person_id: str | None = None
    knowledge_type: str | None = None
    page: int = 1


def status_expression():
    archive = exists(select(CurrentArchive.id).where(
        CurrentArchive.source_record_id == SourceRecord.id
    ))
    draft_status = select(ReviewDraft.status).where(
        ReviewDraft.source_record_id == SourceRecord.id
    ).scalar_subquery()
    failed = exists(select(AnalysisItem.id).where(
        AnalysisItem.source_record_id == SourceRecord.id,
        AnalysisItem.status.in_(FAILED_STATUSES),
    ))
    return case(
        (archive, "CONFIRMED"),
        (draft_status == "REJECTED", "REJECTED"),
        (draft_status == "LATER", "LATER"),
        (failed, "FAILED"),
        else_="PENDING",
    )


def base_statement(owner_id: str, filters: LibraryFilters):
    status = status_expression().label("review_status")
    archive_text = select(CurrentArchive.current_text).where(
        CurrentArchive.source_record_id == SourceRecord.id
    ).scalar_subquery().label("archive_text")
    archive_id = select(CurrentArchive.id).where(
        CurrentArchive.source_record_id == SourceRecord.id
    ).scalar_subquery().label("archive_id")
    statement = select(SourceRecord, status, archive_text, archive_id).where(
        SourceRecord.owner_id == owner_id,
        SourceRecord.deleted_at.is_(None),
    )
    if filters.record_date is not None:
        statement = statement.where(SourceRecord.record_date == filters.record_date)
    if filters.date_from is not None:
        statement = statement.where(SourceRecord.record_date >= filters.date_from)
    if filters.date_to is not None:
        statement = statement.where(SourceRecord.record_date <= filters.date_to)
    if filters.event_from is not None:
        statement = statement.where(
            SourceRecord.event_time_precision == "DATE",
            SourceRecord.event_time_value >= filters.event_from.isoformat(),
        )
    if filters.event_to is not None:
        statement = statement.where(
            SourceRecord.event_time_precision == "DATE",
            SourceRecord.event_time_value <= filters.event_to.isoformat(),
        )
    if filters.query:
        escaped = filters.query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        archive_text = select(CurrentArchive.id).where(
            CurrentArchive.source_record_id == SourceRecord.id,
            func.instr(CurrentArchive.current_text, filters.query) > 0,
        )
        statement = statement.where(or_(
            func.instr(SourceRecord.current_text, filters.query) > 0,
            archive_text.exists(),
        ))
    if filters.status:
        statement = statement.where(status_expression() == filters.status)
    if filters.person_id:
        statement = statement.where(exists(select(PersonMention.id).where(
            PersonMention.source_record_id == SourceRecord.id,
            PersonMention.person_id == filters.person_id,
            PersonMention.status == "CONFIRMED",
            PersonMention.content_hash == SourceRecord.content_hash,
        )))
    if filters.knowledge_type:
        statement = statement.where(exists(select(KnowledgeItem.id).where(
            KnowledgeItem.source_record_id == SourceRecord.id,
            KnowledgeItem.knowledge_type == filters.knowledge_type,
            KnowledgeItem.review_status == "CONFIRMED",
        )))
    return statement


def list_records(session: Session, owner_id: str, filters: LibraryFilters):
    count_stmt = select(func.count()).select_from(
        base_statement(owner_id, filters).order_by(None).subquery()
    )
    total = session.scalar(count_stmt) or 0
    offset = (filters.page - 1) * 50
    rows = session.execute(
        base_statement(owner_id, filters)
        .order_by(SourceRecord.record_date.desc(), SourceRecord.received_at.desc(), SourceRecord.id)
        .offset(offset).limit(50)
    ).all()
    return rows, total


def status_counts(session: Session, owner_id: str, *, record_date: date):
    status = status_expression().label("status")
    rows = session.execute(
        select(status, func.count(SourceRecord.id))
        .where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.record_date == record_date,
        )
        .group_by(status)
    ).all()
    counts = {key: 0 for key in STATUS_LABELS}
    counts.update({row[0]: row[1] for row in rows})
    return counts
