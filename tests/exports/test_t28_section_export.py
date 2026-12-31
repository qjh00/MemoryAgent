from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.capture.models import SourceRecord
from app.db.models import AppUser
from app.exports.models import ExportJob
from app.exports.service import ExportError, ExportScope, ExportService
from app.knowledge.models import KnowledgeItem, KnowledgeTag
from tests.identity.conftest import (
    TEST_OWNER_ID,
    login_authenticated,
    read_csrf,
)

DAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 2, 0, tzinfo=timezone.utc)


def _record(
    session,
    *,
    record_id: str,
    owner_id: str = TEST_OWNER_ID,
    text: str,
    memory_category: str | None = "DAILY_NOTE",
    record_kind: str = "MEMORY",
    privacy_level: str = "NORMAL",
    deleted_at: datetime | None = None,
    day: date = DAY,
) -> SourceRecord:
    record = SourceRecord(
        id=record_id,
        owner_id=owner_id,
        source_type="WEB",
        record_kind=record_kind,
        memory_category=memory_category,
        privacy_level=privacy_level,
        current_text=text,
        content_hash=hashlib.sha256(record_id.encode("utf-8")).hexdigest(),
        content_version=1,
        version=1,
        received_at=NOW,
        record_date=day,
        record_timezone="Asia/Shanghai",
        created_at=NOW,
        updated_at=NOW,
        deleted_at=deleted_at,
    )
    session.add(record)
    return record


def _knowledge_item(session, *, record_id: str, title: str, tag: str) -> None:
    item = KnowledgeItem(
        id=f"item-{record_id}",
        owner_id=TEST_OWNER_ID,
        source_record_id=record_id,
        knowledge_type="BOOK_EXCERPT",
        origin_class="EXTERNAL_CONTENT",
        source_title=title,
        source_author="测试作者",
        source_status="USER_CONFIRMED",
        review_status="CONFIRMED",
        created_at=NOW,
        updated_at=NOW,
    )
    session.add(item)
    session.add(KnowledgeTag(
        id=f"tag-{record_id}",
        knowledge_item_id=item.id,
        owner_id=TEST_OWNER_ID,
        name=tag,
        status="CONFIRMED",
        origin="USER",
        created_at=NOW,
    ))


def _seed_section_records(session_factory) -> None:
    with session_factory() as session:
        if session.get(AppUser, TEST_OWNER_ID) is None:
            session.add(AppUser(id=TEST_OWNER_ID, display_name=None, status="ACTIVE"))
        if session.get(AppUser, "owner-other") is None:
            session.add(AppUser(id="owner-other", display_name=None, status="ACTIVE"))
        session.commit()

    with session_factory() as session:
        _record(session, record_id="sec-daily-1", text="DAILY_EXPORT_BODY_每日小记")
        _record(
            session, record_id="sec-recall-1",
            text="RECALL_EXPORT_BODY_回忆拾取", memory_category="RECALL",
        )
        knowledge = _record(
            session, record_id="sec-knowledge-1",
            text="KNOWLEDGE_EXPORT_BODY_书籍摘抄",
            memory_category=None, record_kind="KNOWLEDGE",
        )
        _knowledge_item(
            session, record_id=knowledge.id, title="导出测试书", tag="导出标签"
        )
        _record(
            session, record_id="sec-strict-1",
            text="SECTION_STRICT_SECRET", privacy_level="STRICT",
        )
        _record(
            session, record_id="sec-deleted-1",
            text="SECTION_DELETED_SECRET", deleted_at=NOW,
        )
        _record(
            session, record_id="sec-other-owner", owner_id="owner-other",
            text="SECTION_OTHER_OWNER_SECRET",
        )
        session.commit()


def _scope(
    *,
    sections=("DAILY", "RECALL", "KNOWLEDGE"),
    date_from=DAY,
    date_to=DAY,
    export_format="MARKDOWN",
) -> ExportScope:
    return ExportScope(
        "SECTION_RANGE",
        sections=tuple(sections),
        date_from=date_from,
        date_to=date_to,
        export_format=export_format,
    )


def _zip_for_job(session_factory, tmp_path: Path, export_id: str) -> zipfile.ZipFile:
    with session_factory() as session:
        stored = session.get(ExportJob, export_id)
        assert stored is not None
        zip_path = tmp_path / stored.file_path
    return zipfile.ZipFile(zip_path)


def test_section_scope_validates_sections_dates_and_format(session_factory, owner_id, tmp_path):
    service = ExportService(session_factory(), export_root=tmp_path)

    with pytest.raises(ExportError) as empty:
        service.resolve_records(owner_id, _scope(sections=()))
    assert empty.value.code == "EXPORT_SECTIONS_INVALID"

    with pytest.raises(ExportError) as bad_section:
        service.resolve_records(owner_id, _scope(sections=("SECRET",)))
    assert bad_section.value.code == "EXPORT_SECTIONS_INVALID"

    with pytest.raises(ExportError) as bad_range:
        service.resolve_records(
            owner_id,
            _scope(date_from=date(2026, 12, 31), date_to=date(2026, 12, 30)),
        )
    assert bad_range.value.code == "EXPORT_DATE_RANGE_INVALID"

    with pytest.raises(ExportError) as bad_format:
        service.preview(owner_id, _scope(export_format="PDF"))
    assert bad_format.value.code == "EXPORT_FORMAT_INVALID"


def test_section_preview_counts_and_excludes_unsafe_records(session_factory, tmp_path):
    _seed_section_records(session_factory)
    with session_factory() as session:
        preview = ExportService(session, export_root=tmp_path).preview(
            TEST_OWNER_ID, _scope()
        )

    assert preview["record_count"] == 3
    assert preview["daily_count"] == 1
    assert preview["recall_count"] == 1
    assert preview["knowledge_count"] == 1
    assert preview["knowledge_item_count"] == 1
    assert preview["too_large"] is False
    assert preview["max_records"] == 500


def test_section_date_range_includes_boundaries_and_empty_range_is_unlimited(
    session_factory, tmp_path
):
    _seed_section_records(session_factory)
    with session_factory() as session:
        _record(
            session, record_id="boundary-start", day=date(2026, 12, 1),
            text="BOUNDARY_START",
        )
        _record(
            session, record_id="boundary-end", day=date(2026, 12, 29),
            memory_category="RECALL", text="BOUNDARY_END",
        )
        session.commit()

    with session_factory() as session:
        service = ExportService(session, export_root=tmp_path)
        bounded_scope = _scope(
            date_from=date(2026, 12, 1), date_to=date(2026, 12, 29)
        )
        bounded = service.preview(TEST_OWNER_ID, bounded_scope)
        bounded_records = service.resolve_records(TEST_OWNER_ID, bounded_scope)
        assert bounded["record_count"] == 2
        assert bounded["daily_count"] == 1
        assert bounded["recall_count"] == 1
        assert {record.id for record in bounded_records} == {
            "boundary-start", "boundary-end",
        }

        empty_range = service.preview(
            TEST_OWNER_ID, _scope(date_from=None, date_to=None)
        )
        assert empty_range["record_count"] == 5
        assert empty_range["daily_count"] == 2
        assert empty_range["recall_count"] == 2
        assert empty_range["knowledge_count"] == 1
        assert empty_range["date_from"] == ""
        assert empty_range["date_to"] == ""


def test_section_preview_flags_over_limit_and_create_blocks_without_zip(
    session_factory, tmp_path
):
    with session_factory() as session:
        if session.get(AppUser, TEST_OWNER_ID) is None:
            session.add(AppUser(id=TEST_OWNER_ID, display_name=None, status="ACTIVE"))
        session.commit()

    with session_factory() as session:
        for index in range(501):
            _record(
                session,
                record_id=f"bulk-{index:03d}",
                text=f"BULK_{index}",
                day=DAY,
            )
        session.commit()

    with session_factory() as service_session:
        service = ExportService(service_session, export_root=tmp_path)
        preview = service.preview(TEST_OWNER_ID, _scope(sections=("DAILY",)))
        assert preview["record_count"] == 501
        assert preview["daily_count"] == 501
        assert preview["too_large"] is True

        with pytest.raises(ExportError) as exc:
            service.create(TEST_OWNER_ID, _scope(sections=("DAILY",)), "bulk-key")
        assert exc.value.code == "EXPORT_RANGE_TOO_LARGE"

    with session_factory() as session:
        assert session.query(ExportJob).count() == 0
    assert list(tmp_path.glob("*")) == []


def test_markdown_section_export_contains_selected_files_and_safe_content(
    session_factory, tmp_path
):
    _seed_section_records(session_factory)
    with session_factory() as session:
        service = ExportService(session, export_root=tmp_path)
        job = service.create(TEST_OWNER_ID, _scope(), "markdown-section-key")
        export_id = job.id
        session.commit()

    with _zip_for_job(session_factory, tmp_path, export_id) as archive:
        names = set(archive.namelist())
        assert {
            "manifest.json", "index.csv", "daily.md", "recall.md", "knowledge.md",
        }.issubset(names)
        daily = archive.read("daily.md").decode("utf-8")
        recall = archive.read("recall.md").decode("utf-8")
        knowledge = archive.read("knowledge.md").decode("utf-8")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))

    assert "DAILY_EXPORT_BODY_每日小记" in daily
    assert "RECALL_EXPORT_BODY_回忆拾取" in recall
    assert "KNOWLEDGE_EXPORT_BODY_书籍摘抄" in knowledge
    assert "导出标签" in knowledge
    assert "导出测试书" in knowledge
    for secret in ("SECTION_STRICT_SECRET", "SECTION_DELETED_SECRET", "SECTION_OTHER_OWNER_SECRET"):
        assert secret not in daily + recall + knowledge
    assert manifest["scope"]["scope_type"] == "SECTION_RANGE"
    assert manifest["scope"]["sections"] == ["DAILY", "KNOWLEDGE", "RECALL"]
    assert manifest["scope"]["export_format"] == "MARKDOWN"
    assert manifest["scope"]["date_from"] == "2026-12-30"
    assert manifest["scope"]["date_to"] == "2026-12-30"
    assert manifest["section_counts"] == {
        "DAILY": 1, "RECALL": 1, "KNOWLEDGE": 1,
    }


def test_selected_section_markdown_only_writes_selected_section_file(
    session_factory, tmp_path
):
    _seed_section_records(session_factory)
    with session_factory() as session:
        service = ExportService(session, export_root=tmp_path)
        job = service.create(
            TEST_OWNER_ID,
            _scope(sections=("DAILY",)),
            "markdown-daily-only-key",
        )
        export_id = job.id
        session.commit()

    with _zip_for_job(session_factory, tmp_path, export_id) as archive:
        names = set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        daily = archive.read("daily.md").decode("utf-8")

    assert "daily.md" in names
    assert "recall.md" not in names
    assert "knowledge.md" not in names
    assert "DAILY_EXPORT_BODY_每日小记" in daily
    assert "RECALL_EXPORT_BODY_回忆拾取" not in daily
    assert "KNOWLEDGE_EXPORT_BODY_书籍摘抄" not in daily
    assert manifest["scope"]["sections"] == ["DAILY"]
    assert manifest["section_counts"] == {
        "DAILY": 1, "RECALL": 0, "KNOWLEDGE": 0,
    }


@pytest.mark.parametrize(
    ("section", "file_name", "expected_text", "unexpected_text"),
    [
        ("DAILY", "daily.md", "DAILY_EXPORT_BODY_每日小记", "RECALL_EXPORT_BODY_回忆拾取"),
        ("RECALL", "recall.md", "RECALL_EXPORT_BODY_回忆拾取", "DAILY_EXPORT_BODY_每日小记"),
        ("KNOWLEDGE", "knowledge.md", "KNOWLEDGE_EXPORT_BODY_书籍摘抄", "DAILY_EXPORT_BODY_每日小记"),
    ],
)
def test_each_section_can_be_exported_separately(
    session_factory, tmp_path, section, file_name, expected_text, unexpected_text
):
    _seed_section_records(session_factory)
    with session_factory() as session:
        job = ExportService(session, export_root=tmp_path).create(
            TEST_OWNER_ID,
            _scope(sections=(section,)),
            f"{section.lower()}-only-key",
        )
        export_id = job.id
        session.commit()

    with _zip_for_job(session_factory, tmp_path, export_id) as archive:
        names = set(archive.namelist())
        content = archive.read(file_name).decode("utf-8")

    assert file_name in names
    assert expected_text in content
    assert unexpected_text not in content
    for other_file in ("daily.md", "recall.md", "knowledge.md"):
        if other_file != file_name:
            assert other_file not in names


def test_csv_section_export_has_bom_and_parseable_rows(session_factory, tmp_path):
    _seed_section_records(session_factory)
    with session_factory() as session:
        job = ExportService(session, export_root=tmp_path).create(
            TEST_OWNER_ID, _scope(export_format="CSV"), "csv-section-key"
        )
        export_id = job.id
        session.commit()

    with _zip_for_job(session_factory, tmp_path, export_id) as archive:
        assert "daily.csv" in archive.namelist()
        raw = archive.read("daily.csv")
        assert raw.startswith(b"\xef\xbb\xbf")
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        assert len(rows) == 1
        assert rows[0]["record_date"] == "2026-12-30"
        assert "DAILY_EXPORT_BODY_每日小记" in rows[0]["text"]
        assert "index.csv" in archive.namelist()
        assert "daily.md" not in archive.namelist()


def test_json_section_export_has_structured_payload(session_factory, tmp_path):
    _seed_section_records(session_factory)
    with session_factory() as session:
        job = ExportService(session, export_root=tmp_path).create(
            TEST_OWNER_ID, _scope(export_format="JSON"), "json-section-key"
        )
        export_id = job.id
        session.commit()

    with _zip_for_job(session_factory, tmp_path, export_id) as archive:
        payload = json.loads(archive.read("export.json").decode("utf-8"))
        names = set(archive.namelist())

    assert "manifest" in payload
    assert "records" in payload
    assert "knowledge" in payload
    assert payload["manifest"]["scope"]["export_format"] == "JSON"
    assert len(payload["records"]) == 3
    assert len(payload["knowledge"]) == 1
    assert {"manifest.json", "index.csv", "export.json"}.issubset(names)
    assert "daily.md" not in names


def test_web_preview_create_and_post_download_section_export(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    _seed_section_records(identity_session_factory)
    identity_client.app.state.export_root = tmp_path
    csrf = login_authenticated(identity_client)

    preview = identity_client.post("/exports/preview", data={
        "csrf_token": csrf,
        "scope_type": "SECTION_RANGE",
        "sections": ["DAILY", "KNOWLEDGE"],
        "export_format": "MARKDOWN",
        "date_from_year": "2026",
        "date_from_month": "12",
        "date_from_day": "30",
        "date_to_year": "2026",
        "date_to_month": "12",
        "date_to_day": "30",
    }, follow_redirects=False)
    assert preview.status_code == 200, preview.text
    assert "本次将包含 2 条记录" in preview.text
    assert "每日小记" in preview.text
    assert "知识目录" in preview.text
    assert 'name="sections" value="DAILY"' in preview.text
    assert 'name="sections" value="KNOWLEDGE"' in preview.text
    assert 'name="export_format" value="MARKDOWN"' in preview.text
    assert 'name="date_from" value="2026-12-30"' in preview.text
    assert 'name="date_to" value="2026-12-30"' in preview.text
    key_match = re.search(
        r'name="idempotency_key"[^>]*value="([^"]+)"', preview.text
    )
    assert key_match is not None
    idempotency_key = key_match.group(1)

    created = identity_client.post("/exports", data={
        "csrf_token": csrf,
        "scope_type": "SECTION_RANGE",
        "sections": ["DAILY", "KNOWLEDGE"],
        "export_format": "MARKDOWN",
        "date_from": "2026-12-30",
        "date_to": "2026-12-30",
        "idempotency_key": idempotency_key,
    }, follow_redirects=False)
    assert created.status_code == 303
    location = created.headers["location"]
    export_id = location.rstrip("/").split("/")[-1]

    detail = identity_client.get(location)
    assert detail.status_code == 200
    download_csrf = read_csrf(detail.text)
    downloaded = identity_client.post(
        f"/exports/{export_id}/download",
        data={"csrf_token": download_csrf},
        follow_redirects=False,
    )
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as archive:
        assert "daily.md" in archive.namelist()
        assert "knowledge.md" in archive.namelist()


def test_web_preview_requires_csrf_for_section_range(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    response = identity_client.post("/exports/preview", data={
        "scope_type": "SECTION_RANGE",
        "sections": "DAILY",
        "export_format": "CSV",
        "date_from_year": "2026",
        "date_from_month": "12",
        "date_from_day": "30",
    }, follow_redirects=False)
    assert response.status_code == 403


def test_web_section_form_validation_returns_422(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    identity_client.app.state.export_root = tmp_path
    csrf = login_authenticated(identity_client)
    base_payload = {
        "csrf_token": csrf,
        "scope_type": "SECTION_RANGE",
        "sections": ["DAILY"],
        "export_format": "MARKDOWN",
    }
    invalid_overrides = [
        {"sections": []},
        {"sections": ["SECRET"]},
        {"export_format": "PDF"},
        {"date_from": "2026-12-31", "date_to": "2026-12-30"},
    ]

    for overrides in invalid_overrides:
        payload = {**base_payload, **overrides}
        response = identity_client.post(
            "/exports/preview", data=payload, follow_redirects=False
        )
        assert response.status_code == 422, response.text

    created = identity_client.post("/exports", data={
        **base_payload,
        "sections": ["SECRET"],
        "idempotency_key": "invalid-section-create-key",
    }, follow_redirects=False)
    assert created.status_code == 422, created.text
    with identity_session_factory() as session:
        assert session.query(ExportJob).count() == 0
    assert list(tmp_path.iterdir()) == []
