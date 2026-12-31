from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import CheckConstraint, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column, sessionmaker

from app.db.base import Base, UtcDateTime
from app.db.versioning import VersionConflictError, update_versioned


class SyntheticVersionedRow(Base):
    __tablename__ = "synthetic_versioned_row"
    __table_args__ = (CheckConstraint("version >= 1", name="ck_synthetic_version_min"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    content_version: Mapped[int] = mapped_column(nullable=False, default=1)
    version: Mapped[int] = mapped_column(nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)


def _create_table(engine) -> None:
    SyntheticVersionedRow.__table__.create(engine)


def test_stale_expected_version_cannot_overwrite_newer_value(
    db_engine, session_factory: sessionmaker[Session], owner_id: str
) -> None:
    _create_table(db_engine)
    entity_id = str(uuid.uuid4())
    with session_factory() as session:
        session.add(
            SyntheticVersionedRow(
                id=entity_id,
                owner_id=owner_id,
                title="initial",
                content_version=1,
                version=1,
                created_at=datetime.now().astimezone(),
                updated_at=datetime.now().astimezone(),
            )
        )
        session.commit()

    with session_factory() as first:
        updated = update_versioned(
            first,
            SyntheticVersionedRow,
            owner_id=owner_id,
            entity_id=entity_id,
            expected_version=1,
            values={"title": "first update"},
        )
        first.commit()
        assert updated.version == 2

    with session_factory() as stale:
        with pytest.raises(VersionConflictError):
            update_versioned(
                stale,
                SyntheticVersionedRow,
                owner_id=owner_id,
                entity_id=entity_id,
                expected_version=1,
                values={"title": "stale update"},
            )
        stale.rollback()

    with session_factory() as session:
        row = session.scalar(
            select(SyntheticVersionedRow).where(SyntheticVersionedRow.id == entity_id)
        )
        assert row is not None
        assert row.version == 2
        assert row.title == "first update"


def test_cross_owner_and_missing_entity_are_version_conflicts(
    db_engine, session_factory: sessionmaker[Session], owner_id: str
) -> None:
    _create_table(db_engine)
    entity_id = str(uuid.uuid4())
    with session_factory() as session:
        session.add(
            SyntheticVersionedRow(
                id=entity_id,
                owner_id=owner_id,
                title="initial",
                content_version=1,
                version=1,
                created_at=datetime.now().astimezone(),
                updated_at=datetime.now().astimezone(),
            )
        )
        session.commit()

    with session_factory() as session:
        with pytest.raises(VersionConflictError):
            update_versioned(
                session,
                SyntheticVersionedRow,
                owner_id=str(uuid.uuid4()),
                entity_id=entity_id,
                expected_version=1,
                values={"title": "forbidden"},
            )
        with pytest.raises(VersionConflictError):
            update_versioned(
                session,
                SyntheticVersionedRow,
                owner_id=owner_id,
                entity_id=str(uuid.uuid4()),
                expected_version=1,
                values={"title": "missing"},
            )


def test_additional_expected_content_version_is_atomic(
    db_engine, session_factory, owner_id
) -> None:
    _create_table(db_engine)
    with session_factory() as session:
        entity_id = str(uuid.uuid4())
        session.add(
            SyntheticVersionedRow(
                id=entity_id,
                owner_id=owner_id,
                title="initial",
                content_version=2,
                version=3,
                created_at=datetime.now().astimezone(),
                updated_at=datetime.now().astimezone(),
            )
        )
        session.commit()
        with pytest.raises(VersionConflictError):
            update_versioned(
                session,
                SyntheticVersionedRow,
                owner_id=owner_id,
                entity_id=entity_id,
                expected_version=3,
                values={"title": "must not win"},
                additional_expected={"content_version": 1},
            )
        session.rollback()

        updated = update_versioned(
            session,
            SyntheticVersionedRow,
            owner_id=owner_id,
            entity_id=entity_id,
            expected_version=3,
            values={"title": "expected content matched"},
            additional_expected={"content_version": 2},
        )
        session.commit()
        assert updated.version == 4
        assert updated.content_version == 2

    with session_factory() as session:
        with pytest.raises(ValueError):
            update_versioned(
                session,
                SyntheticVersionedRow,
                owner_id=owner_id,
                entity_id=entity_id,
                expected_version=4,
                values={"title": "bad condition"},
                additional_expected={"unknown_column": 1},
            )


@pytest.mark.parametrize(
    "protected_field", ["id", "owner_id", "version", "created_at", "updated_at"]
)
def test_protected_columns_cannot_be_mass_assigned(
    session_factory: sessionmaker[Session], owner_id: str, protected_field: str
) -> None:
    with session_factory() as session:
        with pytest.raises(ValueError, match="protected"):
            update_versioned(
                session,
                SyntheticVersionedRow,
                owner_id=owner_id,
                entity_id=str(uuid.uuid4()),
                expected_version=1,
                values={protected_field: "should-not-change"},
            )
