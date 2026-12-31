from __future__ import annotations

import hashlib
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.capture.models import SourceRecord
from app.model_gateway.base import ErrorClass, ModelGatewayError
from app.model_gateway.calls import ModelCallService
from app.prompts.registry import PromptRegistry
from app.review.models import CurrentArchive
from app.schemas.style_candidate import StyleRewriteOutput
from app.styles.models import StyleCandidate, StyleRun

SCHEMA_VERSION = "style-candidate-v1"
PROMPT_IDS = {
    "BAIMIAO": "memory.style.baimiao",
    "XINI": "memory.style.xini",
    "YOUMO": "memory.style.youmo",
    "SHIYI": "memory.style.shiyi",
    "JIANJIE": "memory.style.jianjie",
    "SHENCHEN": "memory.style.shenchen",
    "HANXU": "memory.style.hanxu",
    "WENROU": "memory.style.wenrou",
}
SOURCE_TYPES = {"ORIGINAL", "ARCHIVE"}


@dataclass(frozen=True)
class StyleWorkflowResult:
    status: str
    error_code: str | None = None
    style: str = "BAIMIAO"
    text: str | None = None
    uncertainty_note: str | None = None
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    source_type: str = "ORIGINAL"
    source_version: int = 0
    source_hash: str = ""
    archive_id: str | None = None
    not_sent: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None

    reference: str | None = None

    @property
    def result_ref(self) -> str | None:
        return self.reference if self.status == "SUCCEEDED" else None


def hash_archive_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class StyleRewriteWorkflow:
    def __init__(
        self, session: Session, registry: PromptRegistry, model_calls: ModelCallService,
        *, style: str, source_type: str = "ORIGINAL", prompt_version: str = "v1",
    ) -> None:
        if style not in PROMPT_IDS or source_type not in SOURCE_TYPES:
            raise ValueError("STYLE_INPUT_INVALID")
        self.session = session
        self.registry = registry
        self.model_calls = model_calls
        self.style = style
        self.source_type = source_type
        self.prompt_version = prompt_version

    def _source(self, job, record):
        if self.source_type == "ORIGINAL":
            return record.current_text, record.content_version, record.content_hash, None
        archive = self.session.query(CurrentArchive).filter_by(
            owner_id=job.owner_id, source_record_id=record.id
        ).one_or_none()
        if archive is None:
            return None
        return (
            archive.current_text, archive.version,
            hash_archive_text(archive.current_text), archive.id,
        )

    def run(self, item, attempt_no: int, sink) -> StyleWorkflowResult:
        from app.jobs.models import AnalysisJob

        job = self.session.get(AnalysisJob, item.job_id)
        record = self.session.get(SourceRecord, item.source_record_id)
        if (
            job is None or record is None or record.deleted_at is not None
            or record.owner_id != job.owner_id or record.record_kind != "MEMORY"
            or record.privacy_level != "NORMAL"
        ):
            return StyleWorkflowResult("SECURITY_BLOCKED", "STYLE_SCOPE_BLOCKED", not_sent=True)
        if record.content_hash != item.input_content_hash:
            return StyleWorkflowResult("SECURITY_BLOCKED", "GRANT_SCOPE_CHANGED", not_sent=True)
        source = self._source(job, record)
        if source is None:
            return StyleWorkflowResult("SECURITY_BLOCKED", "ARCHIVE_NOT_FOUND", not_sent=True)
        text, source_version, source_hash, archive_id = source
        if self.source_type == "ORIGINAL" and source_hash != item.input_content_hash:
            return StyleWorkflowResult("SECURITY_BLOCKED", "GRANT_SCOPE_CHANGED", not_sent=True)
        if self.source_type == "ARCHIVE":
            expected = (job.request_options_json or {}).get("archive_snapshot", {}).get(record.id)
            if not expected or expected != {
                "archive_id": archive_id, "version": source_version, "hash": source_hash,
            }:
                return StyleWorkflowResult("SECURITY_BLOCKED", "ARCHIVE_VERSION_CHANGED", not_sent=True)
        try:
            prompt = self.registry.load_version(PROMPT_IDS[self.style], self.prompt_version)
        except Exception:
            return StyleWorkflowResult("SECURITY_BLOCKED", "PROMPT_CONFIGURATION_BLOCKED", not_sent=True)
        from app.prompts.contracts import StructuredOutputContract

        contract = StructuredOutputContract(SCHEMA_VERSION, StyleRewriteOutput)
        try:
            output = ModelCallService(gateway=self.model_calls.gateway, sink=sink).call(
                prompt=prompt, variables={},
                input_data={
                    "record_id": record.id, "input_hash": source_hash,
                    "record_kind": record.record_kind, "text": text,
                    "style": self.style, "source_type": self.source_type,
                    "source_version": source_version,
                },
                contract=contract,
                trace_id=f"style-job-{item.job_id}-item-{item.id}-attempt-{attempt_no}",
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
            return StyleWorkflowResult(
                mapping.get(exc.error_class, "FAILED_FINAL"), exc.error_class.value,
                prompt_id=prompt.prompt_id, prompt_version=prompt.version,
                prompt_sha256=prompt.sha256,
            )
        if (
            output.record_id != record.id or output.input_hash != source_hash
            or output.style != self.style
        ):
            return StyleWorkflowResult(
                "FAILED_FINAL", "STYLE_OUTPUT_SCOPE_MISMATCH",
                prompt_id=prompt.prompt_id, prompt_version=prompt.version,
                prompt_sha256=prompt.sha256,
            )
        return StyleWorkflowResult(
            "SUCCEEDED", style=self.style, text=output.text,
            uncertainty_note=output.uncertainty_note,
            prompt_id=prompt.prompt_id, prompt_version=prompt.version,
            prompt_sha256=prompt.sha256, source_type=self.source_type,
            source_version=source_version, source_hash=source_hash, archive_id=archive_id,
        )

    @staticmethod
    def persist(session: Session, item, attempt_no: int, result: StyleWorkflowResult) -> str:
        from app.db.base import new_uuid, utc_now

        now = utc_now()
        run = StyleRun(
            id=new_uuid(), job_id=item.job_id, item_id=item.id,
            source_record_id=item.source_record_id, attempt_no=attempt_no,
            style=result.style,
            source_type=result.source_type, source_version=result.source_version,
            source_hash=result.source_hash, archive_id=result.archive_id,
            status="CANDIDATE_PENDING", uncertainty_note=result.uncertainty_note,
            prompt_id=result.prompt_id, prompt_version=result.prompt_version,
            prompt_sha256=result.prompt_sha256, created_at=now,
        )
        session.add(run)
        session.flush()
        candidate = StyleCandidate(
            id=new_uuid(), run_id=run.id, job_id=item.job_id, item_id=item.id,
            source_record_id=item.source_record_id, owner_id=item.job.owner_id,
            style=run.style, status="PENDING", source_type=result.source_type,
            source_version=result.source_version, source_hash=result.source_hash,
            original_text=result.text, uncertainty_note=result.uncertainty_note,
            created_at=now, updated_at=now,
        )
        session.add(candidate)
        session.flush()
        return candidate.id
