from __future__ import annotations

import calendar
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.review.models import CurrentArchive

CATEGORY_LABELS = {
    "DAILY_NOTE": "每日小记",
    "RECALL": "回忆拾取",
}


def _display_date(archive: CurrentArchive, record: SourceRecord) -> tuple[str, str]:
    precision = record.event_time_precision
    value = record.event_time_value or ""
    try:
        if precision == "DATE" and len(value) == 10:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() == value:
                return parsed.isoformat(), "事件日"
        if precision == "MONTH" and len(value) == 7:
            year, month = int(value[:4]), int(value[5:7])
            calendar.monthrange(year, month)
            return date(year, month, 1).isoformat(), "事件月（按月首日）"
        if precision == "YEAR" and len(value) == 4:
            year = int(value)
            return date(year, 1, 1).isoformat(), "事件年（按年首日）"
    except (ValueError, TypeError):
        pass
    return str(record.record_date), "记录日"


def build_year_timeline(
    session: Session,
    owner_id: str,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    year: int | None = None,
) -> list[dict]:
    rows = list(session.execute(
        select(CurrentArchive, SourceRecord).join(
            SourceRecord, SourceRecord.id == CurrentArchive.source_record_id
        ).where(
            CurrentArchive.owner_id == owner_id,
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
            SourceRecord.privacy_level == "NORMAL",
        )
    ).all())
    groups: dict[int, list[dict]] = {}
    for archive, record in rows:
        display_date, date_label = _display_date(archive, record)
        try:
            parsed = date.fromisoformat(display_date)
        except ValueError:
            parsed = date.fromisoformat(str(record.record_date))
            display_date, date_label = str(record.record_date), "记录日"
        if year is not None and parsed.year != year:
            continue
        if date_from is not None and parsed < date_from:
            continue
        if date_to is not None and parsed > date_to:
            continue
        groups.setdefault(parsed.year, []).append({
            "archive": archive,
            "record": record,
            "display_date": display_date,
            "date_label": date_label,
            "kind_label": CATEGORY_LABELS.get(record.memory_category, "记忆"),
        })
    timeline = []
    for year_value in sorted(groups, reverse=True):
        items = sorted(
            groups[year_value],
            key=lambda item: (item["display_date"], str(item["archive"].id)),
            reverse=True,
        )
        timeline.append({"year": year_value, "items": items})
    return timeline
