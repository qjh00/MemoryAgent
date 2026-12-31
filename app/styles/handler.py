from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.jobs.models import AnalysisItem, AnalysisJob
from app.jobs.worker import AttemptResult
from app.model_gateway.calls import ModelCallService
from app.model_gateway.fake import FakeModelGateway
from app.prompts.registry import PromptRegistry
from app.styles.workflow import StyleRewriteWorkflow


class StyleAttemptHandler:
    def __init__(
        self, session_factory: sessionmaker, *, gateway=None,
        registry: PromptRegistry | None = None, prompt_version: str = "v1",
        source_type: str = "ORIGINAL",
    ) -> None:
        self.session_factory = session_factory
        self.gateway = gateway or FakeModelGateway()
        self.registry = registry or PromptRegistry()
        self.prompt_version = prompt_version
        self.source_type = source_type

    def __call__(self, item: AnalysisItem, attempt_no: int, sink) -> AttemptResult:
        from app.jobs.models import AnalysisItem as CurrentItem

        with self.session_factory() as session:
            current = session.get(CurrentItem, item.id)
            job = session.get(AnalysisJob, current.job_id)
            options = job.request_options_json or {}
            style = options.get("style", "BAIMIAO")
            source_type = options.get("source_type", self.source_type)
            workflow = StyleRewriteWorkflow(
                session, self.registry, ModelCallService(gateway=self.gateway),
                style=style, source_type=source_type,
                prompt_version=self.prompt_version,
            )
            result = workflow.run(current, attempt_no, sink)
        return AttemptResult(
            status=result.status, error_code=result.error_code,
            result_ref=result.result_ref,
            prompt_id=result.prompt_id or "UNASSIGNED",
            prompt_version=result.prompt_version or "v0",
            prompt_sha256=result.prompt_sha256 or "0" * 64,
            input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            metadata_recorded=result.prompt_id is not None, not_sent=result.not_sent,
            finalize=(
                lambda db, current_item, current_attempt: StyleRewriteWorkflow.persist(
                    db, current_item, current_attempt, result
                )
                if result.status == "SUCCEEDED" else None
            ),
        )
