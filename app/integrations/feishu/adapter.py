from __future__ import annotations

from collections.abc import Mapping

from app.integrations.feishu.models import EventParseError, FeishuMessageEvent


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise EventParseError("missing event object")
    return value


def _required(parent: Mapping[str, object], key: str) -> str:
    value = parent.get(key)
    if not isinstance(value, str) or not value:
        raise EventParseError("missing required string field")
    return value


def parse_event_dict(raw: Mapping[str, object]) -> FeishuMessageEvent:
    """Parse only the documented im.message.receive_v1 v2 envelope.

    JSON content is deliberately kept as a string until authorization succeeds.
    """
    if raw.get("schema") != "2.0":
        raise EventParseError("unsupported event schema")
    header = _mapping(raw.get("header"))
    if header.get("event_type") != "im.message.receive_v1":
        raise EventParseError("unsupported event type")
    event = _mapping(raw.get("event"))
    sender = _mapping(event.get("sender"))
    sender_id = _mapping(sender.get("sender_id"))
    message = _mapping(event.get("message"))
    content = message.get("content")
    if not isinstance(content, str) or len(content) > 100_000:
        raise EventParseError("missing or oversized message content")
    # 只保留原始 content 字符串；授权通过后才由 message_renderer 解析 JSON。
    try:
        return FeishuMessageEvent(
            event_id=_required(header, "event_id"),
            app_id=_required(header, "app_id"),
            sender_open_id=_required(sender_id, "open_id"),
            sender_type=_required(sender, "sender_type"),
            chat_id=_required(message, "chat_id"),
            chat_type=_required(message, "chat_type"),
            message_id=_required(message, "message_id"),
            message_type=_required(message, "message_type"),
            content_json=content,
        )
    except EventParseError:
        raise
    except (KeyError, TypeError):
        raise EventParseError("invalid message envelope") from None
