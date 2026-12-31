from __future__ import annotations

import uuid
from datetime import date
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.capture.service import CaptureService
from app.web.date_controls import DateControlError, parse_date_field, parse_date_range
from tests.identity.conftest import TEST_OWNER_ID, login


def test_date_unit_01_legacy_iso_parameters_are_supported() -> None:
    start = parse_date_field(
        {"date_from": "2026-12-01"}, "date_from", "记录日开始"
    )
    end = parse_date_field({"date_to": "2026-12-29"}, "date_to", "记录日结束")

    assert start.value == date(2026, 12, 1)
    assert end.value == date(2026, 12, 29)
    assert start.raw == "2026-12-01"
    assert end.raw == "2026-12-29"


def test_date_unit_02_segmented_parameters_are_supported() -> None:
    parsed = parse_date_field(
        {
            "date_from_year": "2026",
            "date_from_month": "12",
            "date_from_day": "29",
        },
        "date_from",
        "记录日开始",
    )

    assert parsed.value == date(2026, 12, 29)
    assert parsed.year == "2026"
    assert parsed.month == "12"
    assert parsed.day == "29"


def test_date_unit_03_all_blank_segments_mean_no_filter() -> None:
    parsed = parse_date_field(
        {
            "date_from_year": "",
            "date_from_month": None,
            "date_from_day": "",
        },
        "date_from",
        "记录日开始",
    )

    assert parsed.value is None
    assert parsed.raw == ""
    assert (parsed.year, parsed.month, parsed.day) == ("", "", "")


@pytest.mark.parametrize(
    ("parts", "missing"),
    [
        ({"date_from_year": "2026"}, "月、日"),
        ({"date_from_year": "2026", "date_from_month": "12"}, "日"),
        ({"date_from_month": "12", "date_from_day": "29"}, "年"),
    ],
)
def test_date_unit_04_partial_date_is_rejected_with_field_name(parts, missing) -> None:
    with pytest.raises(DateControlError) as exc_info:
        parse_date_field(parts, "date_from", "记录日开始")

    message = str(exc_info.value)
    assert "记录日开始" in message
    assert "不完整" in message
    assert missing in message


@pytest.mark.parametrize(
    "raw",
    ["2026-02-30", "2026-13-01", "2023-02-29", "not-a-date"],
)
def test_date_unit_05_invalid_calendar_date_is_rejected(raw: str) -> None:
    with pytest.raises(DateControlError) as exc_info:
        parse_date_field({"date_from": raw}, "date_from", "记录日开始")

    assert "记录日开始" in str(exc_info.value)
    assert "有效日期" in str(exc_info.value)


def test_date_unit_06_leap_year_rules_are_enforced() -> None:
    leap_day = parse_date_field(
        {"date_from": "2024-02-29"}, "date_from", "记录日开始"
    )
    assert leap_day.value == date(2024, 2, 29)

    with pytest.raises(DateControlError):
        parse_date_field({"date_from": "2026-02-29"}, "date_from", "记录日开始")


def test_date_unit_07_reversed_range_is_rejected() -> None:
    with pytest.raises(DateControlError) as exc_info:
        parse_date_range(
            {"date_from": "2026-12-29", "date_to": "2026-12-01"},
            start_prefix="date_from",
            end_prefix="date_to",
            start_label="记录日开始",
            end_label="记录日结束",
        )

    message = str(exc_info.value)
    assert "记录日开始" in message
    assert "记录日结束" in message
    assert "不能晚于" in message


def test_date_unit_08_conflicting_legacy_and_segmented_values_are_rejected() -> None:
    params = {
        "date_from": "2026-12-01",
        "date_from_year": "2026",
        "date_from_month": "11",
        "date_from_day": "30",
    }
    with pytest.raises(DateControlError) as exc_info:
        parse_date_field(params, "date_from", "记录日开始")

    assert "不一致" in str(exc_info.value)


def test_date_web_01_daily_segmented_values_render_and_validate(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    response = identity_client.get(
        "/display/daily",
        params=[
            ("q", "日期回显"),
            ("date_from_year", "2026"),
            ("date_from_month", "12"),
            ("date_from_day", "01"),
            ("date_to_year", "2026"),
            ("date_to_month", "12"),
            ("date_to_day", "29"),
        ],
    )

    assert response.status_code == 200
    assert 'name="date_from_year"' in response.text
    assert 'name="date_from_month"' in response.text
    assert 'name="date_from_day"' in response.text
    assert 'name="date_to_year"' in response.text
    assert 'name="date_to_month"' in response.text
    assert 'name="date_to_day"' in response.text
    assert 'value="2026" selected' in response.text
    assert 'value="12" selected' in response.text
    assert 'value="29" selected' in response.text
    assert 'type="date"' not in response.text


def test_date_web_01_recall_segmented_values_render_and_validate(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    response = identity_client.get(
        "/display/recall",
        params=[
            ("event_from_year", "2026"),
            ("event_from_month", "05"),
            ("event_from_day", "01"),
            ("event_to_year", "2026"),
            ("event_to_month", "05"),
            ("event_to_day", "31"),
        ],
    )

    assert response.status_code == 200
    assert 'name="event_from_year"' in response.text
    assert 'name="event_to_day"' in response.text
    assert 'value="05" selected' in response.text
    assert 'type="date"' not in response.text


def test_date_web_invalid_partial_value_returns_422_and_keeps_input(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    response = identity_client.get(
        "/display/daily",
        params=[
            ("q", "保留关键词"),
            ("date_from_year", "2026"),
            ("date_from_month", "12"),
        ],
    )

    assert response.status_code == 422
    assert "记录日开始" in response.text
    assert "不完整" in response.text
    assert 'value="保留关键词"' in response.text
    assert 'value="2026" selected' in response.text
    assert 'value="12" selected' in response.text


def test_date_web_conflicting_parameters_return_422(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    response = identity_client.get(
        "/display/recall",
        params=[
            ("event_from", "2026-12-01"),
            ("event_from_year", "2026"),
            ("event_from_month", "11"),
            ("event_from_day", "30"),
        ],
    )

    assert response.status_code == 422
    assert "不一致" in response.text


def test_ui_display_daily_title_and_scroll_container(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    empty = identity_client.get("/display/daily")
    filtered = identity_client.get("/display/daily", params={"q": "任意关键词"})

    assert empty.status_code == 200
    assert "<h3>全部内容</h3>" in empty.text
    assert 'class="record-scroll"' in empty.text
    assert "<h3>筛选内容</h3>" in filtered.text


def test_ui_display_recall_title_and_scroll_container(
    identity_client: TestClient, initialized_owner
) -> None:
    login(identity_client)

    empty = identity_client.get("/display/recall")
    filtered = identity_client.get("/display/recall", params={"event_from": "2026-12-01"})

    assert empty.status_code == 200
    assert "<h3>全部内容</h3>" in empty.text
    assert 'class="record-scroll"' in empty.text
    assert "<h3>筛选内容</h3>" in filtered.text


def test_date_web_02_daily_pagination_preserves_segmented_filters(
    identity_client: TestClient,
    identity_session_factory,
    initialized_owner,
) -> None:
    login(identity_client)
    keyword = f"T28分页共同词-{uuid.uuid4().hex}"

    with identity_session_factory() as session:
        capture = CaptureService(session)
        for index in range(51):
            record = capture.create_text_record(
                owner_id=TEST_OWNER_ID,
                text=f"{keyword}-{index}",
                form_key=f"t28-date-page-{uuid.uuid4().hex}",
                record_kind="MEMORY",
                memory_category="DAILY_NOTE",
            )
            record.record_date = date(2026, 12, 15)
        session.commit()

    response = identity_client.get(
        "/display/daily",
        params=[
            ("q", keyword),
            ("date_from_year", "2026"),
            ("date_from_month", "12"),
            ("date_from_day", "01"),
            ("date_to_year", "2026"),
            ("date_to_month", "12"),
            ("date_to_day", "31"),
        ],
    )

    assert response.status_code == 200
    assert "下一页" in response.text
    assert "date_from_year=2026" in response.text
    assert "date_from_month=12" in response.text
    assert "date_from_day=01" in response.text
    assert "date_to_year=2026" in response.text
    assert "date_to_month=12" in response.text
    assert "date_to_day=31" in response.text
    assert f"q={quote(keyword)}" in response.text
    assert f'value="{keyword}"' in response.text
