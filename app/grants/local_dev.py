"""本地开发环境的真实模型逐批外发授权。

仅在 APP_ENV=dev、MODEL_RUNTIME_MODE=real（且已显式设置
MEMORY_AGENT_EXPLICIT_REAL_CALLS=true）时由整理卡片内联确认流程调用：
为当前这一条普通记忆记录创建或复用一条受限的外发审批（单条记录、
单次调用、短时有效），并把预算策略限制在少量调用内。
staging / prod / test 永远不会进入这里。
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_OUTPUT_TOKENS_PER_CALL
from app.budget.models import BudgetPolicy
from app.budget.service import BudgetError, BudgetService
from app.capture.models import SourceRecord
from app.db.base import utc_now
from app.grants.external_policy import ExternalApprovalError, ExternalApprovalService
from app.grants.models import (
    ExternalSendApproval,
    ExternalSendApprovalItem,
    ModelGrant,
)

LOCAL_APPROVAL_VIA = "OWNER_LOCAL_DEV"
LOCAL_POLICY_TOTAL_CALLS = 30
LOCAL_APPROVAL_HOURS = 2
LOCAL_POLICY_DAYS = 7
LOCAL_ACTIONS = {"FACT_EXTRACT", "STYLE_REWRITE"}


class LocalDevApprovalError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class LocalDevExternalApprovalService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def ensure_for_inline_preview(
        self,
        owner_id: str,
        *,
        record: SourceRecord,
        action: str,
        provider: str,
        model: str,
        settings,
    ) -> ExternalSendApproval:
        if (
            getattr(settings, "app_env", None) != "dev"
            or getattr(settings, "model_runtime_mode", None) != "real"
            or provider != "bailian"
            or not getattr(settings, "model_calls_enabled", False)
        ):
            raise LocalDevApprovalError("LOCAL_REAL_CALLS_DISABLED")
        if action not in LOCAL_ACTIONS or not model:
            raise LocalDevApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")
        if (
            record.owner_id != owner_id
            or record.deleted_at is not None
            or record.privacy_level != "NORMAL"
            or record.record_kind != "MEMORY"
        ):
            raise LocalDevApprovalError("EXTERNAL_APPROVAL_SCOPE_INVALID")

        now = utc_now()
        policy = self._active_policy_or_create(owner_id, now)
        approval = self._find_reusable_or_expire(
            owner_id, policy, record, action, provider, model, now
        )
        if approval is not None:
            return approval
        expires_at = min(policy.expires_at, now + timedelta(hours=LOCAL_APPROVAL_HOURS))
        try:
            return ExternalApprovalService(self.session).create(
                owner_id,
                policy=policy,
                provider=provider,
                model=model,
                action=action,
                records=[record],
                max_calls=1,
                max_attempts=1,
                expires_at=expires_at,
                allow_style_rewrite=True,
                approved_via=LOCAL_APPROVAL_VIA,
            )
        except ExternalApprovalError as exc:
            raise LocalDevApprovalError(exc.code) from None

    def _active_policy_or_create(self, owner_id: str, now) -> BudgetPolicy:
        policies = list(self.session.scalars(select(BudgetPolicy).where(
            BudgetPolicy.owner_id == owner_id,
            BudgetPolicy.is_active.is_(True),
            BudgetPolicy.is_test_only.is_(False),
            BudgetPolicy.name == "V02_APPROVED_SYNTHETIC_EXTERNAL",
            BudgetPolicy.expires_at > now,
        )).all())
        if len(policies) > 1:
            raise LocalDevApprovalError("BUDGET_POLICY_REQUIRED")
        if policies:
            return policies[0]
        try:
            return BudgetService(self.session).create_external_synthetic_policy(
                owner_id,
                max_total_calls=LOCAL_POLICY_TOTAL_CALLS,
                max_total_output_tokens=LOCAL_POLICY_TOTAL_CALLS
                * Q07_OUTPUT_TOKENS_PER_CALL,
                expires_at=now + timedelta(days=LOCAL_POLICY_DAYS),
            )
        except BudgetError as exc:
            raise LocalDevApprovalError(exc.code) from None

    def _find_reusable_or_expire(
        self, owner_id: str, policy: BudgetPolicy, record: SourceRecord,
        action: str, provider: str, model: str, now,
    ) -> ExternalSendApproval | None:
        approvals = list(self.session.scalars(select(ExternalSendApproval).where(
            ExternalSendApproval.owner_id == owner_id,
            ExternalSendApproval.policy_id == policy.id,
            ExternalSendApproval.provider == provider,
            ExternalSendApproval.model == model,
            ExternalSendApproval.action == action,
            ExternalSendApproval.status == "ACTIVE",
            ExternalSendApproval.expires_at > now,
        )).all())
        for approval in approvals:
            items = list(self.session.scalars(select(ExternalSendApprovalItem).where(
                ExternalSendApprovalItem.approval_id == approval.id
            )).all())
            if len(items) != 1 or items[0].source_record_id != record.id:
                continue
            if approval.approved_via != LOCAL_APPROVAL_VIA:
                # 不擅自改写 CLI 审批；交给原有授权校验决定是否可用。
                if items[0].content_hash != record.content_hash:
                    raise LocalDevApprovalError("EXTERNAL_APPROVAL_MISMATCH")
                used = self._used_calls(approval.id)
                if used + 1 > approval.max_calls:
                    raise LocalDevApprovalError("EXTERNAL_APPROVAL_BUDGET_BLOCKED")
                return approval
            if items[0].content_hash == record.content_hash:
                used = self._used_calls(approval.id)
                if used + 1 <= approval.max_calls:
                    return approval
            # 本地单次审批已用尽或正文已变化：置为过期保留审计记录，再创建新审批。
            approval.expires_at = now
            self.session.flush()
        return None

    def _used_calls(self, approval_id: str) -> int:
        return int(self.session.scalar(
            select(func.coalesce(func.sum(ModelGrant.record_count), 0)).where(
                ModelGrant.external_approval_id == approval_id,
                ModelGrant.status.in_(["CONFIRMED", "CONSUMED"]),
            )
        ) or 0)
