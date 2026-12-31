from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "biography-candidate-v1"


class BiographyCandidateOutput(BaseModel):
    """BiographyWorkflow 的结构化输出契约。

    约束（来自 prompt registry + contracts 层）：
    - schema_version 必须精确等于 "biography-candidate-v1"
    - 只允许 markdown + uncertainty_note 两个业务字段
    - 不允许多余字段（extra="forbid"）
    """

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    schema_version: Literal["biography-candidate-v1"]
    markdown: str = Field(min_length=300, max_length=50000)
    uncertainty_note: str | None = Field(default=None, max_length=500)
