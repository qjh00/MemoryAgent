from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

StyleCode = Literal["BAIMIAO", "XINI", "YOUMO", "SHIYI", "JIANJIE", "SHENCHEN", "HANXU", "WENROU"]


class StyleRewriteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    schema_version: Literal["style-candidate-v1"]
    record_id: str = Field(min_length=1, max_length=36)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    style: StyleCode
    text: str = Field(min_length=1, max_length=2000)
    uncertainty_note: str | None = Field(default=None, max_length=300)
