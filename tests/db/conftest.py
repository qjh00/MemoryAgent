from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import create_database_engine

ROOT = Path(__file__).resolve().parents[2]
TEST_DB_DIR = ROOT / "data" / "test-dbs"


def run_alembic(db_path: Path, action: str = "upgrade", revision: str = "head") -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("prepend_sys_path", str(ROOT))
    config.attributes["db_path"] = str(db_path)
    if action == "upgrade":
        command.upgrade(config, revision)
    elif action == "downgrade":
        command.downgrade(config, revision)
    elif action == "current":
        command.current(config)
    else:
        raise ValueError(f"unsupported alembic action: {action}")


def get_alembic_head() -> str:
    """Return the current highest Alembic head revision string."""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    script = ScriptDirectory.from_config(config)
    heads = script.get_heads()
    return sorted(heads)[-1] if heads else ""


def database_revision(db_path: Path) -> str | None:
    """Return the persisted Alembic revision, never inferred from the target arg."""
    engine = create_database_engine(db_path)
    try:
        with engine.connect() as connection:
            if not engine.dialect.has_table(connection, "alembic_version"):
                return None
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()


@pytest.fixture
def db_path(request: pytest.FixtureRequest) -> Iterator[Path]:
    TEST_DB_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = "".join(char if char.isalnum() else "_" for char in request.node.name)[:60]
    path = TEST_DB_DIR / f"{safe_name}_{uuid.uuid4().hex}.sqlite3"
    yield path
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)


@pytest.fixture
def migrated_db_path(db_path: Path) -> Path:
    run_alembic(db_path)
    return db_path


@pytest.fixture
def db_engine(migrated_db_path: Path) -> Iterator[Engine]:
    engine = create_database_engine(migrated_db_path)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)


@pytest.fixture
def owner_id(session_factory: sessionmaker[Session]) -> str:
    from app.db.models import AppUser

    owner_id = str(uuid.uuid4())
    with session_factory() as session:
        session.add(AppUser(id=owner_id, display_name=None, status="ACTIVE"))
        session.commit()
    return owner_id
