from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.knowledge.models import KNOWLEDGE_TYPE_ORIGIN

KNOWLEDGE_SUGGESTION_SCHEMA_VERSION = "knowledge-suggestion-v2"


class KnowledgeSourceSuggestionV2(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    title: str | None = Field(default=None, max_length=300)
    author: str | None = Field(default=None, max_length=200)


class KnowledgeOrganizeOutputV2(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    schema_version: Literal["knowledge-suggestion-v2"]
    record_id: str = Field(min_length=1, max_length=36)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    knowledge_type: Literal["BOOK_EXCERPT", "LIFE_INSIGHT", "COPYWRITING"]
    origin_class: Literal["PERSONAL_SUMMARY", "EXTERNAL_CONTENT"]
    tags: list[str] = Field(default_factory=list, max_length=8)
    source: KnowledgeSourceSuggestionV2

    @model_validator(mode="after")
    def validate_origin_matches_type(self):
        if self.origin_class != KNOWLEDGE_TYPE_ORIGIN[self.knowledge_type]:
            raise ValueError("origin_class does not match knowledge_type")
        return self
