from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping
from urllib.parse import urlencode


class DateControlError(ValueError):
    """Raised when a user-facing date filter is incomplete or invalid."""

    def __init__(
        self,
        message: str,
        *,
        field: "DateFieldValue | None" = None,
        start_field: "DateFieldValue | None" = None,
        end_field: "DateFieldValue | None" = None,
    ) -> None:
        super().__init__(message)
        self.field = field
        self.start_field = start_field
        self.end_field = end_field


@dataclass(frozen=True)
class DateFieldValue:
    prefix: str
    label: str
    value: date | None
    raw: str
    year: str = ""
    month: str = ""
    day: str = ""

    @property
    def is_set(self) -> bool:
        return self.value is not None


def _clean(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise DateControlError("日期参数必须是字符串。")
    return value.strip()


def empty_date_field(prefix: str, label: str) -> DateFieldValue:
    return DateFieldValue(
        prefix=prefix,
        label=label,
        value=None,
        raw="",
        year="",
        month="",
        day="",
    )


def _parse_iso_date(raw: str, label: str) -> date:
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise DateControlError(f"{label}不是有效日期，请检查年、月、日。") from exc
    # date.fromisoformat accepts a few compact forms in newer Python versions.
    # Filter URLs use the stable YYYY-MM-DD contract.
    if parsed.isoformat() != raw:
        raise DateControlError(f"{label}日期格式必须为 YYYY-MM-DD。")
    return parsed


def _parse_part(value: str, label: str, part_name: str) -> int:
    if not value:
        raise DateControlError(f"{label}的{part_name}不能为空。")
    if not (value.isascii() and value.isdecimal()):
        raise DateControlError(f"{label}的{part_name}必须是数字。")
    try:
        return int(value)
    except ValueError as exc:
        raise DateControlError(f"{label}的{part_name}不是有效数字。") from exc


def _parse_segmented_date(
    params: Mapping[str, Any], prefix: str, label: str
) -> DateFieldValue:
    year_text = _clean(params.get(f"{prefix}_year"))
    month_text = _clean(params.get(f"{prefix}_month"))
    day_text = _clean(params.get(f"{prefix}_day"))

    missing: list[str] = []
    if not year_text:
        missing.append("年")
    if not month_text:
        missing.append("月")
    if not day_text:
        missing.append("日")
    if missing:
        raise DateControlError(
            f"{label}不完整，请把{'、'.join(missing)}选择完整。",
            field=DateFieldValue(
                prefix=prefix,
                label=label,
                value=None,
                raw="",
                year=year_text,
                month=month_text,
                day=day_text,
            ),
        )

    year = _parse_part(year_text, label, "年份")
    month = _parse_part(month_text, label, "月份")
    day = _parse_part(day_text, label, "日期")
    try:
        parsed = date(year, month, day)
    except ValueError as exc:
        raise DateControlError(
            f"{label}不是有效日期：{year_text} 年 {month_text} 月没有 {day_text} 日，请检查闰年和大小月。",
            field=DateFieldValue(
                prefix=prefix,
                label=label,
                value=None,
                raw="",
                year=year_text,
                month=month_text,
                day=day_text,
            ),
        ) from exc

    return DateFieldValue(
        prefix=prefix,
        label=label,
        value=parsed,
        raw=parsed.isoformat(),
        year=str(parsed.year),
        month=f"{parsed.month:02d}",
        day=f"{parsed.day:02d}",
    )


def parse_date_field(
    params: Mapping[str, Any], prefix: str, label: str
) -> DateFieldValue:
    """Parse one date field from legacy ISO or segmented query parameters."""

    legacy = _clean(params.get(prefix))
    segmented_values = (
        _clean(params.get(f"{prefix}_year")),
        _clean(params.get(f"{prefix}_month")),
        _clean(params.get(f"{prefix}_day")),
    )
    has_segmented = any(segmented_values)

    if legacy and has_segmented:
        legacy_date = _parse_iso_date(legacy, label)
        try:
            segmented = _parse_segmented_date(params, prefix, label)
        except DateControlError as exc:
            raise DateControlError(
                f"{label}同时包含旧日期参数和年月日选择，但分段选择不完整或无效，"
                "请统一使用一种日期选择方式。",
                field=getattr(exc, "field", None),
            ) from exc
        if segmented.value != legacy_date:
            raise DateControlError(
                f"{label}的旧日期参数与年月日选择不一致，请确认后重新提交。",
                field=segmented,
            )
        return segmented

    if legacy:
        parsed = _parse_iso_date(legacy, label)
        return DateFieldValue(
            prefix=prefix,
            label=label,
            value=parsed,
            raw=legacy,
            year=str(parsed.year),
            month=f"{parsed.month:02d}",
            day=f"{parsed.day:02d}",
        )

    if has_segmented:
        return _parse_segmented_date(params, prefix, label)

    return empty_date_field(prefix, label)


def parse_date_range(
    params: Mapping[str, Any],
    *,
    start_prefix: str,
    end_prefix: str,
    start_label: str,
    end_label: str,
) -> tuple[DateFieldValue, DateFieldValue]:
    try:
        start_field = parse_date_field(params, start_prefix, start_label)
    except DateControlError as exc:
        if exc.field is None:
            exc.field = empty_date_field(start_prefix, start_label)
        raise

    try:
        end_field = parse_date_field(params, end_prefix, end_label)
    except DateControlError as exc:
        exc.start_field = start_field
        if exc.field is None:
            exc.field = empty_date_field(end_prefix, end_label)
        raise

    if (
        start_field.value is not None
        and end_field.value is not None
        and start_field.value > end_field.value
    ):
        raise DateControlError(
            f"{start_label}不能晚于{end_label}，请调整日期范围。",
            start_field=start_field,
            end_field=end_field,
        )

    return start_field, end_field


def build_page_href(path: str, query_params: Any, page: int) -> str:
    """Build a pagination URL while preserving every current filter."""

    items: list[tuple[str, str]] = []
    multi_items = getattr(query_params, "multi_items", None)
    if callable(multi_items):
        raw_items = multi_items()
    else:
        raw_items = list(query_params.items())

    for key, value in raw_items:
        if key == "page":
            continue
        items.append((key, str(value)))
    items.append(("page", str(page)))
    return f"{path}?{urlencode(items)}"
