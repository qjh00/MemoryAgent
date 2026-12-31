from __future__ import annotations

from dataclasses import dataclass

MAX_ID_LENGTH = 128


class EventParseError(ValueError):
    """The event does not match the supported v2 message envelope."""


@dataclass(frozen=True, slots=True)
class FeishuMessageEvent:
    event_id: str
    app_id: str
    sender_open_id: str
    sender_type: str
    chat_id: str
    chat_type: str
    message_id: str
    message_type: str
    content_json: str

    def __post_init__(self) -> None:
        values = (
            self.event_id,
            self.app_id,
            self.sender_open_id,
            self.sender_type,
            self.chat_id,
            self.chat_type,
            self.message_id,
            self.message_type,
        )
        if any(
            not isinstance(value, str) or not value or len(value) > MAX_ID_LENGTH
            for value in values
        ):
            raise EventParseError("invalid event identifier")
        if not isinstance(self.content_json, str) or len(self.content_json) > 100_000:
            raise EventParseError("invalid message content envelope")
