from __future__ import annotations

from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.db.base import utc_now

PROTECTED_VERSION_FIELDS = {"id", "owner_id", "version", "created_at", "updated_at"}


class VersionConflictError(RuntimeError):
    """版本过期、资源不存在或 owner 不匹配；调用方不得静默覆盖。"""


def update_versioned(
    session: Session,
    model: type,
    *,
    owner_id: str,
    entity_id: str,
    expected_version: int,
    values: dict[str, Any],
    additional_expected: dict[str, Any] | None = None,
) -> Any:
    if (
        not isinstance(expected_version, int)
        or isinstance(expected_version, bool)
        or expected_version < 1
    ):
        raise ValueError("expected_version must be a positive integer")
    protected = PROTECTED_VERSION_FIELDS & values.keys()
    if protected:
        raise ValueError(f"protected fields cannot be updated: {sorted(protected)}")
    if not values:
        raise ValueError("values must not be empty")

    allowed_columns = {column.name for column in model.__table__.columns}
    unknown = values.keys() - allowed_columns
    if unknown:
        raise ValueError(f"unknown update fields: {sorted(unknown)}")
    conditions = additional_expected or {}
    if not isinstance(conditions, dict):
        raise TypeError("additional_expected must be a mapping")
    unknown_conditions = conditions.keys() - allowed_columns
    if unknown_conditions:
        raise ValueError(f"unknown expected fields: {sorted(unknown_conditions)}")
    if "version" in conditions:
        raise ValueError("version is already controlled by expected_version")
    if "updated_at" not in allowed_columns or "version" not in allowed_columns:
        raise TypeError("model must have version and updated_at columns")

    now = utc_now()
    statement = update(model).where(
        model.id == entity_id,
        model.owner_id == owner_id,
        model.version == expected_version,
    )
    for field, expected in conditions.items():
        column = getattr(model, field)
        statement = statement.where(
            column.is_(None) if expected is None else column == expected
        )
    result = session.execute(
        statement.values(**values, version=expected_version + 1, updated_at=now)
    )
    if result.rowcount != 1:
        raise VersionConflictError(
            "version conflict, missing entity, or owner mismatch"
        )

    session.expire_all()
    return session.get(model, entity_id)
