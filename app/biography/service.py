"""R2-D: BiographyService — 传记长文业务层。

职责：
- generate_biography()：调 Workflow → 落 Biography (DRAFT)
- confirm_biography() / reject_biography()：状态流转
- list / get：只读查询 + owner 隔离

错误码（BiographyError.code）：
- BIOGRAPHY_NOT_FOUND：owner 下没有这条
- BIOGRAPHY_INVALID_STATE：状态流转非法（如 CONFIRMED → DRAFT）
- BIOGRAPHY_ALREADY_EXISTS：UNIQUE(owner_id, stage_name) 冲突
- BIOGRAPHY_GENERATE_FAILED：Workflow 未 SUCCEEDED
"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.biography.models import Biography
from app.biography.workflow import BiographyWorkflow, BiographyWorkflowResult
from app.db.base import new_uuid, utc_now


class BiographyError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


# 状态流转规则：DRAFT → CONFIRMED / REJECTED
_VALID_TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"CONFIRMED", "REJECTED"},
    "CONFIRMED": set(),
    "REJECTED": set(),
}


class BiographyService:
    def __init__(
        self,
        session: Session,
        workflow: BiographyWorkflow,
        *,
        clock=utc_now,
    ) -> None:
        self.session = session
        self.workflow = workflow
        self.clock = clock

    # --------------------------------------------------------------
    # 生成
    # --------------------------------------------------------------

    def generate_biography(
        self,
        owner_id: str,
        archive_ids: list[str],
        stage_name: str,
        *,
        trace_id: str | None = None,
    ) -> tuple[Biography, BiographyWorkflowResult]:
        """调 Workflow 生成 → 落 Biography 记录。

        返回 (Biography, result)。Biography 可能在任何 status：
        - SUCCEEDED → DRAFT（有 markdown）
        - 其余失败 → 不创建记录，直接 raise BiographyError
        """
        trace = trace_id or f"biography-{owner_id[:8]}-{stage_name[:10]}"
        result = self.workflow.run(owner_id, archive_ids, stage_name, trace_id=trace)

        if result.status != "SUCCEEDED":
            # 分流：安全/预算/输入错误各有专属错误码，Web 层据此返回正确 HTTP 状态
            if result.status == "SECURITY_BLOCKED":
                raise BiographyError(
                    f"BIOGRAPHY_SECURITY_BLOCKED:{result.error_code}"
                )
            if result.status == "BUDGET_BLOCKED":
                raise BiographyError(
                    f"BIOGRAPHY_BUDGET_BLOCKED:{result.error_code}"
                )
            raise BiographyError(f"BIOGRAPHY_GENERATE_FAILED:{result.error_code}")

        # SUCCEEDED：创建 DRAFT 记录
        bio = Biography(
            owner_id=owner_id,
            stage_name=stage_name,
            archive_ids=json.dumps(archive_ids),
            markdown=result.markdown or "",
            status="DRAFT",
            review_notes=None,
            confirmed_at=None,
            source_prompt_id=result.prompt_id or "",
            source_prompt_version=result.prompt_version or "",
            source_prompt_sha256=result.prompt_sha256 or "",
            model_name=result.model_name or "",
            latency_ms=result.latency_ms,
            output_tokens=result.output_tokens,
        )
        self.session.add(bio)
        self.session.flush()
        return bio, result

    # --------------------------------------------------------------
    # 状态流转
    # --------------------------------------------------------------

    def update_markdown(
        self,
        owner_id: str,
        biography_id: str,
        markdown: str,
    ) -> Biography:
        """DRAFT 状态下手动编辑长文草稿文本。

        只允许 DRAFT 状态编辑——CONFIRMED/REJECTED 视为终稿。
        """
        bio = self._get_owned(owner_id, biography_id)
        if bio.status != "DRAFT":
            raise BiographyError(
                f"BIOGRAPHY_INVALID_STATE:{bio.status}->EDIT"
            )
        cleaned = markdown.strip()
        if not cleaned:
            raise BiographyError("BIOGRAPHY_EMPTY_MARKDOWN")
        if len(cleaned) > 100_000:
            raise BiographyError("BIOGRAPHY_MARKDOWN_TOO_LONG")
        bio.markdown = cleaned
        self.session.flush()
        return bio

    def confirm_biography(
        self,
        owner_id: str,
        biography_id: str,
        *,
        review_notes: str | None = None,
    ) -> Biography:
        bio = self._get_owned(owner_id, biography_id)
        self._transition(bio, "CONFIRMED")
        now = self.clock()
        bio.status = "CONFIRMED"
        bio.confirmed_at = now
        if review_notes is not None:
            bio.review_notes = review_notes
        self.session.flush()
        return bio

    def reject_biography(
        self,
        owner_id: str,
        biography_id: str,
        notes: str,
    ) -> Biography:
        bio = self._get_owned(owner_id, biography_id)
        self._transition(bio, "REJECTED")
        bio.status = "REJECTED"
        bio.review_notes = notes
        self.session.flush()
        return bio

    # --------------------------------------------------------------
    # 查询
    # --------------------------------------------------------------

    def get_biography(self, owner_id: str, biography_id: str) -> Biography:
        return self._get_owned(owner_id, biography_id)

    def list_biographies(
        self,
        owner_id: str,
        *,
        status: str | None = None,
    ) -> list[Biography]:
        stmt = select(Biography).where(Biography.owner_id == owner_id)
        if status is not None:
            stmt = stmt.where(Biography.status == status)
        stmt = stmt.order_by(Biography.confirmed_at.desc(), Biography.created_at.desc())
        return list(self.session.scalars(stmt).all())

    # --------------------------------------------------------------
    # 内部
    # --------------------------------------------------------------

    def _get_owned(self, owner_id: str, biography_id: str) -> Biography:
        bio = self.session.scalar(
            select(Biography).where(
                Biography.id == biography_id, Biography.owner_id == owner_id
            )
        )
        if bio is None:
            raise BiographyError("BIOGRAPHY_NOT_FOUND")
        return bio

    def _transition(self, bio: Biography, target: str) -> None:
        allowed = _VALID_TRANSITIONS.get(bio.status, set())
        if target not in allowed:
            raise BiographyError(
                f"BIOGRAPHY_INVALID_STATE:{bio.status}->{target}"
            )
