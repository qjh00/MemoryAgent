from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit.service import AuditService
from app.db.base import utc_now
from app.db.models import AppUser
from app.identity.models import (
    AuthSession,
    LoginAttemptState,
    OwnerBinding,
    OwnerCredential,
)
from app.identity.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    PasswordHasher,
)


class IdentityError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

OWNER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,36}$")
DEFAULT_OWNER_ID = "owner_local"


class OwnerInitializationError(ValueError):
    """owner 初始化输入或现有绑定不允许该操作。"""


@dataclass(frozen=True)
class InitializationResult:
    created: bool
    rotated: bool
    owner_id: str


@dataclass(frozen=True)
class AuthContext:
    owner_id: str
    session: AuthSession
    csrf_token: str | None = None


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validate_owner_id(owner_id: str) -> str:
    if not isinstance(owner_id, str) or not OWNER_ID_PATTERN.fullmatch(owner_id):
        raise ValueError("owner_id must be 1-36 safe characters")
    return owner_id


class IdentityService:
    def __init__(
        self,
        session: Session,
        *,
        clock: Callable[[], datetime] = utc_now,
        password_hasher: PasswordHasher | None = None,
        session_ttl_seconds: int = 604800,
        login_max_failures: int = 5,
        login_lock_seconds: int = 900,
        idle_lock_seconds: int = 10800,
    ) -> None:
        self.session = session
        self.clock = clock
        self.passwords = password_hasher or PasswordHasher()
        self.session_ttl = session_ttl_seconds
        self.login_max_failures = login_max_failures
        self.login_lock_seconds = login_lock_seconds
        self.idle_lock_seconds = idle_lock_seconds

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("clock must return timezone-aware datetime")
        return value

    def get_binding(self) -> OwnerBinding | None:
        return self.session.scalar(select(OwnerBinding).where(OwnerBinding.id == 1))

    def is_initialized(self) -> bool:
        return self.get_binding() is not None

    def initialize_owner(
        self,
        *,
        owner_id: str,
        password_hash: str,
        rotate_password: bool = False,
    ) -> InitializationResult:
        validate_owner_id(owner_id)
        self.passwords.validate_hash(password_hash)
        now = self._now()
        binding = self.get_binding()

        if binding is not None and binding.owner_id != owner_id:
            raise OwnerInitializationError("another owner is already bound")

        if binding is not None:
            credential = self.session.get(OwnerCredential, owner_id)
            if credential is None:
                raise OwnerInitializationError("bound owner credential is missing")
            if not rotate_password:
                return InitializationResult(False, False, owner_id)
            credential.password_hash = password_hash
            credential.updated_at = now
            self.session.execute(
                update(AuthSession)
                .where(AuthSession.owner_id == owner_id, AuthSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            AuditService(self.session).record(
                owner_id=owner_id,
                actor_type="SYSTEM",
                action="PASSWORD_ROTATED",
                entity_type="OWNER",
                entity_id=owner_id,
            )
            self.session.flush()
            return InitializationResult(False, True, owner_id)

        owner = self.session.get(AppUser, owner_id)
        if owner is None:
            owner = AppUser(id=owner_id, status="ACTIVE", created_at=now, updated_at=now)
            self.session.add(owner)
        elif owner.status != "ACTIVE":
            raise OwnerInitializationError("owner account is disabled")

        self.session.add(OwnerBinding(id=1, owner_id=owner_id, created_at=now, updated_at=now))
        self.session.add(OwnerCredential(owner_id=owner_id, password_hash=password_hash, updated_at=now))
        self.session.flush()
        AuditService(self.session).record(
            owner_id=owner_id,
            actor_type="SYSTEM",
            action="OWNER_INITIALIZED",
            entity_type="OWNER",
            entity_id=owner_id,
        )
        self.session.flush()
        return InitializationResult(True, False, owner_id)

    def verify_credentials(self, password: str) -> str | None:
        binding = self.get_binding()
        if binding is None:
            self.passwords.verify_dummy(password)
            return None
        credential = self.session.get(OwnerCredential, binding.owner_id)
        if credential is None:
            self.passwords.verify_dummy(password)
            return None
        if not self.passwords.verify(password, credential.password_hash):
            return None
        owner = self.session.get(AppUser, binding.owner_id)
        if owner is None or owner.status != "ACTIVE":
            return None
        return binding.owner_id

    def login_lock(self) -> tuple[datetime | None, int]:
        state = self.session.get(LoginAttemptState, 1)
        now = self._now()
        if state is None:
            return None, 0
        if state.locked_until is not None and state.locked_until > now:
            return state.locked_until, state.consecutive_failures
        return None, state.consecutive_failures

    def record_failed_login(self) -> tuple[bool, datetime | None]:
        now = self._now()
        state = self.session.get(LoginAttemptState, 1)
        if state is None:
            state = LoginAttemptState(
                id=1,
                consecutive_failures=0,
                locked_until=None,
                updated_at=now,
            )
            self.session.add(state)

        # 锁定期过后的失败开启新一轮，而不是继承旧计数。
        if state.locked_until is not None and state.locked_until <= now:
            state.consecutive_failures = 0
            state.locked_until = None
        state.consecutive_failures += 1
        state.updated_at = now
        locked = state.consecutive_failures >= self.login_max_failures
        if locked:
            state.locked_until = now + timedelta(seconds=self.login_lock_seconds)
        self.session.flush()
        return locked, state.locked_until

    def clear_login_failures(self) -> None:
        state = self.session.get(LoginAttemptState, 1)
        if state is not None:
            state.consecutive_failures = 0
            state.locked_until = None
            state.updated_at = self._now()
            self.session.flush()

    def create_session(self, owner_id: str) -> tuple[str, str, AuthSession]:
        now = self._now()
        session_token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        record = AuthSession(
            id=secrets.token_hex(16),
            owner_id=owner_id,
            token_hash=hash_token(session_token),
            csrf_token_hash=hash_token(csrf_token),
            created_at=now,
            expires_at=now + timedelta(seconds=self.session_ttl),
            revoked_at=None,
            last_seen_at=now,
        )
        self.session.add(record)
        self.session.flush()
        return session_token, csrf_token, record

    def _session_by_token(self, token: str) -> AuthSession | None:
        if not token or len(token) > 256:
            return None
        return self.session.scalar(
            select(AuthSession).where(AuthSession.token_hash == hash_token(token))
        )

    def authenticate_session(
        self,
        token: str,
        *,
        csrf_token: str | None = None,
    ) -> AuthContext | None:
        record = self._session_by_token(token)
        if record is None:
            return None
        now = self._now()
        if record.revoked_at is not None or record.expires_at <= now:
            return None
        binding = self.get_binding()
        if binding is None or binding.owner_id != record.owner_id:
            return None
        owner = self.session.get(AppUser, record.owner_id)
        if owner is None or owner.status != "ACTIVE":
            if record.revoked_at is None:
                record.revoked_at = now
                self.session.flush()
            return None
        if csrf_token is not None:
            if not hmac.compare_digest(
                record.csrf_token_hash, hash_token(csrf_token)
            ):
                return None
        return AuthContext(owner_id=record.owner_id, session=record)

    def is_idle_locked(self, record: AuthSession, now: datetime | None = None) -> bool:
        current = now or self._now()
        last_active = record.last_seen_at or record.created_at
        return current - last_active >= timedelta(seconds=self.idle_lock_seconds)

    def touch_session(self, record: AuthSession, now: datetime | None = None) -> None:
        # 只修改 ORM 状态；由请求的业务事务或 GET 的显式提交统一持久化。
        record.last_seen_at = now or self._now()

    def unlock_session(self, record: AuthSession) -> None:
        record.last_seen_at = self._now()
        self.session.flush()

    def mark_privacy_unlocked(self, record: AuthSession) -> None:
        record.privacy_unlocked_at = self._now()
        self.session.flush()

    def lock_privacy(self, record: AuthSession) -> None:
        record.privacy_unlocked_at = None
        self.session.flush()

    def validate_csrf(self, token: str, csrf_token: str | None) -> bool:
        if not token or not csrf_token:
            return False
        record = self._session_by_token(token)
        if record is None:
            return False
        return hmac.compare_digest(record.csrf_token_hash, hash_token(csrf_token))

    def revoke_session(self, token: str) -> None:
        record = self._session_by_token(token)
        if record is not None and record.revoked_at is None:
            record.revoked_at = self._now()
            self.session.flush()

    def revoke_all_sessions(self, owner_id: str) -> None:
        self.session.execute(
            update(AuthSession)
            .where(AuthSession.owner_id == owner_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=self._now())
        )

    def change_password(
        self,
        owner_id: str,
        *,
        current_session_id: str,
        current_password: str,
        new_password: str,
    ) -> None:
        if self.login_lock()[0] is not None:
            raise IdentityError("LOGIN_LOCKED")
        verified_owner = self.verify_credentials(current_password)
        if verified_owner is None or verified_owner != owner_id:
            self.record_failed_login()
            AuditService(self.session).record(
                owner_id=owner_id,
                actor_type="USER",
                action="PASSWORD_CHANGE_FAILED",
                entity_type="OWNER",
                entity_id=owner_id,
                metadata={"retryable": True},
            )
            self.session.flush()
            raise IdentityError("CURRENT_PASSWORD_INVALID")
        if not isinstance(new_password, str) or not (
            MIN_PASSWORD_LENGTH <= len(new_password) <= MAX_PASSWORD_LENGTH
        ):
            raise IdentityError("PASSWORD_POLICY_INVALID")
        if new_password == current_password:
            raise IdentityError("PASSWORD_UNCHANGED")
        credential = self.session.get(OwnerCredential, owner_id)
        if credential is None:
            raise IdentityError("CREDENTIAL_MISSING")
        now = self._now()
        credential.password_hash = self.passwords.hash(new_password)
        credential.updated_at = now
        self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.owner_id == owner_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.id != current_session_id,
            )
            .values(revoked_at=now)
        )
        self.clear_login_failures()
        AuditService(self.session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="PASSWORD_CHANGED",
            entity_type="OWNER",
            entity_id=owner_id,
        )
        self.session.flush()
