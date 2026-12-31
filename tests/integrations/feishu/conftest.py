from __future__ import annotations

import io

import pytest

from tests.identity.conftest import *  # noqa: F401,F403

SYNTHETIC_APP_ID = "cli_synthetic_app"
SYNTHETIC_APP_SECRET = "synthetic-app-secret-only-0123456789"
SYNTHETIC_OPEN_ID = "ou_synthetic_owner"
SYNTHETIC_CHAT_ID = "oc_synthetic_private_chat"
SYNTHETIC_MESSAGE_ID = "om_synthetic_message_0001"
SYNTHETIC_EVENT_ID = "evt_synthetic_delivery_0001"


@pytest.fixture
def feishu_settings(identity_settings):
    return identity_settings.model_copy(
        update={
            "feishu_enabled": True,
            "feishu_app_id": SYNTHETIC_APP_ID,
            "feishu_app_secret": SYNTHETIC_APP_SECRET,
            "feishu_allowed_open_id": SYNTHETIC_OPEN_ID,
            "feishu_allowed_chat_id": SYNTHETIC_CHAT_ID,
            "feishu_workspace_base_url": "http://127.0.0.1:8000",
            "feishu_reply_enabled": True,
        }
    )


@pytest.fixture
def feishu_log_stream() -> io.StringIO:
    return io.StringIO()


class FakeReplyClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[dict[str, str]] = []
        self.fail = fail

    def reply_text(self, *, message_id: str, text: str) -> None:
        self.calls.append({"message_id": message_id, "text": text})
        if self.fail:
            raise RuntimeError("synthetic reply transport failure with secret-body")


@pytest.fixture
def reply_client() -> FakeReplyClient:
    return FakeReplyClient()
