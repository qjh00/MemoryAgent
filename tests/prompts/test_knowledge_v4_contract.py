from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.prompts.registry import PromptRegistry
from app.schemas.knowledge_suggestion_v2 import KnowledgeOrganizeOutputV2

ROOT = Path(__file__).resolve().parents[2]


def test_registry_switches_knowledge_v5_active_and_keeps_v3_v4_readonly():
    registry = PromptRegistry(ROOT / "prompts")
    active = registry.load_active("memory.knowledge.organize")
    assert active.version == "v5"
    assert active.status == "active"
    assert active.schema_version == "knowledge-suggestion-v2"
    v4 = registry.load_version("memory.knowledge.organize", "v4")
    assert v4.status == "deprecated"
    assert v4.schema_version == "knowledge-suggestion-v2"
    v3 = registry.load_version("memory.knowledge.organize", "v3")
    assert v3.status == "deprecated"
    assert v3.schema_version == "knowledge-suggestion-v1"
    assert v3.sha256 == "01665dd4c6ebeb8037aeca839889fa1b9545359d04c69113e5812ae37c2eda61"
    assert active.sha256 != v3.sha256 and active.sha256 != v4.sha256
    text = active.text
    assert "BOOK_EXCERPT" in text and "LIFE_INSIGHT" in text and "COPYWRITING" in text
    assert "knowledge-suggestion-v2" in text
    assert "source" in text and "title" in text and "author" in text


def _payload(**overrides):
    base = {
        "schema_version": "knowledge-suggestion-v2",
        "record_id": "record-1",
        "input_hash": "a" * 64,
        "knowledge_type": "BOOK_EXCERPT",
        "origin_class": "EXTERNAL_CONTENT",
        "tags": ["书名"],
        "source": {"title": "书名", "author": "作者"},
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    ("knowledge_type", "origin_class"),
    [
        ("BOOK_EXCERPT", "EXTERNAL_CONTENT"),
        ("LIFE_INSIGHT", "PERSONAL_SUMMARY"),
        ("COPYWRITING", "EXTERNAL_CONTENT"),
    ],
)
def test_schema_v2_accepts_only_three_types_with_matching_origin(knowledge_type, origin_class):
    output = KnowledgeOrganizeOutputV2.model_validate(_payload(
        knowledge_type=knowledge_type, origin_class=origin_class
    ))
    assert output.knowledge_type == knowledge_type


@pytest.mark.parametrize(
    "payload",
    [
        _payload(knowledge_type="QUOTE"),
        _payload(knowledge_type="PERSONAL_EXPERIENCE"),
        _payload(knowledge_type="EXTERNAL_EXPERIENCE"),
        _payload(origin_class="PERSONAL_SUMMARY"),
        _payload(source={"title": "书名", "author": None, "reference": "旧出处"}),
        _payload(source={"title": "书名", "author": None, "page": "12"}),
        _payload(schema_version="knowledge-suggestion-v1"),
        _payload(tags=["1", "2", "3", "4", "5", "6", "7", "8", "9"]),
    ],
)
def test_schema_v2_rejects_old_enums_legacy_source_and_unrelated_fields(payload):
    with pytest.raises(ValidationError):
        KnowledgeOrganizeOutputV2.model_validate(payload)


def test_schema_v2_source_only_title_and_author_optional():
    output = KnowledgeOrganizeOutputV2.model_validate(_payload(
        knowledge_type="LIFE_INSIGHT", origin_class="PERSONAL_SUMMARY",
        source={"title": None, "author": None},
    ))
    assert output.source.title is None and output.source.author is None
    assert set(output.source.model_dump()) == {"title", "author"}
