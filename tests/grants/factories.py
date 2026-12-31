from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.db.models import AppUser


def ensure_owner(session: Session, owner_id: str) -> None:
    if session.get(AppUser, owner_id) is None:
        now = utc_now()
        session.add(
            AppUser(
                id=owner_id,
                display_name="合成测试用户",
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )
        )
        session.flush()


def create_record(
    session: Session,
    owner_id: str,
    *,
    text: str = "合成记忆原文",
    kind: str = "MEMORY",
    privacy: str = "NORMAL",
    deleted: bool = False,
    record_id: str | None = None,
):
    ensure_owner(session, owner_id)
    now = utc_now()
    record = SourceRecord(
        id=record_id or new_uuid(),
        owner_id=owner_id,
        source_type="WEB",
        source_connection_id=None,
        platform_message_id=None,
        platform_event_id=None,
        record_kind=kind,
        memory_category="DAILY_NOTE" if kind == "MEMORY" else None,
        privacy_level=privacy,
        current_text=text,
        content_hash="a" * 64,
        content_version=1,
        version=1,
        received_at=now,
        record_date=now.date().isoformat(),
        record_timezone="Asia/Shanghai",
        event_time_precision="UNKNOWN",
        event_time_value=None,
        event_time_text=None,
        event_time_status="NONE",
        deleted_at=now if deleted else None,
        delete_scope_id=None,
        created_at=now,
        updated_at=now,
    )
    session.add(record)
    session.flush()
    return record


def create_test_policy(
    session: Session,
    owner_id: str,
    *,
    max_records_per_batch: int = 20,
    max_calls_per_batch: int = 20,
    max_total_calls: int = 100,
    max_output_tokens_per_batch: int = 2000,
    max_total_output_tokens: int = 20000,
    output_tokens_per_call: int = 10,
):
    from app.budget.service import BudgetService

    ensure_owner(session, owner_id)
    return BudgetService(session).create_test_policy(
        owner_id,
        max_records_per_batch=max_records_per_batch,
        max_calls_per_batch=max_calls_per_batch,
        max_total_calls=max_total_calls,
        max_output_tokens_per_batch=max_output_tokens_per_batch,
        max_total_output_tokens=max_total_output_tokens,
        output_tokens_per_call=output_tokens_per_call,
        expires_at=utc_now() + timedelta(days=1),
    )
