from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.config import Settings
from app.integrations.feishu.models import FeishuMessageEvent


class AuthorizationReason(str, Enum):
    DISABLED = "DISABLED"
    WRONG_APP = "WRONG_APP"
    NON_USER_SENDER = "NON_USER_SENDER"
    WRONG_SENDER = "WRONG_SENDER"
    WRONG_CHAT = "WRONG_CHAT"
    NON_PRIVATE_CHAT = "NON_PRIVATE_CHAT"


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    reason: str


def authorize_event(
    settings: Settings, event: FeishuMessageEvent
) -> AuthorizationDecision | None:
    """Check every trust boundary before parsing or persisting message text."""
    if not settings.feishu_enabled:
        return AuthorizationDecision(AuthorizationReason.DISABLED.value)
    if event.app_id != settings.feishu_app_id:
        return AuthorizationDecision(AuthorizationReason.WRONG_APP.value)
    if event.sender_type != "user":
        return AuthorizationDecision(AuthorizationReason.NON_USER_SENDER.value)
    if event.sender_open_id != settings.feishu_allowed_open_id:
        return AuthorizationDecision(AuthorizationReason.WRONG_SENDER.value)
    if event.chat_id != settings.feishu_allowed_chat_id:
        return AuthorizationDecision(AuthorizationReason.WRONG_CHAT.value)
    if event.chat_type != "p2p":
        return AuthorizationDecision(AuthorizationReason.NON_PRIVATE_CHAT.value)
    return None
