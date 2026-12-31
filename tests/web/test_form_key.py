from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.web.records import _sign_form_key, _valid_form_key

NOW = 1797150000


def _request(secret: str, now: int = NOW):
    clock = lambda: datetime.fromtimestamp(now, tz=timezone.utc)
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                settings=SimpleNamespace(session_secret=secret),
                runtime=SimpleNamespace(clock=clock),
            )
        )
    )


def test_signed_form_key_validity_window_and_tamper_rejection() -> None:
    secret = "form-key-test-secret"
    key = "synthetic-form-key"
    signature = _sign_form_key(secret, key, NOW)

    assert len(signature) == 64
    assert signature != _sign_form_key(secret, "other-key", NOW)
    assert _valid_form_key(_request(secret), f"{NOW}.{key}.{signature}")
    assert _valid_form_key(_request(secret, NOW + 1800), f"{NOW}.{key}.{signature}")
    assert not _valid_form_key(_request(secret, NOW + 1801), f"{NOW}.{key}.{signature}")
    assert not _valid_form_key(_request(secret), f"{NOW}.{key}.tampered")
    assert not _valid_form_key(_request(secret), f"{NOW + 61}.{key}.{signature}")
