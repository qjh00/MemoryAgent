from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.analysis_limits import (
    Q07_MAX_CALLS_PER_BATCH,
    Q07_MAX_OUTPUT_TOKENS_PER_BATCH,
    Q07_MAX_RECORDS_PER_BATCH,
    Q07_OUTPUT_TOKENS_PER_CALL,
    Q07_POLICY_NAME,
)
from app.budget.models import BudgetPolicy, BudgetUsage
from app.db.base import new_uuid, utc_now


class BudgetError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class BudgetService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_test_policy(
        self,
        owner_id: str,
        *,
        max_records_per_batch: int = 20,
        max_calls_per_batch: int = 20,
        max_total_calls: int = 100,
        max_output_tokens_per_batch: int = 2000,
        max_total_output_tokens: int = 20000,
        output_tokens_per_call: int = 10,
        expires_at: datetime | None = None,
    ) -> BudgetPolicy:
        now = utc_now()
        policy = BudgetPolicy(
            id=new_uuid(),
            owner_id=owner_id,
            name="SYNTHETIC_TEST_ONLY",
            is_active=True,
            is_test_only=True,
            max_records_per_batch=max_records_per_batch,
            max_calls_per_batch=max_calls_per_batch,
            max_total_calls=max_total_calls,
            max_output_tokens_per_batch=max_output_tokens_per_batch,
            max_total_output_tokens=max_total_output_tokens,
            output_tokens_per_call=output_tokens_per_call,
            currency=None,
            cost_limit=None,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        usage = BudgetUsage(
            id=new_uuid(),
            policy_id=policy.id,
            reserved_calls=0,
            consumed_calls=0,
            reserved_output_tokens=0,
            consumed_output_tokens=0,
            created_at=now,
            updated_at=now,
        )
        policy.usage = usage
        self.session.add(policy)
        self.session.flush()
        return policy

    def create_q07_policy(
        self,
        owner_id: str,
        *,
        max_total_calls: int,
        max_total_output_tokens: int,
        expires_at: datetime | None = None,
        is_test_only: bool = True,
    ) -> BudgetPolicy:
        """创建 Q07 单批上限；累计总额由评测/使用审批显式给出。

        当前只允许创建测试政策；真实外发执行审批完成后才能引入正式政策，
        避免把“参数批准”误当成“允许真实外发”。
        """
        if is_test_only is not True:
            raise BudgetError("FORMAL_BUDGET_EXECUTION_APPROVAL_REQUIRED")
        if max_total_calls < 0 or max_total_output_tokens < 0:
            raise ValueError("total budget limits must be non-negative")
        now = utc_now()
        policy = BudgetPolicy(
            id=new_uuid(),
            owner_id=owner_id,
            name=Q07_POLICY_NAME,
            is_active=True,
            is_test_only=is_test_only,
            max_records_per_batch=Q07_MAX_RECORDS_PER_BATCH,
            max_calls_per_batch=Q07_MAX_CALLS_PER_BATCH,
            max_total_calls=max_total_calls,
            max_output_tokens_per_batch=Q07_MAX_OUTPUT_TOKENS_PER_BATCH,
            max_total_output_tokens=max_total_output_tokens,
            output_tokens_per_call=Q07_OUTPUT_TOKENS_PER_CALL,
            currency=None,
            cost_limit=None,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        policy.usage = BudgetUsage(
            id=new_uuid(),
            policy_id=policy.id,
            reserved_calls=0,
            consumed_calls=0,
            reserved_output_tokens=0,
            consumed_output_tokens=0,
            created_at=now,
            updated_at=now,
        )
        self.session.add(policy)
        self.session.flush()
        return policy

    def create_external_synthetic_policy(
        self,
        owner_id: str,
        *,
        max_total_calls: int,
        max_total_output_tokens: int,
        expires_at: datetime,
    ) -> BudgetPolicy:
        """Create a formal policy only through the explicit local approval flow."""
        if max_total_calls < 1 or max_total_output_tokens < Q07_OUTPUT_TOKENS_PER_CALL:
            raise BudgetError("BUDGET_BLOCKED")
        now = utc_now()
        policy = BudgetPolicy(
            id=new_uuid(),
            owner_id=owner_id,
            name="V02_APPROVED_SYNTHETIC_EXTERNAL",
            is_active=True,
            is_test_only=False,
            max_records_per_batch=1,
            max_calls_per_batch=1,
            max_total_calls=max_total_calls,
            max_output_tokens_per_batch=Q07_OUTPUT_TOKENS_PER_CALL,
            max_total_output_tokens=max_total_output_tokens,
            output_tokens_per_call=Q07_OUTPUT_TOKENS_PER_CALL,
            currency=None,
            cost_limit=None,
            expires_at=expires_at,
            created_at=now,
            updated_at=now,
        )
        policy.usage = BudgetUsage(
            id=new_uuid(),
            policy_id=policy.id,
            reserved_calls=0,
            consumed_calls=0,
            reserved_output_tokens=0,
            consumed_output_tokens=0,
            created_at=now,
            updated_at=now,
        )
        self.session.add(policy)
        self.session.flush()
        return policy

    def active_policy_for_identity(
        self, owner_id: str, *, provider: str, model: str
    ) -> BudgetPolicy:
        """Select fake test policy or the single approved real synthetic policy."""
        if provider == "fake":
            return self.active_policy(owner_id)
        if provider != "bailian" or not model:
            raise BudgetError("BUDGET_POLICY_REQUIRED")
        policies = list(self.session.scalars(
            select(BudgetPolicy).where(
                BudgetPolicy.owner_id == owner_id,
                BudgetPolicy.is_active.is_(True),
                BudgetPolicy.is_test_only.is_(False),
                BudgetPolicy.name == "V02_APPROVED_SYNTHETIC_EXTERNAL",
                BudgetPolicy.expires_at > utc_now(),
            )
        ).all())
        if len(policies) != 1:
            raise BudgetError("BUDGET_POLICY_REQUIRED")
        policy = policies[0]
        if policy.expires_at is None or policy.expires_at <= utc_now():
            raise BudgetError("BUDGET_BLOCKED")
        if policy.usage is None:
            raise BudgetError("BUDGET_BLOCKED")
        return policy

    def active_policy(self, owner_id: str) -> BudgetPolicy:
        policy = self.session.scalar(
            select(BudgetPolicy)
            .where(
                BudgetPolicy.owner_id == owner_id,
                BudgetPolicy.is_active.is_(True),
                BudgetPolicy.is_test_only.is_(True),
            )
            .order_by(BudgetPolicy.created_at.desc())
            .limit(1)
        )
        if policy is None or not policy.is_test_only:
            # Q07 单批参数已批准，但真实外发仍需供应商/样本/费用执行审批；
            # 因此当前只接受显式合成测试政策，不隐式启用正式政策。
            raise BudgetError("BUDGET_POLICY_REQUIRED")
        if policy.expires_at is not None and policy.expires_at <= utc_now():
            raise BudgetError("BUDGET_BLOCKED")
        if policy.usage is None:
            raise BudgetError("BUDGET_BLOCKED")
        return policy

    def reserve(self, policy: BudgetPolicy, *, calls: int, output_tokens: int) -> None:
        if calls < 1 or output_tokens < 0:
            raise BudgetError("BUDGET_BLOCKED")
        usage = policy.usage
        assert usage is not None
        result = self.session.execute(
            update(BudgetUsage)
            .where(
                BudgetUsage.id == usage.id,
                BudgetUsage.reserved_calls + calls + BudgetUsage.consumed_calls
                <= policy.max_total_calls,
                BudgetUsage.reserved_output_tokens + output_tokens
                + BudgetUsage.consumed_output_tokens
                <= policy.max_total_output_tokens,
            )
            .values(
                reserved_calls=BudgetUsage.reserved_calls + calls,
                reserved_output_tokens=BudgetUsage.reserved_output_tokens + output_tokens,
                updated_at=utc_now(),
            )
        )
        if result.rowcount != 1:
            raise BudgetError("BUDGET_BLOCKED")
        self.session.expire(usage)
        self.session.flush()

    def consume_reserved(
        self,
        policy: BudgetPolicy,
        usage: BudgetUsage,
        *,
        calls: int,
        tokens: int,
        enforce_total: bool = False,
    ) -> None:
        """把已为某次实际尝试预留的额度转为消耗；不根据响应缺失编造 Token。

        Worker dispatch passes enforce_total=True so a concurrent spend cannot
        make this transition exceed policy totals after the preflight read.
        Grant confirmation keeps the original reservation-only behavior.
        """
        if calls < 1 or tokens < 0:
            raise BudgetError("BUDGET_BLOCKED")
        conditions = [
            BudgetUsage.id == usage.id,
            BudgetUsage.reserved_calls >= calls,
            BudgetUsage.reserved_output_tokens >= tokens,
        ]
        if enforce_total:
            # 本次 calls/tokens 已包含在 reserved 中，转换前后总占用不变。
            # 因此原子条件检查 consumed+reserved，而不是再把本次量加一遍；
            # 即使调用方的 Python 预检已陈旧，其他结算造成的超额也会阻止派发。
            conditions.extend([
                BudgetUsage.consumed_calls + BudgetUsage.reserved_calls
                <= policy.max_total_calls,
                BudgetUsage.consumed_output_tokens + BudgetUsage.reserved_output_tokens
                <= policy.max_total_output_tokens,
                BudgetUsage.consumed_calls + calls <= policy.max_total_calls,
                BudgetUsage.consumed_output_tokens + tokens <= policy.max_total_output_tokens,
            ])
        result = self.session.execute(
            update(BudgetUsage)
            .where(*conditions)
            .values(
                reserved_calls=BudgetUsage.reserved_calls - calls,
                consumed_calls=BudgetUsage.consumed_calls + calls,
                reserved_output_tokens=BudgetUsage.reserved_output_tokens - tokens,
                consumed_output_tokens=BudgetUsage.consumed_output_tokens + tokens,
                updated_at=utc_now(),
            )
        )
        if result.rowcount != 1:
            raise BudgetError("BUDGET_BLOCKED")
        self.session.expire(usage)
        self.session.flush()

    def assert_can_start_attempt(
        self, policy: BudgetPolicy, *, additional_calls: int, output_tokens: int
    ) -> None:
        """Check total current consumption before any new external request.

        The first attempt's call/output reservation is already held by its grant,
        so callers pass zero additional reservation for that transition. Retries
        pass one call and E because they need a new reservation.
        """
        if additional_calls < 0 or output_tokens < 0:
            raise BudgetError("BUDGET_BLOCKED")
        usage = policy.usage
        assert usage is not None
        if (
            usage.consumed_calls + usage.reserved_calls + additional_calls
            > policy.max_total_calls
            or usage.consumed_output_tokens + usage.reserved_output_tokens + output_tokens
            > policy.max_total_output_tokens
        ):
            raise BudgetError("BUDGET_BLOCKED")

    def settle_model_call(self, call, *, not_sent: bool = False) -> str:
        """Apply exactly one output adjustment for a new model attempt.

        Legacy rows are deliberately excluded from recalculation. The caller's
        transaction commits both the CAS transition and budget mutation together.
        """
        from app.jobs.models import AnalysisJob
        from app.grants.models import ModelGrant
        from app.jobs.models import ModelCall

        if call.settlement_status in {"ACTUAL", "UNSENT_REFUNDED", "LEGACY"}:
            return call.settlement_status
        if call.settlement_status == "ESTIMATED_USAGE_MISSING":
            if call.output_tokens is None and not not_sent:
                return call.settlement_status
        elif call.settlement_status != "PENDING" or call.reserved_output_tokens is None:
            raise BudgetError("SETTLEMENT_STATE_INVALID")
        if call.reserved_output_tokens is None:
            raise BudgetError("SETTLEMENT_STATE_INVALID")
        if not_sent and call.output_tokens is not None:
            # 已有真实 usage 与“确定未发送”矛盾，不能既记实际消耗又全额退款。
            raise BudgetError("SETTLEMENT_STATE_INVALID")
        grant_id = self.session.scalar(
            select(AnalysisJob.grant_id).where(AnalysisJob.id == call.job_id)
        )
        policy_id = self.session.scalar(
            select(ModelGrant.budget_policy_id).where(ModelGrant.id == grant_id)
        )
        policy = self.session.get(BudgetPolicy, policy_id) if policy_id else None
        if policy is None or policy.usage is None:
            raise BudgetError("BUDGET_POLICY_REQUIRED")
        reserved = call.reserved_output_tokens
        if not_sent:
            result = self.session.execute(
                update(BudgetUsage)
                .where(
                    BudgetUsage.id == policy.usage.id,
                    BudgetUsage.consumed_calls >= 1,
                    BudgetUsage.consumed_output_tokens >= reserved,
                )
                .values(
                    consumed_calls=BudgetUsage.consumed_calls - 1,
                    consumed_output_tokens=BudgetUsage.consumed_output_tokens - reserved,
                    updated_at=utc_now(),
                )
            )
            if result.rowcount != 1:
                raise BudgetError("BUDGET_RELEASE_INVALID")
            status = "UNSENT_REFUNDED"
        else:
            actual = call.output_tokens
            if actual is None:
                status = "ESTIMATED_USAGE_MISSING"
                delta = 0
            else:
                if actual < 0:
                    raise BudgetError("SETTLEMENT_USAGE_INVALID")
                status = "ACTUAL"
                # 估算时已保留 E；后补可靠 usage 只能再调整一次 A-E。
                delta = actual - reserved
            values = {"updated_at": utc_now()}
            if delta < 0:
                refund = -delta
                result = self.session.execute(
                    update(BudgetUsage)
                    .where(
                        BudgetUsage.id == policy.usage.id,
                        BudgetUsage.consumed_output_tokens >= refund,
                    )
                    .values(
                        consumed_output_tokens=BudgetUsage.consumed_output_tokens - refund,
                        **values,
                    )
                )
            elif delta > 0:
                result = self.session.execute(
                    update(BudgetUsage)
                    .where(BudgetUsage.id == policy.usage.id)
                    .values(
                        consumed_output_tokens=BudgetUsage.consumed_output_tokens + delta,
                        **values,
                    )
                )
            else:
                result = self.session.execute(
                    update(BudgetUsage)
                    .where(BudgetUsage.id == policy.usage.id)
                    .values(**values)
                )
            if result.rowcount != 1:
                raise BudgetError("SETTLEMENT_FAILED")
        claimed = self.session.execute(
            update(ModelCall)
            .where(
                ModelCall.id == call.id,
                ModelCall.settlement_status == call.settlement_status,
                ModelCall.settlement_version == call.settlement_version,
            )
            .values(
                settlement_status=status,
                settled_at=utc_now(),
                settlement_version=ModelCall.settlement_version + 1,
            )
        )
        if claimed.rowcount != 1:
            raise BudgetError("SETTLEMENT_CONFLICT")
        self.session.expire(policy.usage)
        self.session.flush()
        self.session.refresh(call)
        return status

    def policy_usage_summary(self, policy_id: str) -> dict[str, int | bool | None]:
        """Aggregate usage by job->grant->policy; never turns missing input into zero."""
        from app.jobs.models import AnalysisJob, ModelCall
        from app.grants.models import ModelGrant

        row = self.session.execute(
            select(
                BudgetUsage.reserved_calls,
                BudgetUsage.consumed_calls,
                BudgetUsage.reserved_output_tokens,
                BudgetUsage.consumed_output_tokens,
                BudgetPolicy.max_total_calls,
                BudgetPolicy.max_total_output_tokens,
            )
            .join(BudgetPolicy, BudgetPolicy.id == BudgetUsage.policy_id)
            .where(BudgetUsage.policy_id == policy_id)
        ).one_or_none()
        if row is None:
            raise BudgetError("BUDGET_POLICY_REQUIRED")
        known_input = self.session.scalar(
            select(func.coalesce(func.sum(ModelCall.input_tokens), 0))
            .join(AnalysisJob, AnalysisJob.id == ModelCall.job_id)
            .join(ModelGrant, ModelGrant.id == AnalysisJob.grant_id)
            .where(
                ModelGrant.budget_policy_id == policy_id,
                ModelCall.input_tokens.is_not(None),
            )
        ) or 0
        input_missing = self.session.scalar(
            select(func.count())
            .select_from(ModelCall)
            .join(AnalysisJob, AnalysisJob.id == ModelCall.job_id)
            .join(ModelGrant, ModelGrant.id == AnalysisJob.grant_id)
            .where(
                ModelGrant.budget_policy_id == policy_id,
                ModelCall.input_tokens.is_(None),
                ModelCall.status.in_(["SUCCEEDED", "FAILED", "UNKNOWN"]),
            )
        ) or 0
        estimated = self.session.scalar(
            select(func.count())
            .select_from(ModelCall)
            .join(AnalysisJob, AnalysisJob.id == ModelCall.job_id)
            .join(ModelGrant, ModelGrant.id == AnalysisJob.grant_id)
            .where(
                ModelGrant.budget_policy_id == policy_id,
                ModelCall.settlement_status == "ESTIMATED_USAGE_MISSING",
            )
        ) or 0
        over = (
            row.consumed_calls > row.max_total_calls
            or row.consumed_output_tokens > row.max_total_output_tokens
        )
        return {
            "reserved_calls": row.reserved_calls,
            "consumed_calls": row.consumed_calls,
            "reserved_output_tokens": row.reserved_output_tokens,
            "consumed_output_tokens": row.consumed_output_tokens,
            "known_input_tokens": int(known_input),
            "input_missing_calls": int(input_missing),
            "estimated_or_unknown_output_calls": int(estimated),
            "over_limit": over,
        }

    def refund_unsent(
        self, policy: BudgetPolicy, usage: BudgetUsage, *, calls: int, tokens: int
    ) -> None:
        """撤销已从预留转为技术消耗、但确定未发出的一次尝试。"""
        if calls < 1 or tokens < 0:
            raise BudgetError("BUDGET_BLOCKED")
        result = self.session.execute(
            update(BudgetUsage)
            .where(
                BudgetUsage.id == usage.id,
                BudgetUsage.consumed_calls >= calls,
                BudgetUsage.consumed_output_tokens >= tokens,
            )
            .values(
                consumed_calls=BudgetUsage.consumed_calls - calls,
                consumed_output_tokens=BudgetUsage.consumed_output_tokens - tokens,
                updated_at=utc_now(),
            )
        )
        if result.rowcount != 1:
            raise BudgetError("BUDGET_RELEASE_INVALID")
        self.session.expire(usage)
        self.session.flush()

    def release(self, policy: BudgetPolicy, usage: BudgetUsage, *, calls: int, tokens: int) -> None:
        result = self.session.execute(
            update(BudgetUsage)
            .where(
                BudgetUsage.id == usage.id,
                BudgetUsage.reserved_calls >= calls,
                BudgetUsage.reserved_output_tokens >= tokens,
            )
            .values(
                reserved_calls=BudgetUsage.reserved_calls - calls,
                reserved_output_tokens=BudgetUsage.reserved_output_tokens - tokens,
                updated_at=utc_now(),
            )
        )
        if result.rowcount != 1:
            raise BudgetError("BUDGET_RELEASE_INVALID")
