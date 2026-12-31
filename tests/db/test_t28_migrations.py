from __future__ import annotations

import shutil
import sqlite3
import uuid
from contextlib import closing

import pytest
from sqlalchemy import text

from app.db.session import create_database_engine
from tests.db.conftest import run_alembic

REVISION_0025 = "0025_r3_2_remove_knowledge_ai_links"
REVISION_0026 = "0026_r3_2_people_privacy_fields"
REMOVED_TABLES = ("knowledge_event_link", "knowledge_suggestion", "knowledge_similarity")
KEPT_TABLES = ("knowledge_item", "knowledge_tag", "knowledge_tag_preset")
RELATIONSHIP_CASES = (
    ("妈妈", "FAMILY"),
    ("男朋友", "PARTNER"),
    ("大学同学", "CLASSMATE"),
    ("班主任", "TEACHER"),
    ("同事", "COLLEAGUE"),
    ("客户", "BUSINESS"),
    ("邻居", "NEIGHBOR"),
    ("神秘关系", "OTHER"),
    ("", "UNKNOWN"),
    (None, "UNKNOWN"),
)


def test_db_0025_drops_deprecated_knowledge_tables_and_keeps_manual_tables(db_path):
    run_alembic(db_path, revision=REVISION_0025)
    engine = create_database_engine(db_path)
    try:
        with engine.connect() as connection:
            existing = {
                row[0]
                for row in connection.execute(text(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )).all()
            }
        for table in REMOVED_TABLES:
            assert table not in existing
        for table in KEPT_TABLES:
            assert table in existing
    finally:
        engine.dispose()


def test_db_0025_blocks_when_active_knowledge_job_exists(db_path):
    run_alembic(db_path, revision="0024_r3_ia_foundation")
    job_id = str(uuid.uuid4())

    with closing(sqlite3.connect(str(db_path))) as connection:
        with connection:
            connection.execute("PRAGMA foreign_keys=OFF")
            connection.execute(
                """
                INSERT INTO analysis_job (
                    id, owner_id, grant_id, action, provider, model,
                    schema_version, status, max_attempts, attempt_count,
                    initial_reserved_calls, initial_released_calls,
                    idempotency_key, request_hash, trace_id, lease_version,
                    available_at, cancel_requested, unknown_outcome,
                    created_at, updated_at
                ) VALUES (
                    ?, 'test-owner', 'test-grant', 'KNOWLEDGE_ORGANIZE',
                    'fake', 'fake-model', 'knowledge-suggestion-v2',
                    'RUNNING', 3, 1, 1, 0, ?, 'request-hash', 'trace-id',
                    0, '2026-12-28 12:00:00', 0, 0,
                    '2026-12-28 12:00:00', '2026-12-28 12:00:00'
                )
                """,
                (job_id, f"idempotency-{job_id}"),
            )

    with pytest.raises(RuntimeError, match="存在未完成或可重试的知识整理后台任务"):
        run_alembic(db_path, revision=REVISION_0025)

    with closing(sqlite3.connect(str(db_path))) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]

    assert "knowledge_event_link" in tables
    assert version == "0024_r3_ia_foundation"


def test_db_0021_leftover_batch_temp_person_is_cleaned_and_data_remains(db_path):
    run_alembic(db_path, revision="0020_r2_a_new_styles")
    person_id = str(uuid.uuid4())

    with closing(sqlite3.connect(str(db_path))) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO person (
                    id, owner_id, display_name, identity_status,
                    canonical_person_id, review_note, confirmed_at,
                    updated_at, created_at
                ) VALUES (?, 'test-owner', '正式人物', 'CONFIRMED', NULL, NULL, NULL, ?, ?)
                """,
                (person_id, "2026-12-01 12:00:00", "2026-12-01 12:00:00"),
            )
            connection.execute(
                """
                CREATE TABLE _alembic_tmp_person (
                    id VARCHAR(36) NOT NULL,
                    owner_id VARCHAR(36) NOT NULL,
                    display_name VARCHAR(100) NOT NULL,
                    identity_status VARCHAR(16) NOT NULL,
                    canonical_person_id VARCHAR(36),
                    review_note VARCHAR(300),
                    confirmed_at DATETIME,
                    updated_at DATETIME NOT NULL,
                    created_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT ck_person_status CHECK (
                        identity_status IN ('CANDIDATE','CONFIRMED','IGNORED','LATER')
                    )
                )
                """
            )

    run_alembic(db_path, revision=REVISION_0025)

    with closing(sqlite3.connect(str(db_path))) as connection:
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]
        temp_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_alembic_tmp_person'"
        ).fetchone()
        row = connection.execute(
            "SELECT display_name, canonical_person_id FROM person WHERE id = ?",
            (person_id,),
        ).fetchone()

    assert version == REVISION_0025
    assert temp_exists is None
    assert row == ("正式人物", None)


def test_db_0025_backup_restore_returns_pre_migration_rows(db_path, tmp_path):
    run_alembic(db_path, revision="0024_r3_ia_foundation")
    link_id = str(uuid.uuid4())
    with closing(sqlite3.connect(str(db_path))) as seed_connection:
        with seed_connection:
            seed_connection.execute("PRAGMA foreign_keys=OFF")
            seed_connection.execute(
                """
                INSERT INTO knowledge_event_link (
                    id, created_by, knowledge_item_id, archive_id,
                    source_record_id, owner_id, archive_version,
                    archive_hash, created_at
                ) VALUES (?, 'USER', ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    link_id,
                    "test-knowledge-item",
                    "test-archive",
                    "test-source-record",
                    "test-owner",
                    "test-archive-hash",
                    "2026-12-01 12:00:00",
                ),
            )

    backup_path = tmp_path / "before-0025.db"
    with closing(sqlite3.connect(str(db_path))) as source, closing(sqlite3.connect(str(backup_path))) as target:
        source.backup(target)

    run_alembic(db_path, revision=REVISION_0025)
    engine = create_database_engine(db_path)
    try:
        with engine.connect() as connection:
            tables = {
                row[0]
                for row in connection.execute(text(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )).all()
            }
            assert "knowledge_event_link" not in tables
    finally:
        engine.dispose()

    restored_path = tmp_path / "restored-before-0025.db"
    shutil.copy2(backup_path, restored_path)

    with closing(sqlite3.connect(str(restored_path))) as connection:
        row = connection.execute(
            "SELECT id FROM knowledge_event_link WHERE id = ?", (link_id,)
        ).fetchone()
        assert row == (link_id,)


def test_db_0026_adds_people_privacy_fields_and_backfills_relationship_category(db_path):
    run_alembic(db_path, revision=REVISION_0025)
    expected = {}

    with closing(sqlite3.connect(str(db_path))) as connection:
        with connection:
            for index, (relationship, category) in enumerate(RELATIONSHIP_CASES):
                person_id = f"person-{index}"
                expected[person_id] = (relationship, category)
                connection.execute(
                    """
                    INSERT INTO person (
                        id, owner_id, display_name, identity_status,
                        canonical_person_id, review_note, confirmed_at,
                        updated_at, created_at, gender, relationship,
                        birthday, zodiac, personality, phone
                    ) VALUES (
                        ?, 'test-owner', ?, 'CONFIRMED', NULL, NULL, NULL,
                        '2026-12-01 12:00:00', '2026-12-01 12:00:00',
                        '', ?, '', '', '', ''
                    )
                    """,
                    (person_id, f"人物{index}", relationship),
                )

    run_alembic(db_path, revision=REVISION_0026)

    with closing(sqlite3.connect(str(db_path))) as connection:
        version = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()[0]
        person_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(person)").fetchall()
        }
        session_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(auth_session)").fetchall()
        }
        rows = connection.execute(
            "SELECT id, relationship, relationship_category, nickname FROM person ORDER BY id"
        ).fetchall()

    assert version == REVISION_0026
    assert {"nickname", "relationship_category"} <= person_columns
    assert "privacy_unlocked_at" in session_columns
    assert rows == [
        (person_id, relationship, category, None)
        for person_id, (relationship, category) in sorted(expected.items())
    ]
