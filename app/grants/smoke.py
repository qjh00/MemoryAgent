from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_OUTPUT_TOKENS_PER_CALL
from app.budget.models import BudgetPolicy
from app.budget.service import BudgetService
from app.capture.models import SourceRecord
from app.capture.service import CaptureService
from app.db.base import utc_now
from app.grants.external_policy import ExternalApprovalService
from app.grants.models import ExternalSendApproval

WEB_SMOKE_RECORD_KEY = "WEB-SMOKE-01"
WEB_SMOKE_TEXT = (
    "演示记录（非真实个人数据）：2026年12月14日，小林在合成城市整理了一本关于记忆的书。"
)
WEB_SMOKE_CONTENT_HASH = hashlib.sha256(WEB_SMOKE_TEXT.encode("utf-8")).hexdigest()
WEB_SMOKE_APPROVAL_PHRASE = "APPROVE-WEB-SMOKE-01-ONE-SYNTHETIC-RECORD"
WEB_SMOKE_MODEL = "qwen3.8-flash"
WEB_SMOKE_MAX_OUTPUT_TOKENS = 2000


class SmokeCommandError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _validate_demo_path(database_path: Path) -> None:
    if "demo" not in database_path.resolve().stem.lower():
        raise SmokeCommandError("DEMO_DB_REQUIRED")


def create_smoke_demo_record(
    session: Session,
    *,
    owner_id: str,
    database_path: Path = Path("data/demo/v02-smoke-demo.sqlite3"),
) -> SourceRecord:
    """Create the one allowed record in an otherwise empty isolated database."""
    _validate_demo_path(database_path)
    existing_records = list(session.scalars(
        select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
        )
    ).all())
    matching = [record for record in existing_records if record.current_text == WEB_SMOKE_TEXT]
    if len(existing_records) != len(matching) or len(matching) > 1:
        raise SmokeCommandError("SMOKE_DB_NOT_ISOLATED")
    if matching:
        record = matching[0]
    else:
        record = CaptureService(session).create_text_record(
            owner_id=owner_id,
            text=WEB_SMOKE_TEXT,
            form_key=WEB_SMOKE_RECORD_KEY,
            record_kind="MEMORY",
            privacy_level="NORMAL",
        )
    if (
        record.record_kind != "MEMORY"
        or record.privacy_level != "NORMAL"
        or record.content_hash != WEB_SMOKE_CONTENT_HASH
        or record.deleted_at is not None
    ):
        raise SmokeCommandError("SMOKE_RECORD_MISMATCH")
    session.flush()
    return record


def approve_synthetic_smoke(
    session: Session,
    *,
    owner_id: str,
    database_path: Path,
    phrase: str,
    provider: str,
    model: str,
    max_calls: int,
    max_output_tokens: int,
) -> ExternalSendApproval:
    """Explicit owner approval; no arbitrary IDs, all-records mode or body logging."""
    _validate_demo_path(database_path)
    if phrase != WEB_SMOKE_APPROVAL_PHRASE:
        raise SmokeCommandError("APPROVAL_PHRASE_MISMATCH")
    if (
        max_calls != 1
        or max_output_tokens != WEB_SMOKE_MAX_OUTPUT_TOKENS
        or Q07_OUTPUT_TOKENS_PER_CALL > WEB_SMOKE_MAX_OUTPUT_TOKENS
    ):
        raise SmokeCommandError("APPROVAL_LIMIT_INVALID")
    if provider != "bailian" or model != WEB_SMOKE_MODEL:
        raise SmokeCommandError("MODEL_MISMATCH")

    records = list(session.scalars(
        select(SourceRecord).where(
            SourceRecord.owner_id == owner_id,
            SourceRecord.deleted_at.is_(None),
        )
    ).all())
    if len(records) != 1 or records[0].content_hash != WEB_SMOKE_CONTENT_HASH:
        raise SmokeCommandError("SMOKE_RECORD_REQUIRED")
    record = records[0]
    if (
        record.current_text != WEB_SMOKE_TEXT
        or record.record_kind != "MEMORY"
        or record.privacy_level != "NORMAL"
    ):
        raise SmokeCommandError("SMOKE_RECORD_MISMATCH")

    existing = session.scalar(
        select(ExternalSendApproval).where(
            ExternalSendApproval.owner_id == owner_id,
            ExternalSendApproval.provider == provider,
            ExternalSendApproval.model == model,
            ExternalSendApproval.action == "FACT_EXTRACT",
            ExternalSendApproval.status == "ACTIVE",
            ExternalSendApproval.expires_at > utc_now(),
        )
    )
    if existing is not None:
        from app.grants.external_policy import ExternalApprovalError

        try:
            ExternalApprovalService(session).assert_grant_current(
                _ApprovalView(existing, owner_id), records  # type: ignore[arg-type]
            )
        except ExternalApprovalError as exc:
            raise SmokeCommandError("EXISTING_APPROVAL_MISMATCH") from exc
        if (
            existing.max_calls != 1
            or existing.max_attempts != 1
            or session.get(BudgetPolicy, existing.policy_id).max_total_output_tokens
            != max_output_tokens
        ):
            raise SmokeCommandError("EXISTING_APPROVAL_MISMATCH")
        return existing

    now = utc_now()
    expires_at = now + timedelta(minutes=15)
    policy = BudgetService(session).create_external_synthetic_policy(
        owner_id,
        max_total_calls=max_calls,
        max_total_output_tokens=max_output_tokens,
        expires_at=expires_at,
    )
    return ExternalApprovalService(session).create(
        owner_id,
        policy=policy,
        provider=provider,
        model=model,
        action="FACT_EXTRACT",
        records=[record],
        max_calls=max_calls,
        max_attempts=1,
        expires_at=expires_at,
    )


class _ApprovalView:
    """Minimal grant-shaped object for rechecking an existing approval."""

    def __init__(self, approval: ExternalSendApproval, owner_id: str) -> None:
        self.id = f"smoke-approval-check-{approval.id}"
        self.status = "CONFIRMED"
        self.record_count = 1
        self.external_approval_id = approval.id
        self.owner_id = owner_id
        self.budget_policy_id = approval.policy_id
        self.provider = approval.provider
        self.model = approval.model
        self.action = approval.action
