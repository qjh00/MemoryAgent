from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.jobs.models import AnalysisItem
from app.jobs.worker import AttemptResult
from app.model_gateway.calls import ModelCallService
from app.model_gateway.fake import FakeModelGateway
from app.prompts.registry import PromptRegistry
from app.workflows.fact import FactExtractionWorkflow


class FactAttemptHandler:
    """在 Worker 的独立会话中执行单记录事实 Workflow。

    prompt_version 优先从 AnalysisJob.prompt_version 读取（任务创建时固定），
    仅当 job 上没有该字段时才回退到构造参数。
    """

    def __init__(
        self,
        session_factory: sessionmaker,
        gateway=None,
        registry: PromptRegistry | None = None,
        prompt_version: str | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.gateway = gateway or FakeModelGateway()
        self.registry = registry or PromptRegistry()
        self._fallback_prompt_version = prompt_version

    def __call__(self, item: AnalysisItem, attempt_no: int, sink) -> AttemptResult:
        from app.jobs.models import AnalysisItem as CurrentItem, AnalysisJob

        with self.session_factory() as session:
            current = session.get(CurrentItem, item.id)
            # 优先从 job 读取创建时固定的版本；fallback 仅用于无列的旧库或测试
            job = session.get(AnalysisJob, current.job_id) if current else None
            prompt_version = (
                getattr(job, "prompt_version", None)
                or self._fallback_prompt_version
                or "v1"
            )
            workflow = FactExtractionWorkflow(
                session,
                self.registry,
                ModelCallService(gateway=self.gateway),
                prompt_version=prompt_version,
            )
            result = workflow.run(current, attempt_no, sink)
        return AttemptResult(
            status=result.status,
            error_code=result.error_code,
            result_ref=result.result_ref,
            prompt_id=result.prompt_id or "UNASSIGNED",
            prompt_version=result.prompt_version or "v0",
            prompt_sha256=result.prompt_sha256 or "0" * 64,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            metadata_recorded=result.prompt_id is not None,
            not_sent=result.not_sent,
            finalize=(
                lambda db, current_item, current_attempt: FactExtractionWorkflow.persist(
                    db, current_item, current_attempt, result
                )
                if result.status in {"SUCCEEDED", "NEEDS_REVIEW"}
                else None
            ),
        )
