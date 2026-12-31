from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.knowledge.models import KNOWLEDGE_TYPES, KNOWLEDGE_TYPE_ORIGIN

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "evaluation" / "datasets" / "knowledge_boundary_v1.json"
FROZEN_SHA = "273e5a28323af88d953b653ba82babddb884b34ce32d71f7b76f2a5cc802c1b8"
PHASE9_SHA = "63ecde701690659a3d486b334d7b966f027cc9341b3fdd57935f87bad3c78e78"


def test_phase9_frozen_dataset_is_unchanged():
    phase9 = ROOT / "evaluation" / "datasets" / "phase9_independent_v1.json"
    assert hashlib.sha256(phase9.read_bytes()).hexdigest() == PHASE9_SHA


def test_knowledge_boundary_dataset_is_frozen_and_well_formed():
    raw = DATASET.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == FROZEN_SHA
    dataset = json.loads(raw)
    assert dataset["dataset_id"] == "knowledge-boundary-synthetic"
    assert dataset["version"] == "v1"
    assert dataset["status"] == "CANDIDATE_GOLD_PENDING_HUMAN_REVIEW"
    assert "未用于" in dataset["independence"]
    assert "虚构" in dataset["privacy"]

    cases = dataset["cases"]
    assert len(cases) == 14
    ids = [case["case_id"] for case in cases]
    assert len(ids) == len(set(ids))

    counts = {knowledge_type: 0 for knowledge_type in KNOWLEDGE_TYPES}
    for case in cases:
        assert case["task"] == "KNOWLEDGE_ORGANIZE"
        assert case["current_type"] in KNOWLEDGE_TYPES
        assert case["text"].strip()
        assert case["review_notes"].strip()
        expected = case["expected"]
        assert expected["knowledge_type"] in KNOWLEDGE_TYPES
        assert expected["origin_class"] == KNOWLEDGE_TYPE_ORIGIN[expected["knowledge_type"]]
        counts[expected["knowledge_type"]] += 1
        source = expected.get("source")
        if source is not None:
            assert set(source) <= {"title", "author"}
        for field in expected.get("forbidden_source_fields", []):
            assert field in {
                "title", "author", "reference", "location",
                "version", "note", "page", "chapter", "publisher",
            }

    # 三类均覆盖；书籍摘抄含来源完整、仅有书名、未知作者、冲突作者与阅读笔记边界
    assert counts["BOOK_EXCERPT"] >= 5
    assert counts["LIFE_INSIGHT"] >= 4
    assert counts["COPYWRITING"] >= 4
    external_cases = [
        case for case in cases
        if case["expected"]["knowledge_type"] == "COPYWRITING"
    ]
    assert len(external_cases) >= 4
