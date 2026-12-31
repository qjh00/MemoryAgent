from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AppUser
from app.db.session import create_database_engine


def test_each_connection_enforces_sqlite_pragmas(db_engine) -> None:
    with db_engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert connection.execute(text("PRAGMA busy_timeout")).scalar_one() == 5000
        assert connection.execute(text("PRAGMA journal_mode")).scalar_one().lower() == "wal"

    with db_engine.connect() as second_connection:
        assert second_connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
        assert second_connection.execute(text("PRAGMA busy_timeout")).scalar_one() == 5000


def test_utc_timestamp_round_trips_without_local_timezone_shift(
    session_factory: sessionmaker[Session],
) -> None:
    created = datetime(2026, 12, 12, 4, 30, tzinfo=timezone.utc)
    owner_id = str(uuid.uuid4())
    with session_factory() as session:
        session.add(AppUser(id=owner_id, status="ACTIVE", created_at=created, updated_at=created))
        session.commit()

    with session_factory() as session:
        loaded = session.get(AppUser, owner_id)
        assert loaded is not None
        assert loaded.created_at.tzinfo is not None
        assert loaded.created_at.astimezone(timezone.utc) == created


def test_transaction_rolls_back_all_uncommitted_writes(
    session_factory: sessionmaker[Session],
) -> None:
    owner_id = str(uuid.uuid4())
    with pytest.raises(RuntimeError, match="synthetic rollback"):
        with session_factory() as session:
            session.add(AppUser(id=owner_id, status="ACTIVE"))
            session.flush()
            raise RuntimeError("synthetic rollback")

    with session_factory() as session:
        assert session.get(AppUser, owner_id) is None


def test_audit_owner_foreign_key_is_enforced(
    session_factory: sessionmaker[Session],
) -> None:
    from app.audit.models import AuditLog

    with session_factory() as session:
        session.add(
            AuditLog(
                id=str(uuid.uuid4()),
                owner_id=str(uuid.uuid4()),
                actor_type="SYSTEM",
                action="TEST",
                entity_type="TEST",
                metadata_json={},
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_database_path_rejects_url_and_embedded_secret(db_path: Path) -> None:
    with pytest.raises(ValueError, match="filesystem path"):
        create_database_engine("sqlite:///memory-agent.sqlite3?password=SENSITIVE")

    engine = create_database_engine(db_path)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()
