from __future__ import annotations

import calendar
import re
from datetime import datetime, timedelta, timezone

UTC8 = timezone(timedelta(hours=8))
RECORD_TIMEZONE = "Asia/Shanghai"
EVENT_TEXT_MAX_CHARS = 200
_YEAR_RE = re.compile(r"^[0-9]{4}$")
_MONTH_RE = re.compile(r"^([0-9]{4})-([0-9]{2})$")
_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")


def require_aware(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def record_date_for(received_at: datetime) -> str:
    return require_aware(received_at).astimezone(UTC8).date().isoformat()


def normalize_event_time(
    precision: str,
    value: str | None,
    text: str | None,
) -> tuple[str, str | None, str | None, str]:
    """校验用户事件时间；不根据提示推断规范日期。"""
    if precision == "UNKNOWN":
        if value not in (None, ""):
            raise ValueError("UNKNOWN event time cannot have a value")
        value = None
        status = "NONE"
    elif precision == "YEAR":
        if value is None or not _YEAR_RE.fullmatch(value):
            raise ValueError("YEAR event time must be YYYY")
        status = "USER_CONFIRMED"
    elif precision == "MONTH":
        match = _MONTH_RE.fullmatch(value or "")
        if match is None or not 1 <= int(match.group(2)) <= 12:
            raise ValueError("MONTH event time must be valid YYYY-MM")
        status = "USER_CONFIRMED"
    elif precision == "DATE":
        match = _DATE_RE.fullmatch(value or "")
        if match is None:
            raise ValueError("DATE event time must be YYYY-MM-DD")
        year, month, day = (int(part) for part in match.groups())
        if not 1 <= month <= 12 or day > calendar.monthrange(year, month)[1]:
            raise ValueError("DATE event time is not a real calendar date")
        status = "USER_CONFIRMED"
    elif precision in {"AGE_RANGE", "FUZZY"}:
        if value not in (None, ""):
            raise ValueError("fuzzy event time cannot have a normalized value")
        value = None
        status = "USER_CONFIRMED"
    else:
        raise ValueError("invalid event time precision")

    if text is not None:
        if not isinstance(text, str):
            raise ValueError("event time text must be a string")
        text = text.strip() or None
        if text is not None and len(text) > EVENT_TEXT_MAX_CHARS:
            raise ValueError("event time text is too long")
    if precision in {"AGE_RANGE", "FUZZY"} and text is None:
        raise ValueError("fuzzy event time requires a user description")
    return precision, value, text, status
