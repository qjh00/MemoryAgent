from __future__ import annotations

import pytest

from tests.integrations.feishu.conftest import (
    SYNTHETIC_APP_ID,
    SYNTHETIC_CHAT_ID,
    SYNTHETIC_EVENT_ID,
    SYNTHETIC_MESSAGE_ID,
    SYNTHETIC_OPEN_ID,
)


def make_event(**changes):
    from app.integrations.feishu.models import FeishuMessageEvent

    values = {
        "event_id": SYNTHETIC_EVENT_ID,
        "app_id": SYNTHETIC_APP_ID,
        "sender_open_id": SYNTHETIC_OPEN_ID,
        "sender_type": "user",
        "chat_id": SYNTHETIC_CHAT_ID,
        "chat_type": "p2p",
        "message_id": SYNTHETIC_MESSAGE_ID,
        "message_type": "text",
        "content_json": '{"text":"合成记录"}',
    }
    values.update(changes)
    return FeishuMessageEvent(**values)


def test_authorized_private_user_event_passes(feishu_settings) -> None:
    from app.integrations.feishu.policy import AuthorizationReason, authorize_event

    assert authorize_event(feishu_settings, make_event()) is None
    assert AuthorizationReason.WRONG_APP.value == "WRONG_APP"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"app_id": "cli_other_app"}, "WRONG_APP"),
        ({"sender_open_id": "ou_other_person"}, "WRONG_SENDER"),
        ({"sender_type": "bot"}, "NON_USER_SENDER"),
        ({"chat_id": "oc_other_chat"}, "WRONG_CHAT"),
        ({"chat_type": "group"}, "NON_PRIVATE_CHAT"),
    ],
)
def test_unauthorized_events_have_specific_safe_reasons(
    feishu_settings, changes, reason
) -> None:
    from app.integrations.feishu.policy import authorize_event

    decision = authorize_event(feishu_settings, make_event(**changes))
    assert decision is not None
    assert decision.reason == reason


def test_disabled_entry_rejects_even_matching_event(feishu_settings) -> None:
    from app.integrations.feishu.policy import authorize_event

    settings = feishu_settings.model_copy(update={"feishu_enabled": False})
    decision = authorize_event(settings, make_event())
    assert decision is not None
    assert decision.reason == "DISABLED"
