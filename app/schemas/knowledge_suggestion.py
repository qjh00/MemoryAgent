from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.knowledge.models import KNOWLEDGE_TYPES, ORIGIN_CLASSES


class KnowledgeSourceSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    title: str | None = Field(default=None, max_length=300)
    author: str | None = Field(default=None, max_length=200)
    reference: str | None = Field(default=None, max_length=500)
    version: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)


class KnowledgeOrganizeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    schema_version: Literal["knowledge-suggestion-v1"]
    record_id: str = Field(min_length=1, max_length=36)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    knowledge_type: Literal["QUOTE", "PERSONAL_EXPERIENCE", "EXTERNAL_EXPERIENCE", "BOOK_EXCERPT"]
    origin_class: Literal["PERSONAL_SUMMARY", "EXTERNAL_CONTENT"]
    tags: list[str] = Field(default_factory=list, max_length=8)
    source: KnowledgeSourceSuggestion
