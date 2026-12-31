from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.analysis_limits import Q07_WORKER_LEASE_SECONDS
from app.budget.models import BudgetPolicy
from app.budget.service import BudgetError, BudgetService
from app.db.base import new_uuid, utc_now
from app.grants.models import ModelGrant
from app.grants.service import GrantError, GrantService
from app.jobs.model_sink import DatabaseModelCallSink
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall
from app.jobs.service import TERMINAL_STATUSES, JobError, JobService
from app.model_gateway.base import ErrorClass, ModelGatewayError

logger = logging.getLogger(__name__)

PENDING_PROMPT_ID = "PENDING"
PENDING_PROMPT_VERSION = "PENDING"
PENDING_PROMPT_SHA256 = "0" * 64


# handler 只执行一次实际尝试；不得自行重试。返回结构可由 T10 Workflow 扩展。
@dataclass
class AttemptResult:
    status: str = "SUCCEEDED"  # SUCCEEDED / FAILED_RETRYABLE / FAILED_FINAL / UNKNOWN_OUTCOME
    error_code: str | None = None
    result_ref: str | None = None
    prompt_id: str = "UNASSIGNED"
    prompt_version: str = "v0"
    prompt_sha256: str = "0" * 64
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    provider: str = "fake"
    model: str = "fake-model"
    metadata: dict = field(default_factory=dict)
    metadata_recorded: bool = False
    not_sent: bool = False
    finalize: Callable[[Session, AnalysisItem, int], str | None] | None = field(
        default=None, repr=False, compare=False
    )


ItemHandler = Callable[[AnalysisItem, int, DatabaseModelCallSink], AttemptResult]


class SingleWorker:
    def __init__(
        self,
        session_factory: sessionmaker,
        handler: ItemHandler,
        *,
        worker_id: str = "worker-test-1",
        # Q07：租约必须覆盖单次请求及结果落盘余量。
        lease_seconds: int = Q07_WORKER_LEASE_SECONDS,
        clock=utc_now,
        rethrow_handler_errors: bool = False,
    ) -> None:
        self.session_factory = session_factory
        self.handler = handler
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.clock = clock
        self.rethrow_handler_errors = rethrow_handler_errors

    def recover_expired(self) -> int:
        now = self.clock()
        recovered = 0
        with self.session_factory() as session:
            expired = session.scalars(
                select(AnalysisJob).where(
                    AnalysisJob.status.in_(["RUNNING", "CANCEL_REQUESTED"]),
                    AnalysisJob.worker_id.is_not(None),
                    AnalysisJob.lease_expires_at.is_not(None),
                    AnalysisJob.lease_expires_at < now,
                )
            ).all()
            for candidate in expired:
                expected_version = candidate.lease_version
                expected_worker = candidate.worker_id
                expected_lease = candidate.lease_expires_at
                claimed = session.execute(
                    update(AnalysisJob)
                    .where(
                        AnalysisJob.id == candidate.id,
                        AnalysisJob.status.in_(["RUNNING", "CANCEL_REQUESTED"]),
                        AnalysisJob.worker_id == expected_worker,
                        AnalysisJob.lease_version == expected_version,
                        AnalysisJob.lease_expires_at == expected_lease,
                        AnalysisJob.lease_expires_at < now,
                    )
                    .values(
                        worker_id=self.worker_id,
                        lease_version=AnalysisJob.lease_version + 1,
                        lease_expires_at=now + timedelta(seconds=self.lease_seconds),
                        updated_at=now,
                    )
                )
                if claimed.rowcount != 1:
                    session.rollback()
                    continue
                session.flush()
                job = session.get(AnalysisJob, candidate.id)
                assert job is not None
                try:
                    active_attempt = any(item.status == "RUNNING" for item in job.items)
                    safe_cancel = job.status == "CANCEL_REQUESTED" and not active_attempt
                    if safe_cancel:
                        job.status = "CANCELLED"
                        job.error_code = "CANCEL_REQUESTED_BEFORE_DISPATCH"
                    else:
                        job.status = "UNKNOWN_OUTCOME"
                        job.unknown_outcome = True
                        job.error_code = "LEASE_EXPIRED_OUTCOME_UNKNOWN"
                    job.finished_at = now
                    job.worker_id = None
                    job.lease_expires_at = None
                    for item in job.items:
                        if item.status == "RUNNING":
                            item.status = (
                                "CANCELLED" if safe_cancel else "UNKNOWN_OUTCOME"
                            )
                            item.error_code = (
                                "CANCEL_REQUESTED_BEFORE_DISPATCH"
                                if safe_cancel else "LEASE_EXPIRED_OUTCOME_UNKNOWN"
                            )
                            item.finished_at = now
                            if not safe_cancel:
                                call = session.scalar(
                                    select(ModelCall).where(
                                        ModelCall.item_id == item.id,
                                        ModelCall.attempt_no == item.attempt_count,
                                    )
                                )
                                if call is not None and call.status == "RUNNING":
                                    call.status = "UNKNOWN"
                                    call.error_class = "UNKNOWN_OUTCOME"
                                    call.finished_at = now
                                if call is not None and call.settlement_status == "PENDING":
                                    # 恢复只补账目，不重新调用处理器。已有 NOT_SENT
                                    # 证据时全额退款；缺失 usage 时才保留 E 估算。
                                    BudgetService(session).settle_model_call(
                                        call, not_sent=call.status == "NOT_SENT"
                                    )
                        elif item.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            item.status = "CANCELLED"
                            item.error_code = (
                                "CANCEL_REQUESTED_BEFORE_DISPATCH"
                                if safe_cancel else "STOPPED_AFTER_UNKNOWN_OUTCOME"
                            )
                            item.finished_at = now
                    JobService(session, clock=self.clock).release_unstarted(job.owner_id, job)
                    JobService(session, clock=self.clock).notify(job, "JOB_FINISHED")
                    session.commit()
                    recovered += 1
                except (JobError, BudgetError):
                    session.rollback()
                    raise
            return recovered

    def before_claim_reload(self, job_id: str) -> None:
        """Test/embedding hook between candidate lookup and row reload."""

    def claim_one(self, job_id: str | None = None) -> str | None:
        now = self.clock()
        with self.session_factory() as session:
            conditions = [
                AnalysisJob.status.in_(["QUEUED", "FAILED_RETRYABLE"]),
                AnalysisJob.available_at <= now,
            ]
            if job_id is not None:
                conditions.append(AnalysisJob.id == job_id)
            candidate = session.scalar(
                select(AnalysisJob.id)
                .where(*conditions)
                .order_by(AnalysisJob.created_at, AnalysisJob.id)
                .limit(1)
            )
            if candidate is None:
                return None
            self.before_claim_reload(candidate)
            job = session.get(AnalysisJob, candidate)
            claimed = session.execute(
                update(AnalysisJob)
                .where(
                    AnalysisJob.id == candidate,
                    # candidate 只是初次扫描到的 ID；再次 get 可能已读到
                    # 另一个进程提交的 RUNNING。不能用新状态作为可领取依据。
                    AnalysisJob.status.in_(["QUEUED", "FAILED_RETRYABLE"]),
                    AnalysisJob.available_at <= now,
                    AnalysisJob.status == job.status,
                    AnalysisJob.lease_version == job.lease_version,
                )
                .values(
                    status="RUNNING", worker_id=self.worker_id,
                    lease_expires_at=now + timedelta(seconds=self.lease_seconds),
                    lease_version=AnalysisJob.lease_version + 1,
                    started_at=job.started_at or now, updated_at=now,
                )
            )
            if claimed.rowcount != 1:
                session.rollback()
                return None
            session.commit()
            return candidate

    def run_once(self) -> str | None:
        self.recover_expired()
        job_id = self.claim_one()
        if job_id is None:
            return None
        self.execute(job_id)
        return job_id

    def _renew_lease_version(self, session: Session, job_id: str, lease_version: int) -> bool:
        result = session.execute(
            update(AnalysisJob)
            .where(
                AnalysisJob.id == job_id,
                AnalysisJob.worker_id == self.worker_id,
                AnalysisJob.status.in_(["RUNNING", "CANCEL_REQUESTED"]),
                AnalysisJob.lease_version == lease_version,
                AnalysisJob.lease_expires_at.is_not(None),
                AnalysisJob.lease_expires_at > self.clock(),
            )
            .values(lease_expires_at=self.clock() + timedelta(seconds=self.lease_seconds))
        )
        return result.rowcount == 1

    def _owns_lease(self, session: Session, job: AnalysisJob) -> bool:
        if job.worker_id != self.worker_id or job.status not in {"RUNNING", "CANCEL_REQUESTED"}:
            return False
        owned = self._renew_lease_version(session, job.id, job.lease_version)
        if owned:
            # CAS 成功后、写事务提交前读取最新取消标记/unknown_outcome，
            # 避免沿用 UPDATE 前的 ORM 快照继续派发或覆盖状态。
            session.refresh(job)
        return owned

    def before_handler_dispatch(self, job_id: str, item_id: str, attempt_no: int) -> None:
        """Test/embedding hook immediately after the final lease CAS."""

    def _lease_current_for_dispatch(self, job_id: str) -> bool:
        with self.session_factory() as session:
            job = session.get(AnalysisJob, job_id)
            if job is None:
                session.rollback()
                return False
            owned = self._owns_lease(session, job)
            if owned:
                # 让 handler 执行期间的租约续期真正提交；失败时释放只读事务，
                # 避免随后与恢复者的写事务形成 SQLite 读写升级冲突。
                session.commit()
            else:
                session.rollback()
            return owned

    def _settle_late_result(self, item_id: str, attempt_no: int, result: AttemptResult) -> str | None:
        """Re-read after lost lease; never rewrite business item/job state."""
        for attempt in range(3):
            try:
                with self.session_factory() as session:
                    call = session.scalar(select(ModelCall).where(
                        ModelCall.item_id == item_id,
                        ModelCall.attempt_no == attempt_no,
                    ))
                    if call is None:
                        session.rollback()
                        return None
                    if not result.not_sent:
                        self._record_result_metadata(call, result, self.clock())
                    settlement = BudgetService(session).settle_model_call(
                        call, not_sent=result.not_sent
                    )
                    if (
                        result.not_sent
                        and settlement == "UNSENT_REFUNDED"
                        and call.status != "NOT_SENT"
                    ):
                        call.status = "NOT_SENT"
                        call.error_class = result.error_code or "NOT_SENT_CONFIRMED"
                        call.finished_at = self.clock()
                    session.commit()
                    return settlement
            except BudgetError as exc:
                if exc.code != "SETTLEMENT_CONFLICT" or attempt == 2:
                    raise
                # 整个事务已由 Session 上下文回滚；下一轮读取最新
                # settlement_version，再基于 ESTIMATED/ACTUAL 状态调整。
        return None

    def execute(self, job_id: str) -> None:
        with self.session_factory() as session:
            job = JobService(session, clock=self.clock).get_for_owner(
                session.get(AnalysisJob, job_id).owner_id, job_id
            )
            if not self._owns_lease(session, job):
                session.rollback()
                return
            session.commit()

        while True:
            with self.session_factory() as session:
                job = session.get(AnalysisJob, job_id)
                if not self._owns_lease(session, job):
                    session.rollback()
                    return
                if job.cancel_requested:
                    for item in job.items:
                        if item.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            item.status = "CANCELLED"
                            item.error_code = "CANCEL_REQUESTED_BEFORE_DISPATCH"
                            item.finished_at = self.clock()
                    self._finalize(session, job, requested_cancel=True)
                    session.commit()
                    return
                item = next(
                    (candidate for candidate in job.items
                     if candidate.status in {"QUEUED", "FAILED_RETRYABLE"}
                     and candidate.attempt_count < job.max_attempts),
                    None,
                )
                if item is None:
                    self._finalize(session, job)
                    session.commit()
                    return
                item_id = item.id
                attempt_no = item.attempt_count + 1
                policy = session.get(BudgetPolicy, session.scalar(
                    select(ModelGrant.budget_policy_id).where(ModelGrant.id == job.grant_id)
                ))
                grant = session.get(ModelGrant, job.grant_id)
                try:
                    if not (
                        (grant.status, grant.budget_state) in {
                            ("CONFIRMED", "RESERVED"),
                            ("CONSUMED", "CONSUMED"),
                        }
                    ):
                        raise GrantError("GRANT_STATE_INVALID")
                    grants = GrantService(session)
                    records = grants.assert_scope_current(grant)
                    grants.assert_job_current(grant, job)
                    grants.assert_dispatchable(
                        grant, records, max_attempts=job.max_attempts
                    )
                    if grant.expires_at <= utc_now():
                        raise GrantError("GRANT_EXPIRED")
                    if (
                        policy is None
                        or policy.owner_id != job.owner_id
                        or not policy.is_active
                        or (policy.expires_at is not None and policy.expires_at <= utc_now())
                        or policy.usage is None
                    ):
                        raise BudgetError("BUDGET_POLICY_REQUIRED")
                    expected_gateway = getattr(self.handler, "gateway_identity", None)
                    if expected_gateway is not None and (
                        grant.provider != expected_gateway[0]
                        or grant.model != expected_gateway[1]
                    ):
                        raise GrantError("GRANT_MODEL_MISMATCH")
                    budget = BudgetService(session)
                    reserved_extra = attempt_no > 1
                    budget.assert_can_start_attempt(
                        policy,
                        additional_calls=1 if reserved_extra else 0,
                        output_tokens=policy.output_tokens_per_call if reserved_extra else 0,
                    )
                    if reserved_extra:
                        budget.reserve(policy, calls=1, output_tokens=policy.output_tokens_per_call)
                    budget.consume_reserved(
                        policy,
                        policy.usage,
                        calls=1,
                        tokens=policy.output_tokens_per_call,
                        enforce_total=True,
                    )
                except (GrantError, BudgetError) as exc:
                    code = getattr(exc, "code", "SECURITY_BLOCKED")
                    blocked_status = "BUDGET_BLOCKED" if code == "BUDGET_BLOCKED" else "SECURITY_BLOCKED"
                    item.status = blocked_status
                    item.error_code = code
                    item.finished_at = self.clock()
                    for other in job.items:
                        if other.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            other.status = blocked_status
                            other.error_code = "STOPPED_AFTER_" + code
                            other.finished_at = self.clock()
                    self._finalize(session, job)
                    session.commit()
                    return

                now = self.clock()
                item.status = "RUNNING"
                item.attempt_count = attempt_no
                item.started_at = item.started_at or now
                item.error_code = None
                job.attempt_count += 1
                call = ModelCall(
                    id=new_uuid(), job_id=job.id, item_id=item.id, attempt_no=attempt_no,
                    call_id=new_uuid(), trace_id=job.trace_id, provider=job.provider,
                    model=job.model, prompt_id=PENDING_PROMPT_ID,
                    prompt_version=PENDING_PROMPT_VERSION,
                    prompt_sha256=PENDING_PROMPT_SHA256, schema_version=job.schema_version,
                    status="RUNNING", latency_ms=0, started_at=now, finished_at=now,
                    reserved_output_tokens=policy.output_tokens_per_call,
                    settlement_status="PENDING", settlement_version=0,
                    created_at=now,
                )
                session.add(call)
                session.commit()

            if not self._lease_current_for_dispatch(job_id):
                # 尚未进入 handler，因此可以确定本进程没有发出模型请求。
                # 只修正调用/账目，不把恢复后的业务 UNKNOWN 改回 QUEUED。
                self._settle_late_result(
                    item_id, attempt_no,
                    AttemptResult(
                        status="UNKNOWN_OUTCOME",
                        error_code="LEASE_LOST_BEFORE_DISPATCH",
                        not_sent=True,
                    ),
                )
                return

            self.before_handler_dispatch(job_id, item_id, attempt_no)
            result = self._call_handler(item_id, attempt_no)

            with self.session_factory() as session:
                job = session.get(AnalysisJob, job_id)
                if not self._owns_lease(session, job):
                    # 先回滚旧快照/失败的条件更新，再用独立事务重读 call。
                    # 否则恢复者可能已推进 settlement_version，旧快照结算会
                    # 冲突并回滚预算差额，留下永久未对账的 ESTIMATED。
                    session.rollback()
                    self._settle_late_result(item_id, attempt_no, result)
                    return
                call = session.scalar(select(ModelCall).where(
                    ModelCall.item_id == item_id, ModelCall.attempt_no == attempt_no
                ))
                item = session.get(AnalysisItem, item_id)
                # Sink 在独立会话中写入真实网关元数据，收尾前必须读取最新行。
                session.refresh(call)
                now = self.clock()
                try:
                    grant = session.get(ModelGrant, job.grant_id)
                    GrantService(session).assert_scope_current(grant)
                except GrantError as exc:
                    if result.status != "SECURITY_BLOCKED":
                        result.error_code = exc.code
                    result.status = "SECURITY_BLOCKED"
                    result.result_ref = None
                    result.finalize = None
                if not result.not_sent:
                    self._record_result_metadata(call, result, now)
                settlement = BudgetService(session).settle_model_call(
                    call, not_sent=result.not_sent
                )
                if result.not_sent and settlement == "UNSENT_REFUNDED":
                    call.status = "NOT_SENT"
                    call.error_class = result.error_code
                    call.finished_at = now
                result_ref = result.result_ref
                if result.finalize is not None and result.status in {"SUCCEEDED", "NEEDS_REVIEW"}:
                    persisted_ref = result.finalize(session, item, attempt_no)
                    result_ref = persisted_ref or result_ref
                item.status = "SUCCEEDED" if result.status == "NEEDS_REVIEW" else result.status
                item.error_code = (
                    "UNRESOLVED_ONLY" if result.status == "NEEDS_REVIEW" else result.error_code
                )
                item.result_ref = result_ref
                item.finished_at = now if result.status != "FAILED_RETRYABLE" else None
                if result.status == "SECURITY_BLOCKED":
                    for other in job.items:
                        if other.id != item.id and other.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            other.status = "SECURITY_BLOCKED"
                            other.error_code = "STOPPED_AFTER_" + (result.error_code or "SECURITY_BLOCKED")
                            other.finished_at = now
                    job.error_code = result.error_code
                    self._finalize(session, job)
                    session.commit()
                    return
                if result.status == "UNKNOWN_OUTCOME":
                    job.unknown_outcome = True
                    for other in job.items:
                        if other.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            other.status = "CANCELLED"
                            other.error_code = "STOPPED_AFTER_UNKNOWN_OUTCOME"
                            other.finished_at = now
                    job.error_code = result.error_code
                    self._finalize(session, job)
                    session.commit()
                    return
                if result.status == "FAILED_RETRYABLE" and attempt_no >= job.max_attempts:
                    item.status = "FAILED_FINAL"
                    item.error_code = "MAX_ATTEMPTS_EXHAUSTED"
                    item.finished_at = now
                elif result.status == "FAILED_RETRYABLE":
                    job.status = "FAILED_RETRYABLE"
                    job.error_code = result.error_code
                    job.available_at = now
                    job.worker_id = None
                    job.lease_expires_at = None
                    session.commit()
                    return
                if job.cancel_requested:
                    for other in job.items:
                        if other.status in {"QUEUED", "FAILED_RETRYABLE"}:
                            other.status = "CANCELLED"
                            other.error_code = "CANCEL_REQUESTED_BEFORE_DISPATCH"
                            other.finished_at = now
                    self._finalize(session, job, requested_cancel=True)
                session.commit()

    @staticmethod
    def _record_result_metadata(call: ModelCall, result: AttemptResult, now) -> None:
        """Preserve gateway metadata; Result values only fill an unfinished call."""
        gateway_recorded = call.status != "RUNNING"
        if not gateway_recorded:
            call.status = "SUCCEEDED" if result.status == "SUCCEEDED" else (
                "UNKNOWN" if result.status == "UNKNOWN_OUTCOME" else "FAILED"
            )
            call.error_class = result.error_code
        fallback_values = {
            "provider": result.provider,
            "model": result.model,
            "prompt_id": result.prompt_id,
            "prompt_version": result.prompt_version,
            "prompt_sha256": result.prompt_sha256,
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "latency_ms": result.latency_ms,
            "finished_at": now,
        }
        pending_values = {
            "prompt_id": PENDING_PROMPT_ID,
            "prompt_version": PENDING_PROMPT_VERSION,
            "prompt_sha256": PENDING_PROMPT_SHA256,
        }
        for name, value in fallback_values.items():
            current = getattr(call, name)
            if current is None or current == pending_values.get(name):
                setattr(call, name, value)

    def _call_handler(self, item_id: str, attempt_no: int) -> AttemptResult:
        with self.session_factory() as session:
            item = session.get(AnalysisItem, item_id)
            session.expunge(item)
            try:
                result = self.handler(
                    item,
                    attempt_no,
                    DatabaseModelCallSink(self.session_factory, item_id, attempt_no),
                )
                if not isinstance(result, AttemptResult):
                    raise TypeError("handler must return AttemptResult")
                return result
            except ModelGatewayError as exc:
                error = exc.error_class
                if error == ErrorClass.TRANSIENT:
                    status = "FAILED_RETRYABLE"
                elif error == ErrorClass.UNKNOWN_OUTCOME:
                    status = "UNKNOWN_OUTCOME"
                else:
                    status = "FAILED_FINAL"
                return AttemptResult(status=status, error_code=error.value)
            except Exception:
                if self.rethrow_handler_errors:
                    raise
                # 不能把处理器内部异常误判为“请求未发出”；按未知结果停止扩大调用。
                return AttemptResult(
                    status="UNKNOWN_OUTCOME", error_code="HANDLER_OUTCOME_UNKNOWN"
                )

    def _finalize(self, session: Session, job: AnalysisJob, *, requested_cancel: bool = False) -> None:
        items = list(job.items)
        statuses = [item.status for item in items]
        now = self.clock()
        service = JobService(session, clock=self.clock)
        unknown = job.unknown_outcome or "UNKNOWN_OUTCOME" in statuses
        success = statuses.count("SUCCEEDED")
        final_failed = statuses.count("FAILED_FINAL")
        blocked = statuses.count("BUDGET_BLOCKED")
        security = statuses.count("SECURITY_BLOCKED")
        retryable = statuses.count("FAILED_RETRYABLE")
        cancelled = statuses.count("CANCELLED")

        if unknown:
            job.status = "UNKNOWN_OUTCOME"
            job.error_code = job.error_code or "UNKNOWN_OUTCOME"
        elif security and success:
            job.status = "PARTIAL_SUCCESS"
            job.error_code = "SECURITY_BLOCKED"
        elif security:
            job.status = "SECURITY_BLOCKED"
            job.error_code = "SCOPE_OR_SECURITY_BLOCKED"
        elif blocked and success:
            job.status = "PARTIAL_SUCCESS"
            job.error_code = "BUDGET_BLOCKED"
        elif blocked:
            job.status = "BUDGET_BLOCKED"
            job.error_code = "BUDGET_BLOCKED"
        elif requested_cancel or (cancelled and success == 0 and final_failed == 0):
            job.status = "CANCELLED"
            job.error_code = job.error_code or "CANCELLED_BEFORE_DISPATCH"
        elif retryable and success == 0 and final_failed == 0:
            job.status = "FAILED_RETRYABLE"
            job.available_at = now
            job.worker_id = None
            job.lease_expires_at = None
            return
        elif success == len(items):
            job.status = "SUCCEEDED"
            job.error_code = None
        elif success:
            job.status = "PARTIAL_SUCCESS"
            job.error_code = "SOME_ITEMS_FAILED"
        elif final_failed:
            job.status = "FAILED_FINAL"
            job.error_code = "ALL_ITEMS_FAILED"
        elif cancelled:
            job.status = "CANCELLED"
        else:
            job.status = "FAILED_FINAL"
            job.error_code = "NO_EXECUTABLE_ITEMS"
        try:
            # Savepoint keeps the security/terminal state committable while
            # rolling back both the job's released marker and budget decrement
            # if either half of the release fails.
            with session.begin_nested():
                service.release_unstarted(job.owner_id, job)
        except (JobError, BudgetError) as exc:
            # A corrupted/historical budget pointer must not leave the job
            # claimed forever or cause a second worker to repeat the side effect.
            # The savepoint restores initial_released_calls, so no release is
            # claimed unless both conditional updates succeeded.
            logger.warning(
                "initial reservation release deferred for job=%s code=%s",
                job.id, getattr(exc, "code", "JOB_BUDGET_RELEASE_FAILED"),
            )
        job.finished_at = now
        job.worker_id = None
        job.lease_expires_at = None
        service.notify(job, "JOB_FINISHED")
