from __future__ import annotations

from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 1024


class PasswordHasher:
    def __init__(self, *, time_cost: int = 3, memory_cost: int = 65536, parallelism: int = 1) -> None:
        self._hasher = Argon2PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
        )
        self._dummy_hash: str | None = None

    @classmethod
    def for_tests(cls) -> "PasswordHasher":
        # 仅测试使用低参数，避免数百次登录测试重复消耗大量 CPU/内存。
        return cls(time_cost=1, memory_cost=1024, parallelism=1)

    def validate_password(self, password: str) -> None:
        if not isinstance(password, str) or not (
            MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH
        ):
            raise ValueError(
                f"password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters"
            )

    def hash(self, password: str) -> str:
        self.validate_password(password)
        return self._hasher.hash(password)

    def validate_hash(self, encoded_hash: str) -> None:
        if not isinstance(encoded_hash, str) or not encoded_hash.startswith("$argon2"):
            raise ValueError("invalid Argon2 password hash")
        try:
            # 用一个明确的合成探测值触发解析；合法哈希通常得到不匹配异常。
            self._hasher.verify(encoded_hash, "format-validation-only")
        except VerifyMismatchError:
            return
        except (VerificationError, InvalidHashError, ValueError, TypeError):
            raise ValueError("invalid Argon2 password hash") from None

    def verify(self, password: str, encoded_hash: str | None) -> bool:
        if not encoded_hash:
            self.verify_dummy(password)
            return False
        try:
            return self._hasher.verify(encoded_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    def verify_dummy(self, password: str) -> bool:
        # 无 owner 时仍执行一次 Argon2，避免明显跳过校验。
        if self._dummy_hash is None:
            self._dummy_hash = self.hash("dummy-password-for-timing-123")
        try:
            self._hasher.verify(self._dummy_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
        return False
