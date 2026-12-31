from __future__ import annotations

import json

import pytest

from tests.integrations.feishu.conftest import (
    SYNTHETIC_APP_ID,
    SYNTHETIC_CHAT_ID,
    SYNTHETIC_EVENT_ID,
    SYNTHETIC_MESSAGE_ID,
    SYNTHETIC_OPEN_ID,
)


def raw_event(**overrides):
    event = {
        "schema": "2.0",
        "header": {
            "event_id": SYNTHETIC_EVENT_ID,
            "event_type": "im.message.receive_v1",
            "app_id": SYNTHETIC_APP_ID,
        },
        "event": {
            "sender": {
                "sender_type": "user",
                "sender_id": {"open_id": SYNTHETIC_OPEN_ID},
            },
            "message": {
                "message_id": SYNTHETIC_MESSAGE_ID,
                "chat_id": SYNTHETIC_CHAT_ID,
                "chat_type": "p2p",
                "message_type": "text",
                "content": json.dumps({"text": "  第一行\n第二行  "}, ensure_ascii=False),
            },
        },
    }
    for path, value in overrides.items():
        target = event
        parts = path.split("__")
        for part in parts[:-1]:
            target = target[part]
        if value is DELETE:
            del target[parts[-1]]
        else:
            target[parts[-1]] = value
    return event


DELETE = object()


def test_adapter_parses_official_v2_shape_without_changing_text() -> None:
    from app.integrations.feishu.adapter import parse_event_dict

    event = parse_event_dict(raw_event())
    assert event.event_id == SYNTHETIC_EVENT_ID
    assert event.message_id == SYNTHETIC_MESSAGE_ID
    assert event.content_json == '{"text": "  第一行\\n第二行  "}'
    from app.integrations.feishu.message_renderer import extract_text

    assert extract_text(event) == "  第一行\n第二行  "


@pytest.mark.parametrize(
    "overrides",
    [
        {"header__event_id": DELETE},
        {"header__app_id": 123},
        {"event__sender__sender_id__open_id": DELETE},
        {"event__message__message_id": ""},
        {"event__message__content": None},
        {"header__event_type": "other.event"},
        {"schema": "1.0"},
    ],
)
def test_malformed_or_wrong_event_shape_is_rejected(overrides) -> None:
    from app.integrations.feishu.adapter import EventParseError, parse_event_dict

    with pytest.raises(EventParseError):
        parse_event_dict(raw_event(**overrides))


@pytest.mark.sdk
def test_official_sdk_event_object_marshals_into_supported_shape() -> None:
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

    from app.integrations.feishu.adapter import parse_event_dict

    event_object = P2ImMessageReceiveV1(raw_event())
    marshaled = lark.JSON.marshal(event_object)
    parsed = parse_event_dict(json.loads(marshaled))
    assert parsed.message_id == SYNTHETIC_MESSAGE_ID
    assert parsed.event_id == SYNTHETIC_EVENT_ID


def test_non_text_content_is_reported_not_saved() -> None:
    from app.integrations.feishu.adapter import parse_event_dict
    from app.integrations.feishu.message_renderer import MessageTextError, extract_text

    event = parse_event_dict(
        raw_event(event__message__message_type="image", event__message__content="{}")
    )
    with pytest.raises(MessageTextError, match="UNSUPPORTED"):
        extract_text(event)
