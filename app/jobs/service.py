from __future__ import annotations

import hashlib
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.analysis_limits import Q07_MAX_ATTEMPTS
from app.db.base import new_uuid, utc_now
from app.grants.models import ModelGrant
from app.grants.service import GrantError, GrantService
from app.idempotency.service import IdempotencyKeyReusedError, IdempotencyService
from app.jobs.models import AnalysisItem, AnalysisJob, NotificationOutbox

TERMINAL_STATUSES = {
    "SUCCEEDED", "PARTIAL_SUCCESS", "FAILED_FINAL", "UNKNOWN_OUTCOME",
    "CANCELLED", "BUDGET_BLOCKED", "SECURITY_BLOCKED",
}


class JobError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class JobService:
    def __init__(self, session: Session, *, clock=utc_now) -> None:
        self.session = session
        self.clock = clock

    def get_for_owner(self, owner_id: str, job_id: str) -> AnalysisJob:
        job = self.session.scalar(
            select(AnalysisJob)
            .where(AnalysisJob.id == job_id, AnalysisJob.owner_id == owner_id)
            .options(selectinload(AnalysisJob.items))
        )
        if job is None:
            raise JobError("JOB_NOT_FOUND")
        return job

    def create(
        self,
        owner_id: str,
        grant_id: str,
        *,
        max_attempts: int,
        idempotency_key: str,
        trace_id: str = "system",
    ) -> AnalysisJob:
        # Q07 于 2026-12-14 批准：含首次调用在内最多两次尝试。
        if (
            isinstance(max_attempts, bool)
            or not isinstance(max_attempts, int)
            or not 1 <= max_attempts <= Q07_MAX_ATTEMPTS
        ):
            raise JobError("JOB_INVALID_ATTEMPTS")
        if not (1 <= len(idempotency_key) <= 200):
            raise JobError("JOB_INVALID_IDEMPOTENCY_KEY")
        grant = self.session.scalar(
            select(ModelGrant).where(ModelGrant.id == grant_id, ModelGrant.owner_id == owner_id)
        )
        if grant is None:
            raise JobError("JOB_GRANT_NOT_FOUND")
        if grant.provider != "fake" and grant.external_approval_id is not None:
            from app.grants.external_policy import ExternalSendApproval

            approval = self.session.get(ExternalSendApproval, grant.external_approval_id)
            if approval is None or max_attempts > approval.max_attempts:
                raise JobError("JOB_INVALID_ATTEMPTS")
        request_hash = hashlib.sha256(
            f"analysis-job:{grant.id}:{max_attempts}:{grant.request_fingerprint}".encode()
        ).hexdigest()
        existing_key = self.session.scalar(
            select(AnalysisJob).where(
                AnalysisJob.owner_id == owner_id,
                AnalysisJob.idempotency_key == idempotency_key,
            )
        )
        if existing_key is not None:
            if existing_key.request_hash != request_hash or existing_key.grant_id != grant.id:
                raise JobError("JOB_IDEMPOTENCY_REUSED")
            return existing_key
        try:
            GrantService(self.session).assert_dispatch_allowed(
                owner_id, grant_id, max_attempts=max_attempts
            )
        except GrantError as exc:
            raise JobError(exc.code if exc.code == "GRANT_SCOPE_CHANGED" else "JOB_GRANT_NOT_READY") from None
        idem = IdempotencyService(self.session)
        try:
            reservation = idem.reserve(owner_id, idempotency_key, request_hash)
        except IdempotencyKeyReusedError:
            raise JobError("JOB_IDEMPOTENCY_REUSED") from None
        except Exception:
            raise JobError("JOB_STATE_INVALID") from None

        self.session.flush()
        existing = self.session.scalar(
            select(AnalysisJob).where(
                AnalysisJob.owner_id == owner_id,
                AnalysisJob.idempotency_key == idempotency_key,
            )
        )
        if not reservation.should_execute and existing is not None:
            return existing
        if grant.status != "CONFIRMED" or grant.budget_state != "RESERVED":
            raise JobError("JOB_GRANT_NOT_READY")
        duplicate = self.session.scalar(select(AnalysisJob).where(AnalysisJob.grant_id == grant.id))
        if duplicate is not None:
            raise JobError("JOB_ALREADY_EXISTS")

        now = self.clock()
        # SPEC-031: 任务创建时固定 Prompt 版本，优先从 registry 读 active，
        # action→prompt_id 映射；STYLE_REWRITE 额外根据 grant.options.style 选 Prompt
        prompt_id_for_action = {
            "FACT_EXTRACT": "memory.fact.extract",
            "KNOWLEDGE_ORGANIZE": "memory.knowledge.organize",
        }
        if grant.action == "STYLE_REWRITE":
            # R2-A: 风格→prompt_id 一一映射，不再共用 baimiao
            _STYLE_PROMPT_MAP = {
                "BAIMIAO": "memory.style.baimiao",
                "XINI": "memory.style.xini",
                "YOUMO": "memory.style.youmo",
                "SHIYI": "memory.style.shiyi",
                "JIANJIE": "memory.style.jianjie",
                "SHENCHEN": "memory.style.shenchen",
                "HANXU": "memory.style.hanxu",
                "WENROU": "memory.style.wenrou",
            }
            style = (grant.request_options_json or {}).get("style", "BAIMIAO")
            prompt_id = _STYLE_PROMPT_MAP.get(style, "memory.style.baimiao")
        else:
            prompt_id = prompt_id_for_action.get(grant.action, f"memory.{grant.action.lower()}")
        try:
            from app.prompts.registry import PromptRegistry
            registry = PromptRegistry()
            prompt_version = registry.get_active_version(prompt_id)
        except Exception:
            # 配置缺失时不阻断任务创建——handler 运行时会再校验，失败走 SECURITY_BLOCKED
            prompt_version = "v4" if grant.action == "KNOWLEDGE_ORGANIZE" else "v1"

        job = AnalysisJob(
            id=new_uuid(), owner_id=owner_id, grant_id=grant.id, action=grant.action,
            provider=grant.provider, model=grant.model, schema_version=grant.schema_version,
            prompt_version=prompt_version,
            request_options_json=grant.request_options_json,
            status="QUEUED", max_attempts=max_attempts, initial_reserved_calls=grant.record_count,
            idempotency_key=idempotency_key, request_hash=request_hash, trace_id=trace_id,
            available_at=now, created_at=now, updated_at=now,
        )
        self.session.add(job)
        for position, snapshot in enumerate(grant.input_snapshot_json):
            self.session.add(AnalysisItem(
                id=new_uuid(), job_id=job.id, source_record_id=snapshot["record_id"],
                position=position, input_content_version=snapshot["content_version"],
                input_content_hash=snapshot["content_hash"], status="QUEUED",
                created_at=now, updated_at=now,
            ))
        # 同一授权只能创建一个执行任务；CONSUMED 不影响本 job 后续 item/重试。
        GrantService(self.session).consume(owner_id, grant.id)
        idem.complete(owner_id, idempotency_key, request_hash, response_status=202,
                      response_body_ref=f"analysis/jobs/{job.id}")
        self.session.flush()
        return job

    def request_cancel(self, owner_id: str, job_id: str) -> AnalysisJob:
        job = self.get_for_owner(owner_id, job_id)
        if job.status in TERMINAL_STATUSES:
            return job
        now = self.clock()
        if job.status == "QUEUED" or (job.status == "FAILED_RETRYABLE" and job.worker_id is None):
            job.status = "CANCELLED"
            job.finished_at = now
            job.error_code = "CANCELLED_BEFORE_DISPATCH"
            for item in job.items:
                if item.status == "QUEUED":
                    item.status = "CANCELLED"
                    item.finished_at = now
            self.release_unstarted(owner_id, job)
            self.notify(job, "JOB_CANCELLED")
        else:
            job.cancel_requested = True
            if job.status != "CANCEL_REQUESTED":
                job.status = "CANCEL_REQUESTED"
        self.session.flush()
        return job

    def release_unstarted(self, owner_id: str, job: AnalysisJob) -> None:
        """只释放已明确不再执行、且从未尝试的初始预留；重试预留独立结算。"""
        from app.budget.service import BudgetService
        from app.budget.models import BudgetPolicy, BudgetUsage

        grant = self.session.get(ModelGrant, job.grant_id)
        if grant is None or grant.owner_id != owner_id:
            raise JobError("JOB_BUDGET_NOT_FOUND")
        usage = None
        if grant.budget_usage_id is not None:
            usage = self.session.get(BudgetUsage, grant.budget_usage_id)
            if usage is None:
                raise JobError("JOB_BUDGET_NOT_FOUND")
            policy = self.session.get(BudgetPolicy, usage.policy_id)
            if (
                policy is None
                or policy.owner_id != owner_id
                or grant.budget_policy_id != policy.id
            ):
                # 指针非空却错绑时不得回退到另一个 policy 的 usage 退账。
                raise JobError("JOB_BUDGET_NOT_FOUND")
        else:
            # 兼容历史授权：新授权确认时始终写 budget_usage_id。
            policy = self.session.scalar(
                select(BudgetPolicy).where(
                    BudgetPolicy.id == self._policy_id(owner_id, job),
                    BudgetPolicy.owner_id == owner_id,
                )
            )
            usage = policy.usage if policy is not None else None
        if policy is None or usage is None or usage.policy_id != policy.id:
            raise JobError("JOB_BUDGET_NOT_FOUND")
        # 已结算的尝试数不在这里退；初始总预留减去已派发和已释放，就是可退上限。
        dispatched = sum(1 for item in job.items if item.attempt_count > 0)
        protected = dispatched + job.initial_released_calls
        count = max(0, job.initial_reserved_calls - protected)
        if count:
            expected_released = job.initial_released_calls
            claimed = self.session.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == job.id,
                    AnalysisJob.initial_released_calls == expected_released,
                    AnalysisJob.attempt_count == job.attempt_count,
                )
                .values(
                    initial_released_calls=AnalysisJob.initial_released_calls + count,
                    updated_at=self.clock(),
                )
            )
            if claimed.rowcount != 1:
                raise JobError("JOB_RELEASE_CONFLICT")
            BudgetService(self.session).release(
                policy, usage, calls=count, tokens=policy.output_tokens_per_call * count
            )
            job.initial_released_calls = expected_released + count
            self.session.flush()

    def _policy_id(self, owner_id: str, job: AnalysisJob) -> str:
        return self.session.scalar(select(ModelGrant.budget_policy_id).where(ModelGrant.id == job.grant_id)) or ""

    def notify(self, job: AnalysisJob, event_type: str) -> None:
        if event_type not in {"JOB_CANCELLED", "JOB_FINISHED", "JOB_NEEDS_REVIEW"}:
            raise JobError("JOB_EVENT_INVALID")
        exists = self.session.scalar(
            select(NotificationOutbox.id).where(
                NotificationOutbox.job_id == job.id,
                NotificationOutbox.event_type == event_type,
            )
        )
        if exists:
            return
        counts: dict[str, int] = {}
        for item in job.items:
            counts[item.status] = counts.get(item.status, 0) + 1
        self.session.add(NotificationOutbox(
            id=new_uuid(), job_id=job.id, event_type=event_type,
            payload_json={"job_id": job.id, "status": job.status, "counts": counts},
            status="PENDING", attempt_count=0, created_at=self.clock(),
        ))
