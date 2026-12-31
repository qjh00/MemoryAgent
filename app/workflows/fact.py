from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.model_gateway.calls import ModelCallService
from app.model_gateway.base import ErrorClass, ModelGatewayError
from app.prompts.registry import PromptRegistry
from app.schemas.fact_candidate import FactExtractionOutput
from app.validation.evidence import validate_candidate_evidence

SCHEMA_VERSION = "fact-candidate-v1"
PROMPT_ID = "memory.fact.extract"


@dataclass(frozen=True)
class ValidatedCandidate:
    candidate: dict
    evidence_status: str = "LOCATABLE"


@dataclass(frozen=True)
class FactWorkflowResult:
    status: str
    error_code: str | None = None
    candidates: tuple[ValidatedCandidate, ...] = ()
    unresolved: tuple[str, ...] = ()
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    reference: str | None = None
    not_sent: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def result_ref(self) -> str | None:
        return self.reference if self.status == "SUCCEEDED" else None


class FactExtractionWorkflow:
    """单记录固定 Workflow；不写正式档案，不自行确认候选。"""

    def __init__(
        self,
        session: Session,
        registry: PromptRegistry,
        model_calls: ModelCallService,
        *,
        prompt_version: str,  # 必须传入；由上层 Handler 从 Job 读取固定版本
    ) -> None:
        self.session = session
        self.registry = registry
        self.model_calls = model_calls
        self.prompt_version = prompt_version

    def run(self, item, attempt_no: int, sink) -> FactWorkflowResult:
        from app.jobs.models import AnalysisJob

        job = self.session.get(AnalysisJob, item.job_id)
        record = self.session.get(SourceRecord, item.source_record_id)
        if (
            job is None or record is None or record.deleted_at is not None
            or record.owner_id != job.owner_id
        ):
            return FactWorkflowResult(
                "SECURITY_BLOCKED", "RECORD_NOT_FOUND_OR_DELETED", not_sent=True
            )
        if record.privacy_level != "NORMAL":
            return FactWorkflowResult(
                "SECURITY_BLOCKED", "PRIVACY_SCOPE_BLOCKED", not_sent=True
            )
        if record.content_hash != item.input_content_hash:
            return FactWorkflowResult(
                "SECURITY_BLOCKED", "GRANT_SCOPE_CHANGED", not_sent=True
            )

        try:
            prompt = self.registry.load_version(PROMPT_ID, self.prompt_version)
        except Exception:
            return FactWorkflowResult(
                "SECURITY_BLOCKED", "PROMPT_CONFIGURATION_BLOCKED", not_sent=True
            )
        from app.prompts.contracts import StructuredOutputContract

        contract = StructuredOutputContract(SCHEMA_VERSION, FactExtractionOutput)
        try:
            call_service = ModelCallService(
                gateway=self.model_calls.gateway, sink=sink
            )
            output = call_service.call(
                prompt=prompt,
                variables={},
                input_data={
                    "record_id": record.id,
                    "content_hash": record.content_hash,
                    "record_kind": record.record_kind,
                    "text": record.current_text,
                },
                contract=contract,
                trace_id=f"job-{item.job_id}-item-{item.id}-attempt-{attempt_no}",
            )
        except ModelGatewayError as exc:
            mapping = {
                ErrorClass.TRANSIENT: "FAILED_RETRYABLE",
                ErrorClass.UNKNOWN_OUTCOME: "UNKNOWN_OUTCOME",
                ErrorClass.INVALID_OUTPUT: "FAILED_FINAL",
                ErrorClass.POLICY_REFUSAL: "FAILED_FINAL",
                ErrorClass.AUTH_ERROR: "FAILED_FINAL",
                ErrorClass.REQUEST_REJECTED: "FAILED_FINAL",
                ErrorClass.BUDGET_BLOCKED: "BUDGET_BLOCKED",
                ErrorClass.SECURITY_BLOCKED: "SECURITY_BLOCKED",
            }
            return FactWorkflowResult(
                mapping.get(exc.error_class, "FAILED_FINAL"), exc.error_class.value,
                prompt_id=prompt.prompt_id, prompt_version=prompt.version,
                prompt_sha256=prompt.sha256,
            )

        if output.record_id != record.id or output.content_hash != record.content_hash:
            return FactWorkflowResult(
                "FAILED_FINAL", "OUTPUT_RECORD_OR_VERSION_MISMATCH",
                prompt_id=prompt.prompt_id, prompt_version=prompt.version,
                prompt_sha256=prompt.sha256,
            )

        valid: list[ValidatedCandidate] = []
        for candidate in output.candidates:
            evidence = validate_candidate_evidence(
                candidate,
                expected_record_id=record.id,
                source_text=record.current_text,
                content_hash=record.content_hash,
            )
            if not evidence.valid:
                return FactWorkflowResult(
                    "FAILED_FINAL", evidence.code,
                    prompt_id=prompt.prompt_id, prompt_version=prompt.version,
                    prompt_sha256=prompt.sha256,
                )
            valid.append(ValidatedCandidate(candidate=candidate.model_dump(mode="json")))
        result = FactWorkflowResult(
            "SUCCEEDED" if valid else "NEEDS_REVIEW",
            candidates=tuple(valid), unresolved=tuple(output.unresolved),
            prompt_id=prompt.prompt_id, prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
        )
        return result

    @staticmethod
    def persist(
        session: Session, item, attempt_no: int, result: FactWorkflowResult
    ) -> str:
        """在 Worker 收尾事务中保存；不得调用模型或提交事务。"""
        from app.workflows.models import FactCandidate, FactExtractionRun

        existing = session.scalar(
            select(FactExtractionRun).where(
                FactExtractionRun.item_id == item.id,
                FactExtractionRun.attempt_no == attempt_no,
            )
        )
        if existing is not None:
            return existing.id
        record = session.get(SourceRecord, item.source_record_id)
        assert record is not None  # run() 已验证；此处只处理同一已验证结果。
        run_status = "CANDIDATES_PENDING" if result.candidates else "NEEDS_REVIEW"
        run = FactExtractionRun(
            job_id=item.job_id, item_id=item.id, source_record_id=record.id,
            attempt_no=attempt_no, content_hash=record.content_hash,
            status=run_status, unresolved_json=list(result.unresolved),
            prompt_id=result.prompt_id or "UNASSIGNED",
            prompt_version=result.prompt_version or "v0",
            prompt_sha256=result.prompt_sha256 or "0" * 64,
        )
        session.add(run)
        session.flush()
        for index, validated in enumerate(result.candidates):
            payload = validated.candidate
            canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            key = hashlib.sha256(
                f"{attempt_no}:{index}:".encode("ascii") + canonical
            ).hexdigest()
            session.add(FactCandidate(
                run_id=run.id, job_id=item.job_id, item_id=item.id,
                source_record_id=record.id, candidate_key=key,
                status="PENDING_REVIEW", evidence_status="LOCATABLE",
                statement=payload["statement"], event_key=payload["event_key"],
                payload_json=payload, content_hash=record.content_hash,
            ))
        session.flush()
        # 人物只是同一事实结果的派生候选；失败不扩大模型权限，也不自动确认。
        from app.people.service import PersonService

        PersonService(session).generate_from_fact_run(record.owner_id, run.id)
        return run.id
