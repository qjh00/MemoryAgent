"""R2-D: BiographyWorkflow — 多条 CurrentArchive 合成人物阶段传记长文。

与 StyleRewriteWorkflow 不同：
- 独立触发（不挂 AnalysisJob），由 BiographyService 直接调用
- 输入是 CurrentArchive.id 列表，单 archive 的 style rewrite 则是 SourceRecord
- 产出直接是 Biography 记录（DRAFT），不是 style_run + style_candidate 两阶段
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.model_gateway.base import ErrorClass, ModelGatewayError
from app.model_gateway.calls import ModelCallService
from app.prompts.contracts import StructuredOutputContract
from app.prompts.registry import PromptRegistry
from app.review.models import CurrentArchive
from app.schemas.biography_candidate import SCHEMA_VERSION, BiographyCandidateOutput

PROMPT_ID = "memory.biography.stage"


@dataclass(frozen=True)
class BiographyWorkflowResult:
    """Workflow 输出；由 BiographyService 消费并持久化。"""

    status: str
    error_code: str | None = None
    markdown: str | None = None
    uncertainty_note: str | None = None
    # Prompt 审计
    prompt_id: str | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    # 模型审计
    model_name: str | None = None
    latency_ms: int | None = None
    output_tokens: int | None = None
    # 安全
    not_sent: bool = False


class BiographyWorkflow:
    def __init__(
        self,
        session: Session,
        registry: PromptRegistry,
        model_calls: ModelCallService,
    ) -> None:
        self.session = session
        self.registry = registry
        self.model_calls = model_calls

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------

    def run(
        self,
        owner_id: str,
        archive_ids: list[str],
        stage_name: str,
        trace_id: str = "biography-generate",
    ) -> BiographyWorkflowResult:
        """执行一次传记生成。

        不抛出业务异常；所有错误都映射到 BiographyWorkflowResult.status。
        """
        # 1. 输入校验（顺序：空→最少2条→最多50条→空阶段名）
        if not archive_ids:
            return BiographyWorkflowResult(
                "FAILED_FINAL", "BIOGRAPHY_NO_ARCHIVES", not_sent=True
            )
        if len(archive_ids) < 2:
            return BiographyWorkflowResult(
                "FAILED_FINAL", "BIOGRAPHY_MIN_TWO_ARCHIVES", not_sent=True
            )
        if len(archive_ids) > 50:
            return BiographyWorkflowResult(
                "FAILED_FINAL", "BIOGRAPHY_MAX_FIFTY_ARCHIVES", not_sent=True
            )
        if not stage_name or not stage_name.strip():
            return BiographyWorkflowResult(
                "FAILED_FINAL", "BIOGRAPHY_EMPTY_STAGE", not_sent=True
            )

        # 2. 查档案并校验归属
        archives = self._load_archives(owner_id, archive_ids)
        if archives is None:
            return BiographyWorkflowResult(
                "SECURITY_BLOCKED", "BIOGRAPHY_ARCHIVE_NOT_FOUND", not_sent=True
            )

        # 3. 加载 prompt
        try:
            prompt = self.registry.load_version(PROMPT_ID, "v1")
        except Exception:
            return BiographyWorkflowResult(
                "SECURITY_BLOCKED", "PROMPT_CONFIGURATION_BLOCKED", not_sent=True
            )

        # 4. 组装 input_data
        input_data = self._build_input(stage_name, archives)

        # 5. 调模型
        contract = StructuredOutputContract(SCHEMA_VERSION, BiographyCandidateOutput)
        from app.model_gateway.base import InMemoryModelCallMetadataSink

        sink = InMemoryModelCallMetadataSink()
        calls = ModelCallService(gateway=self.model_calls.gateway, sink=sink)
        try:
            output = calls.call(
                prompt=prompt,
                variables={},
                input_data=input_data,
                contract=contract,
                trace_id=trace_id,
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
            return BiographyWorkflowResult(
                mapping.get(exc.error_class, "FAILED_FINAL"),
                exc.error_class.value,
                prompt_id=prompt.prompt_id,
                prompt_version=prompt.version,
                prompt_sha256=prompt.sha256,
            )

        # 6. 取模型审计元数据
        meta = sink.records[0] if sink.records else None

        return BiographyWorkflowResult(
            "SUCCEEDED",
            markdown=output.markdown,
            uncertainty_note=output.uncertainty_note,
            prompt_id=prompt.prompt_id,
            prompt_version=prompt.version,
            prompt_sha256=prompt.sha256,
            model_name=meta.model if meta else self.model_calls.gateway.model,
            latency_ms=meta.latency_ms if meta else None,
            output_tokens=meta.output_tokens if meta else None,
        )

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _load_archives(
        self, owner_id: str, archive_ids: list[str]
    ) -> list[CurrentArchive] | None:
        """校验 archive_ids 全部属于 owner_id，返回档案列表。"""
        archives = list(
            self.session.scalars(
                select(CurrentArchive).where(
                    CurrentArchive.id.in_(archive_ids),
                    CurrentArchive.owner_id == owner_id,
                )
            ).all()
        )
        if len(archives) != len(archive_ids):
            return None
        # 按 archive_ids 原始顺序排列
        id_order = {aid: i for i, aid in enumerate(archive_ids)}
        archives.sort(key=lambda a: id_order.get(a.id, 9999))
        return archives

    @staticmethod
    def _build_input(stage_name: str, archives: list[CurrentArchive]) -> dict:
        """组装 prompt 的 input_data（严格按 prompt schema）。"""
        return {
            "stage_name": stage_name.strip(),
            "archives": [
                {
                    "archive_id": a.id,
                    "record_day": (
                        a.event_time_json.get("record_day")
                        if isinstance(a.event_time_json, dict)
                        else None
                    ),
                    "current_text": a.current_text,
                    "uncertainty_items": a.uncertainty_json or [],
                }
                for a in archives
            ],
        }
