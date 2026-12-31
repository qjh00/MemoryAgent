from __future__ import annotations

import pytest

from app.capture.service import CaptureService
from app.deletion.service import DeletionError, DeletionScope, DeletionService


def _make_records(session, owner_id):
    capture = CaptureService(session)
    daily = capture.create_text_record(
        owner_id=owner_id, text="每日删除范围", form_key="sec-daily",
        record_kind="MEMORY", memory_category="DAILY_NOTE",
    )
    recall = capture.create_text_record(
        owner_id=owner_id, text="回忆删除范围", form_key="sec-recall",
        record_kind="MEMORY", memory_category="RECALL",
    )
    knowledge = capture.create_text_record(
        owner_id=owner_id, text="知识删除范围", form_key="sec-knowledge",
        record_kind="KNOWLEDGE",
    )
    unclassified = capture.create_text_record(
        owner_id=owner_id, text="未分类删除范围", form_key="sec-unclassified",
    )
    return daily, recall, knowledge, unclassified


def test_section_scope_only_deletes_that_section(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        daily, recall, knowledge, unclassified = _make_records(session, owner_id)
        service = DeletionService(
            session, manifest_path=tmp_path / "d.jsonl", export_root=tmp_path / "exp"
        )
        preview = service.preview(
            owner_id, DeletionScope("RECORDS", record_ids=(recall.id,), mode="RECORD", section="recall")
        )
        assert preview["section"] == "recall"
        assert preview["record_count"] == 1
        operation = service.execute(
            owner_id,
            DeletionScope("RECORDS", record_ids=(recall.id,), mode="RECORD", section="recall"),
            "section-delete-1",
        )
        session.commit()
        assert operation.status == "COMMITTED"
        session.expire_all()
        assert session.get(type(recall), recall.id).deleted_at is not None
        assert session.get(type(daily), daily.id).deleted_at is None
        assert session.get(type(knowledge), knowledge.id).deleted_at is None
        assert session.get(type(unclassified), unclassified.id).deleted_at is None


def test_section_rejects_cross_section_ids_and_archive_mode(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        daily, recall, knowledge, unclassified = _make_records(session, owner_id)
        service = DeletionService(
            session, manifest_path=tmp_path / "d.jsonl", export_root=tmp_path / "exp"
        )
        with pytest.raises(DeletionError) as cross:
            service.preview(
                owner_id,
                DeletionScope("RECORDS", record_ids=(daily.id, recall.id), mode="RECORD", section="daily"),
            )
        assert cross.value.code == "DELETION_SECTION_SCOPE_INVALID"
        with pytest.raises(DeletionError) as archive_knowledge:
            service.preview(
                owner_id,
                DeletionScope("RECORDS", record_ids=(knowledge.id,), mode="ARCHIVE", section="knowledge"),
            )
        assert archive_knowledge.value.code == "DELETION_MODE_INVALID"
        with pytest.raises(DeletionError) as archive_unclassified:
            service.preview(
                owner_id,
                DeletionScope("RECORDS", record_ids=(unclassified.id,), mode="ARCHIVE", section="unclassified"),
            )
        assert archive_unclassified.value.code == "DELETION_MODE_INVALID"
        with pytest.raises(DeletionError) as invalid_section:
            service.preview(
                owner_id,
                DeletionScope("RECORDS", record_ids=(daily.id,), mode="RECORD", section="bogus"),
            )
        assert invalid_section.value.code == "DELETION_SECTION_INVALID"
        # 当天四个部分都可能有记录：DAY+daily 只统计 daily
        from datetime import date as date_cls

        day_preview = service.preview(
            owner_id,
            DeletionScope("DAY", record_day=date_cls.fromisoformat(daily.record_date),
                          mode="RECORD", section="daily"),
        )
        assert day_preview["record_count"] == 1


def test_day_and_all_scopes_respect_section_filter(session_factory, owner_id, tmp_path):
    with session_factory() as session:
        daily, recall, knowledge, unclassified = _make_records(session, owner_id)
        # 把几条记录放在同一天
        daily.record_date = "2026-05-05"
        recall.record_date = "2026-05-05"
        knowledge.record_date = "2026-05-05"
        unclassified.record_date = "2026-05-05"
        session.commit()
        service = DeletionService(
            session, manifest_path=tmp_path / "d.jsonl", export_root=tmp_path / "exp"
        )
        day_preview = service.preview(
            owner_id,
            DeletionScope("DAY", record_day=__import__("datetime").date(2026, 5, 5),
                          mode="RECORD", section="daily"),
        )
        assert day_preview["record_count"] == 1
        all_preview = service.preview(
            owner_id,
            DeletionScope("ALL", mode="RECORD", section="knowledge"),
        )
        assert all_preview["record_count"] == 1
        all_recall_archive = service.preview(
            owner_id,
            DeletionScope("ALL", mode="ARCHIVE", section="recall"),
        )
        assert all_recall_archive["record_count"] == 1
        assert all_recall_archive["archive_count"] == 0
