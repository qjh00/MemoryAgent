from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.budget.models import BudgetPolicy
from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.grants.models import ExternalSendApproval, ExternalSendApprovalItem, ModelGrant


class ExternalApprovalError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ExternalApprovalService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        owner_id: str,
        *,
        policy: BudgetPolicy,
        provider: str,
        model: str,
        action: str,
        records: list[SourceRecord],
        max_calls: int,
        max_attempts: int,
        expires_at: datetime,
        allow_style_rewrite: bool = False,
        approved_via: str = "OWNER_CLI",
    ) -> ExternalSendApproval:
        if policy.owner_id != owner_id or policy.is_test_only is not False:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_POLICY_INVALID")
        allowed_actions = {"FACT_EXTRACT"}
        if allow_style_rewrite:
            allowed_actions.add("STYLE_REWRITE")
        if provider != "bailian" or not model or action not in allowed_actions:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        if max_calls < 1 or max_attempts != 1 or expires_at <= utc_now():
            raise ExternalApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        if not records or len(records) != len({record.id for record in records}):
            raise ExternalApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        if any(
            record.owner_id != owner_id
            or record.deleted_at is not None
            or record.privacy_level != "NORMAL"
            or record.record_kind != "MEMORY"
            for record in records
        ):
            raise ExternalApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        approval = ExternalSendApproval(
            id=new_uuid(),
            owner_id=owner_id,
            policy_id=policy.id,
            provider=provider,
            model=model,
            action=action,
            status="ACTIVE",
            max_calls=max_calls,
            max_attempts=max_attempts,
            expires_at=expires_at,
            approved_via=approved_via,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self.session.add(approval)
        self.session.flush()
        for record in records:
            self.session.add(ExternalSendApprovalItem(
                id=new_uuid(),
                approval_id=approval.id,
                source_record_id=record.id,
                content_hash=record.content_hash,
                created_at=utc_now(),
            ))
        self.session.flush()
        return approval

    def resolve_for_preview(
        self,
        owner_id: str,
        *,
        policy: BudgetPolicy,
        provider: str,
        model: str,
        action: str,
        records: list[SourceRecord],
    ) -> ExternalSendApproval:
        if provider == "fake":
            raise ExternalApprovalError("EXTERNAL_APPROVAL_NOT_APPLICABLE")
        if provider != "bailian":
            raise ExternalApprovalError("EXTERNAL_APPROVAL_REQUIRED")
        record_ids = sorted(record.id for record in records)
        candidates = list(self.session.scalars(
            select(ExternalSendApproval).where(
                ExternalSendApproval.owner_id == owner_id,
                ExternalSendApproval.policy_id == policy.id,
                ExternalSendApproval.provider == provider,
                ExternalSendApproval.model == model,
                ExternalSendApproval.action == action,
                ExternalSendApproval.status == "ACTIVE",
                ExternalSendApproval.expires_at > utc_now(),
            )
        ).all())
        matches: list[ExternalSendApproval] = []
        if not candidates:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_REQUIRED")
        for approval in candidates:
            items = list(self.session.scalars(
                select(ExternalSendApprovalItem).where(
                    ExternalSendApprovalItem.approval_id == approval.id
                )
            ).all())
            if sorted(item.source_record_id for item in items) != record_ids:
                continue
            if any(item.content_hash != record.content_hash for item, record in zip(
                sorted(items, key=lambda item: item.source_record_id),
                sorted(records, key=lambda record: record.id),
                strict=True,
            )):
                raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")
            used = self.session.scalar(
                select(func.coalesce(func.sum(ModelGrant.record_count), 0)).where(
                    ModelGrant.external_approval_id == approval.id,
                    ModelGrant.status.in_(["CONFIRMED", "CONSUMED"]),
                )
            ) or 0
            if used + len(records) > approval.max_calls:
                raise ExternalApprovalError("EXTERNAL_APPROVAL_BUDGET_BLOCKED")
            matches.append(approval)
        if not matches:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")
        if len(matches) != 1:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_AMBIGUOUS")
        return matches[0]

    def assert_grant_current(
        self,
        grant: ModelGrant,
        records: list[SourceRecord],
        *,
        include_current: bool = False,
        policy: BudgetPolicy | None = None,
        require_unique: bool = False,
        max_attempts: int | None = None,
    ) -> None:
        if grant.provider == "fake":
            if grant.external_approval_id is not None:
                raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")
            return
        if grant.external_approval_id is None:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_REQUIRED")
        approval = self.session.get(ExternalSendApproval, grant.external_approval_id)
        expected_policy_id = policy.id if policy is not None else grant.budget_policy_id
        if (
            approval is None
            or approval.owner_id != grant.owner_id
            or expected_policy_id is None
            or approval.policy_id != expected_policy_id
            or approval.status != "ACTIVE"
            or approval.expires_at <= utc_now()
            or approval.provider != grant.provider
            or approval.model != grant.model
            or approval.action != grant.action
        ):
            raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")
        if max_attempts is not None and max_attempts > approval.max_attempts:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        items = list(self.session.scalars(
            select(ExternalSendApprovalItem).where(
                ExternalSendApprovalItem.approval_id == approval.id
            )
        ).all())
        expected = {item.source_record_id: item.content_hash for item in items}
        actual = {record.id: record.content_hash for record in records}
        if expected != actual:
            raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")

        if require_unique:
            candidates = list(self.session.scalars(
                select(ExternalSendApproval).where(
                    ExternalSendApproval.owner_id == grant.owner_id,
                    ExternalSendApproval.policy_id == expected_policy_id,
                    ExternalSendApproval.provider == grant.provider,
                    ExternalSendApproval.model == grant.model,
                    ExternalSendApproval.action == grant.action,
                    ExternalSendApproval.status == "ACTIVE",
                    ExternalSendApproval.expires_at > utc_now(),
                )
            ).all())
            exact_ids: list[str] = []
            for candidate in candidates:
                candidate_items = list(self.session.scalars(
                    select(ExternalSendApprovalItem).where(
                        ExternalSendApprovalItem.approval_id == candidate.id
                    )
                ).all())
                candidate_hashes = {
                    item.source_record_id: item.content_hash
                    for item in candidate_items
                }
                if set(candidate_hashes) != set(actual):
                    continue
                if candidate_hashes != actual:
                    raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")
                exact_ids.append(candidate.id)
            if len(exact_ids) > 1:
                raise ExternalApprovalError("EXTERNAL_APPROVAL_AMBIGUOUS")
            if exact_ids != [approval.id]:
                raise ExternalApprovalError("EXTERNAL_APPROVAL_MISMATCH")

        if grant.status in {"PREVIEW", "CONFIRMED", "CONSUMED"}:
            other_used = self.session.scalar(
                select(func.coalesce(func.sum(ModelGrant.record_count), 0)).where(
                    ModelGrant.external_approval_id == approval.id,
                    ModelGrant.id != grant.id,
                    ModelGrant.status.in_(["CONFIRMED", "CONSUMED"]),
                )
            ) or 0
            current_count = grant.record_count if include_current else 0
            if other_used + current_count > approval.max_calls:
                raise ExternalApprovalError("EXTERNAL_APPROVAL_BUDGET_BLOCKED")
