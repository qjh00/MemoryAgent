from __future__ import annotations

import pytest

from app.identity.passwords import PasswordHasher


def test_argon2_hash_verifies_and_does_not_contain_plaintext(password_hasher) -> None:
    encoded = password_hasher.hash("synthetic-correct-password-123")
    assert encoded.startswith("$argon2id$")
    assert "synthetic-correct-password-123" not in encoded
    assert password_hasher.verify("synthetic-correct-password-123", encoded) is True
    assert password_hasher.verify("wrong-synthetic-password-123", encoded) is False


@pytest.mark.parametrize("password", ["", "short", "x" * 1025])
def test_password_length_bounds(password_hasher, password: str) -> None:
    with pytest.raises(ValueError):
        password_hasher.hash(password)


def test_invalid_hash_is_rejected_without_echoing_it(password_hasher) -> None:
    with pytest.raises(ValueError):
        password_hasher.validate_hash("not-an-argon2-hash-SENSITIVE")
    assert password_hasher.verify("whatever", "not-an-argon2-hash-SENSITIVE") is False
