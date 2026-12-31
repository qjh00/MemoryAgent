from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.db.base import new_uuid, utc_now
from app.idempotency.models import IdempotencyRecord

KEY_PATTERN = re.compile(r"^\S(?:.*\S)?$")
OWNER_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,36}$")
RESPONSE_REF_PATTERN = re.compile(r"^[A-Za-z0-9_.:/-]{1,256}$")
REQUEST_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class IdempotencyError(RuntimeError):
    pass


class IdempotencyKeyReusedError(IdempotencyError):
    """同一 owner 的幂等键被不同请求哈希复用。"""


class IdempotencyInProgressError(IdempotencyError):
    """相同请求仍在处理中，不应再次执行。"""


class IdempotencyNotFoundError(IdempotencyError):
    """记录不存在、owner 不匹配或当前状态不允许完成。"""


@dataclass(frozen=True)
class IdempotencyReservation:
    should_execute: bool
    record: IdempotencyRecord


def hash_request_body(body: bytes) -> str:
    if not isinstance(body, bytes):
        raise TypeError("request body must be bytes")
    return hashlib.sha256(body).hexdigest()


def _validate_key(key: str) -> None:
    if not isinstance(key, str) or not (1 <= len(key) <= 200) or not KEY_PATTERN.fullmatch(key):
        raise ValueError("idempotency_key must be 1-200 non-whitespace-boundary characters")


def _validate_owner(owner_id: str) -> None:
    if not isinstance(owner_id, str) or not OWNER_PATTERN.fullmatch(owner_id):
        raise ValueError("invalid owner_id")


def _validate_request_hash(request_hash: str) -> None:
    if not isinstance(request_hash, str) or not REQUEST_HASH_PATTERN.fullmatch(request_hash):
        raise ValueError("request_hash must be 64 lowercase hexadecimal characters")


def _validate_response_reference(response_body_ref: str | None) -> None:
    if response_body_ref is None:
        return
    if (
        not isinstance(response_body_ref, str)
        or not RESPONSE_REF_PATTERN.fullmatch(response_body_ref)
        or response_body_ref.startswith("/")
        or ".." in response_body_ref.split("/")
    ):
        raise ValueError("response_body_ref must be a safe relative resource reference")


class IdempotencyService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def find(self, owner_id: str, key: str) -> IdempotencyRecord | None:
        _validate_owner(owner_id)
        _validate_key(key)
        return self.session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.owner_id == owner_id,
                IdempotencyRecord.idempotency_key == key,
            )
        )

    def reserve(
        self,
        owner_id: str,
        key: str,
        request_hash: str,
        *,
        expires_at: datetime | None = None,
    ) -> IdempotencyReservation:
        _validate_owner(owner_id)
        _validate_key(key)
        _validate_request_hash(request_hash)
        if expires_at is not None and (
            expires_at.tzinfo is None or expires_at.utcoffset() is None
        ):
            raise ValueError("expires_at must be timezone-aware")

        now = utc_now()
        statement = (
            sqlite_insert(IdempotencyRecord)
            .values(
                id=new_uuid(),
                owner_id=owner_id,
                idempotency_key=key,
                request_hash=request_hash,
                state="IN_PROGRESS",
                expires_at=expires_at,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["owner_id", "idempotency_key"])
        )
        result = self.session.execute(statement)
        record = self.find(owner_id, key)
        if record is None:
            raise IdempotencyError("idempotency reservation could not be read")

        if record.request_hash != request_hash:
            raise IdempotencyKeyReusedError("idempotency key was already used by another request")
        if result.rowcount == 1:
            return IdempotencyReservation(should_execute=True, record=record)
        if record.state == "COMPLETED":
            return IdempotencyReservation(should_execute=False, record=record)
        raise IdempotencyInProgressError("a request with this idempotency key is in progress")

    def complete(
        self,
        owner_id: str,
        key: str,
        request_hash: str,
        *,
        response_status: int | None,
        response_body_ref: str | None,
    ) -> IdempotencyRecord:
        _validate_owner(owner_id)
        _validate_key(key)
        _validate_request_hash(request_hash)
        if response_status is not None and not (100 <= response_status <= 599):
            raise ValueError("response_status must be between 100 and 599")
        _validate_response_reference(response_body_ref)

        result = self.session.execute(
            update(IdempotencyRecord)
            .where(
                IdempotencyRecord.owner_id == owner_id,
                IdempotencyRecord.idempotency_key == key,
                IdempotencyRecord.request_hash == request_hash,
                IdempotencyRecord.state == "IN_PROGRESS",
            )
            .values(
                state="COMPLETED",
                response_status=response_status,
                response_body_ref=response_body_ref,
                updated_at=utc_now(),
            )
        )
        if result.rowcount != 1:
            raise IdempotencyNotFoundError(
                "idempotency record not found, owner mismatch, or already completed"
            )
        self.session.flush()
        record = self.find(owner_id, key)
        if record is None:
            raise IdempotencyNotFoundError("idempotency record disappeared after completion")
        return record
