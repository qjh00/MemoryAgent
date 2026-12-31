from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, URL, create_engine, event
from sqlalchemy.orm import sessionmaker

SQLITE_BUSY_TIMEOUT_MS = 5000


def _validate_filesystem_path(database_path: str | Path) -> Path:
    raw = str(database_path)
    if not raw.strip() or "://" in raw:
        raise ValueError("database_path must be a filesystem path, not a database URL")
    return Path(raw)


def create_database_engine(
    database_path: str | Path, *, sqlite_foreign_keys: bool = True
) -> Engine:
    path = _validate_filesystem_path(database_path)
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)

    database_url = URL.create(drivername="sqlite", database=path.as_posix())
    engine = create_engine(
        database_url,
        connect_args={"timeout": SQLITE_BUSY_TIMEOUT_MS / 1000},
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f"PRAGMA foreign_keys={'ON' if sqlite_foreign_keys else 'OFF'}")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
