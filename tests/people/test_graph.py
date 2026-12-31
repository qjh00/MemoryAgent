"""R2-C: Person relation graph + timeline TDD."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.capture.models import SourceRecord
from app.db.base import Base
from app.people.models import Person, PersonMention
from app.people.service import PersonService


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def svc():
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine, autoflush=False, future=True)()
    return PersonService(sess)


OWNER = "owner-1"
OWNER2 = "owner-2"


def _seed_graph(session: Session, owner_id: str = OWNER):
    now = datetime.now(timezone.utc)
    person_a = Person(id="pA", owner_id=owner_id, display_name="林舟",
                      identity_status="CONFIRMED", updated_at=now)
    person_b = Person(id="pB", owner_id=owner_id, display_name="张磊",
                      identity_status="CONFIRMED", updated_at=now)
    person_c = Person(id="pC", owner_id=owner_id, display_name="王芳",
                      identity_status="CONFIRMED", updated_at=now)
    session.add_all([person_a, person_b, person_c])

    def mk_record(rid: str, text: str):
        return SourceRecord(
            id=rid, owner_id=owner_id, current_text=text,
            source_type="FEISHU", record_kind="MEMORY", memory_category="DAILY_NOTE",
            content_hash=_sha(text), received_at=now,
            record_date=now.date().isoformat(),
        )

    records = [
        mk_record("r1", "林舟和张磊一起吃饭"),
        mk_record("r2", "林舟和张磊去了南京"),
        mk_record("r3", "林舟和王芳通电话"),
        mk_record("r4", "张磊和王芳在公司"),
        mk_record("r5", "林舟一个人在看书"),
    ]
    session.add_all(records)

    def mk_mention(mid: str, pid: str, rid: str, text: str):
        return PersonMention(
            id=mid, person_id=pid, source_record_id=rid,
            content_version=1, content_hash=f"h-{mid}",
            start_offset=0, end_offset=len(text),
            mention_text=text, status="CONFIRMED",
        )

    session.add_all([
        mk_mention("m1", "pA", "r1", "林舟"),
        mk_mention("m2", "pB", "r1", "张磊"),
        mk_mention("m3", "pA", "r2", "林舟"),
        mk_mention("m4", "pB", "r2", "张磊"),
        mk_mention("m5", "pA", "r3", "林舟"),
        mk_mention("m6", "pC", "r3", "王芳"),
        mk_mention("m7", "pB", "r4", "张磊"),
        mk_mention("m8", "pC", "r4", "王芳"),
        mk_mention("m9", "pA", "r5", "林舟"),
    ])
    session.commit()


class TestPersonRelationGraph:
    def test_empty_owner_returns_empty(self, svc):
        result = svc.get_relation_graph(OWNER)
        assert result == {"nodes": [], "edges": []}

    def test_nodes_and_weighted_edges(self, svc):
        _seed_graph(svc.session)
        result = svc.get_relation_graph(OWNER)
        node_ids = {n["id"] for n in result["nodes"]}
        assert node_ids == {"pA", "pB", "pC"}
        edge_weights = {frozenset({e["source"], e["target"]}): e["weight"] for e in result["edges"]}
        assert edge_weights[frozenset({"pA", "pB"})] == 2
        assert edge_weights[frozenset({"pA", "pC"})] == 1
        assert edge_weights[frozenset({"pB", "pC"})] == 1

    def test_excludes_candidate_mentions(self, svc):
        _seed_graph(svc.session)
        svc.session.add(PersonMention(
            id="m10", person_id="pA", source_record_id="r4",
            content_version=1, content_hash="h-m10",
            start_offset=0, end_offset=2, mention_text="林",
            status="CANDIDATE",
        ))
        svc.session.commit()
        result = svc.get_relation_graph(OWNER)
        edge_weights = {frozenset({e["source"], e["target"]}): e["weight"] for e in result["edges"]}
        # pA-pB weight 不应变（CONFIRMED 只有 r1+r2=2）
        assert edge_weights[frozenset({"pA", "pB"})] == 2

    def test_cross_owner_isolation(self, svc):
        _seed_graph(svc.session)
        result = svc.get_relation_graph(OWNER2)
        assert result == {"nodes": [], "edges": []}

    def test_self_mentions_not_as_edges(self, svc):
        """只提到自己一个人的 record 不应产生边（没有共同提及）。"""
        _seed_graph(svc.session)
        result = svc.get_relation_graph(OWNER)
        # pA 独自在 r5，但没有只含 pA 一个节点的边
        for e in result["edges"]:
            assert e["source"] != e["target"]


class TestPersonTimeline:
    def test_timeline_returns_records_for_person(self, svc):
        _seed_graph(svc.session)
        items = svc.get_person_timeline(OWNER, "pA")
        assert len(items) == 4
        assert {item["record_id"] for item in items} == {"r1", "r2", "r3", "r5"}
        # 包含 record_day
        for item in items:
            assert "record_day" in item
            assert "mention_count" in item

    def test_nonexistent_person_returns_empty(self, svc):
        items = svc.get_person_timeline(OWNER, "pZZZ")
        assert items == []

    def test_cross_owner_returns_empty(self, svc):
        _seed_graph(svc.session)
        items = svc.get_person_timeline(OWNER2, "pA")
        assert items == []
