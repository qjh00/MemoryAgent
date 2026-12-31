from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.db.types import UtcDateTime


class OwnerBinding(CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "owner_binding"
    __table_args__ = (CheckConstraint("id = 1", name="ck_owner_binding_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("app_user.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )


class OwnerCredential(UpdatedAtMixin, Base):
    __tablename__ = "owner_credential"

    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("app_user.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)


class AuthSession(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "auth_session"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_auth_session_expiry"),
        Index("ix_auth_session_owner_created", "owner_id", "created_at"),
        Index("ix_auth_session_expires_at", "expires_at"),
    )

    owner_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("app_user.id", ondelete="RESTRICT"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    csrf_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    privacy_unlocked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class LoginAttemptState(Base):
    __tablename__ = "login_attempt_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_login_attempt_singleton"),
        CheckConstraint(
            "consecutive_failures >= 0", name="ck_login_attempt_nonnegative"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False)
