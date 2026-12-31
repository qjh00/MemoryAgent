from __future__ import annotations

import uuid
from datetime import datetime

import sqlite3

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import create_database_engine
from tests.db.conftest import database_revision, get_alembic_head, run_alembic

NOW = datetime(2026, 12, 1, 12, 0, 0)


def _table_columns(connection, table):
    rows = connection.execute(text(f"PRAGMA table_info({table})")).all()
    return {row[1]: row for row in rows}


def _insert_minimal(connection, table, values):
    columns = _table_columns(connection, table)
    payload = dict(values)
    for name, info in columns.items():
        _cid, _name, col_type, notnull, default, pk = info
        if name in payload or (not notnull) or default is not None or pk:
            continue
        lower_type = (col_type or "").upper()
        if "CHAR" in lower_type or "TEXT" in lower_type or "VARCHAR" in lower_type:
            payload[name] = "x"
        elif "INT" in lower_type:
            payload[name] = 1
        elif "DATETIME" in lower_type or "DATE" in lower_type or "TIMESTAMP" in lower_type:
            payload[name] = NOW
        elif "BOOL" in lower_type:
            payload[name] = 0
        else:
            payload[name] = "x"
    keys = list(payload)
    connection.execute(
        text(f"INSERT INTO {table} ({', '.join(keys)}) VALUES ({', '.join(':' + k for k in keys)})"),
        payload,
    )


def test_0024_upgrade_migrates_old_enums_memory_category_and_presets(db_path):
    run_alembic(db_path, revision="0023_r2_d_biography")
    engine = create_database_engine(db_path)
    owner = "owner_r3_migration"
    ids = {name: str(uuid.uuid4()) for name in (
        "daily", "recall", "unclassified", "tag",
        "quote", "personal", "external", "book", "suggest_quote", "suggest_personal",
        "krec_quote", "krec_personal", "krec_external", "krec_book",
    )}
    suggestion_ids = {"quote": ids["suggest_quote"], "personal": ids["suggest_personal"]}
    suggestion_types = {"quote": "QUOTE", "personal": "PERSONAL_EXPERIENCE"}
    item_types = {
        "quote": ("QUOTE", "EXTERNAL_CONTENT"),
        "personal": ("PERSONAL_EXPERIENCE", "PERSONAL_SUMMARY"),
        "external": ("EXTERNAL_EXPERIENCE", "EXTERNAL_CONTENT"),
        "book": ("BOOK_EXCERPT", "EXTERNAL_CONTENT"),
    }
    try:
        with engine.begin() as connection:
            _insert_minimal(connection, "app_user", {"id": owner, "status": "ACTIVE"})
            base_record = {
                "owner_id": owner, "source_type": "WEB", "current_text": "旧记录正文",
                "content_hash": "a" * 64, "received_at": NOW, "record_date": "2026-01-01",
                "record_kind": "MEMORY", "privacy_level": "NORMAL", "version": 1,
                "created_at": NOW, "updated_at": NOW, "event_time_precision": "UNKNOWN",
                "event_time_status": "NONE", "deleted_at": None,
                "record_timezone": "Asia/Shanghai",
            }
            _insert_minimal(connection, "source_record", {**base_record, "id": ids["daily"]})
            _insert_minimal(connection, "source_record", {**base_record, "id": ids["recall"]})
            _insert_minimal(connection, "source_record", {
                **base_record, "id": ids["unclassified"], "record_kind": "UNCLASSIFIED",
            })
            for record_key in ("krec_quote", "krec_personal", "krec_external", "krec_book"):
                _insert_minimal(connection, "source_record", {
                    **base_record, "id": ids[record_key], "record_kind": "KNOWLEDGE",
                })
            for key, (knowledge_type, origin_class) in item_types.items():
                _insert_minimal(connection, "knowledge_item", {
                    "id": ids[key], "owner_id": owner,
                    "source_record_id": ids[f"krec_{key}"],
                    "knowledge_type": knowledge_type, "origin_class": origin_class,
                    "source_status": "USER_CONFIRMED", "review_status": "CONFIRMED",
                    "created_at": NOW, "updated_at": NOW,
                })
            for key, suggested_type in suggestion_types.items():
                _insert_minimal(connection, "knowledge_suggestion", {
                    "id": suggestion_ids[key], "knowledge_item_id": ids[key],
                    "owner_id": owner, "status": "PENDING",
                    "suggested_type": suggested_type,
                    "suggested_origin": (
                        "PERSONAL_SUMMARY" if suggested_type == "PERSONAL_EXPERIENCE"
                        else "EXTERNAL_CONTENT"
                    ),
                    "source_json": "{}", "prompt_id": "memory.knowledge.organize",
                    "prompt_version": "v3", "prompt_sha256": "c" * 64,
                    "input_hash": "b" * 64, "created_at": NOW,
                })
            _insert_minimal(connection, "knowledge_tag", {
                "id": ids["tag"], "knowledge_item_id": ids["book"], "owner_id": owner,
                "name": "  成长  ", "status": "CONFIRMED", "origin": "USER",
                "created_at": NOW,
            })
    finally:
        engine.dispose()

    run_alembic(db_path, revision="0024_r3_ia_foundation")
    engine = create_database_engine(db_path)
    try:
        with engine.begin() as connection:
            memory_rows = connection.execute(text(
                "SELECT id, memory_category FROM source_record WHERE record_kind='MEMORY'"
            )).all()
            assert {row[0]: row[1] for row in memory_rows} == {
                ids["daily"]: "DAILY_NOTE", ids["recall"]: "DAILY_NOTE",
            }
            non_memory = connection.execute(text(
                "SELECT memory_category FROM source_record WHERE record_kind <> 'MEMORY'"
            )).scalars().all()
            assert all(value is None for value in non_memory)
            mapped = {
                row[0]: (row[1], row[2]) for row in connection.execute(text(
                    "SELECT id, knowledge_type, origin_class FROM knowledge_item"
                )).all()
            }
            assert mapped == {
                ids["quote"]: ("COPYWRITING", "EXTERNAL_CONTENT"),
                ids["personal"]: ("LIFE_INSIGHT", "PERSONAL_SUMMARY"),
                ids["external"]: ("COPYWRITING", "EXTERNAL_CONTENT"),
                ids["book"]: ("BOOK_EXCERPT", "EXTERNAL_CONTENT"),
            }
            suggestions = {
                row[0]: (row[1], row[2]) for row in connection.execute(text(
                    "SELECT id, suggested_type, suggested_origin FROM knowledge_suggestion"
                )).all()
            }
            assert suggestions == {
                ids["suggest_quote"]: ("COPYWRITING", "EXTERNAL_CONTENT"),
                ids["suggest_personal"]: ("LIFE_INSIGHT", "PERSONAL_SUMMARY"),
            }
            presets = connection.execute(text(
                "SELECT owner_id, name FROM knowledge_tag_preset"
            )).all()
            assert [(row[0], row[1]) for row in presets] == [(owner, "成长")]
            person_columns = _table_columns(connection, "person")
            for column in ("gender", "relationship", "birthday", "zodiac", "personality", "phone"):
                assert column in person_columns
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(text(
                    "UPDATE source_record SET memory_category = NULL WHERE id = :id"
                ), {"id": ids["daily"]})
        with pytest.raises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(text(
                    "UPDATE knowledge_item SET knowledge_type = 'QUOTE' WHERE id = :id"
                ), {"id": ids["book"]})
    finally:
        engine.dispose()


def test_0024_downgrade_restores_schema_without_crashing(db_path):
    run_alembic(db_path, revision="head")
    run_alembic(db_path, action="downgrade", revision="0023_r2_d_biography")
    engine = create_database_engine(db_path)
    try:
        with engine.connect() as connection:
            assert "memory_category" not in _table_columns(connection, "source_record")
            assert "gender" not in _table_columns(connection, "person")
            tables = connection.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_tag_preset'"
            )).all()
            assert tables == []
    finally:
        engine.dispose()
    run_alembic(db_path, revision=get_alembic_head())


def test_0024_upgrade_blocks_when_knowledge_jobs_are_pending(db_path):
    run_alembic(db_path, revision="0023_r2_d_biography")
    owner = "owner_r3_pending_job"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO app_user (id, status, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (owner, "ACTIVE", NOW, NOW),
        )
        info = conn.execute("PRAGMA table_info(analysis_job)").fetchall()
        payload = {
            "id": str(uuid.uuid4()), "owner_id": owner,
            "grant_id": str(uuid.uuid4()), "action": "KNOWLEDGE_ORGANIZE",
            "status": "QUEUED", "created_at": NOW, "updated_at": NOW,
        }
        for _cid, name, col_type, notnull, default, pk in info:
            if name in payload or not notnull or default is not None or pk:
                continue
            upper = (col_type or "").upper()
            if "CHAR" in upper or "TEXT" in upper or "VARCHAR" in upper:
                payload[name] = "x"
            elif "INT" in upper or "BOOL" in upper:
                payload[name] = 1
            elif "DATETIME" in upper or "DATE" in upper or "TIMESTAMP" in upper:
                payload[name] = NOW
            else:
                payload[name] = "x"
        keys = list(payload)
        conn.execute(
            f"INSERT INTO analysis_job ({', '.join(keys)}) VALUES ({', '.join('?' for _ in keys)})",
            [payload[key] for key in keys],
        )
        conn.commit()
    finally:
        conn.close()

    with pytest.raises(RuntimeError, match="0024 upgrade blocked"):
        run_alembic(db_path, revision=get_alembic_head())
    assert database_revision(db_path) == "0023_r2_d_biography"
