from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import URL

from app.audit import models as audit_models  # noqa: F401
from app.budget import models as budget_models  # noqa: F401
from app.capture import models as capture_models  # noqa: F401
from app.grants import models as grant_models  # noqa: F401
from app.jobs import models as job_models  # noqa: F401
from app.config import ConfigurationError, Settings
from app.db import models as db_models  # noqa: F401
from app.db.base import Base
from app.db.session import create_database_engine
from app.idempotency import models as idempotency_models  # noqa: F401
from app.identity import models as identity_models  # noqa: F401
from app.workflows import models as workflow_models  # noqa: F401
from app.review import models as review_models  # noqa: F401
from app.exports import models as export_models  # noqa: F401
from app.knowledge import models as knowledge_models  # noqa: F401
from app.people import models as people_models  # noqa: F401
from app.styles import models as style_models  # noqa: F401
from app.biography import models as biography_models  # noqa: F401
from app.deletion import models as deletion_models  # noqa: F401

config = context.config
if config.config_file_name is not None and config.get_main_option("log_config"):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_path() -> str:
    explicit = config.attributes.get("db_path")
    if explicit is None:
        explicit = context.get_x_argument(as_dictionary=True).get("db_path")
    if explicit is not None:
        return str(explicit)
    try:
        return Settings.from_env().database_path
    except ConfigurationError as exc:
        raise RuntimeError("invalid database configuration for Alembic") from exc


def run_migrations_offline() -> None:
    database_url = URL.create(drivername="sqlite", database=_database_path())
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_database_engine(_database_path(), sqlite_foreign_keys=False)
    try:
        with engine.connect() as connection:
            is_sqlite = connection.dialect.name == "sqlite"
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
                if is_sqlite:
                    violations = connection.exec_driver_sql(
                        "PRAGMA foreign_key_check"
                    ).all()
                    if violations:
                        raise RuntimeError(
                            f"SQLite foreign_key_check failed: {len(violations)} violation(s)"
                        )
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
