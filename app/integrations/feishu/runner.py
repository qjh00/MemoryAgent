from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from app.config import Settings
from app.integrations.feishu.handler import FeishuEventHandler


class LongConnection(Protocol):
    def start(self) -> None:
        """Blocking SDK event loop; tests replace this object."""


def run_long_connection(
    settings: Settings,
    handler_factory: Callable[[], FeishuEventHandler],
    *,
    connection_factory: Callable[[Settings, FeishuEventHandler], LongConnection],
) -> None:
    if not settings.feishu_enabled:
        raise ValueError("feishu is disabled")
    handler = handler_factory()
    connection = connection_factory(settings, handler)
    connection.start()


def build_sdk_connection(
    settings: Settings, handler: FeishuEventHandler
) -> LongConnection:
    """Construct the official SDK only for the explicit real entrypoint."""
    import lark_oapi as lark

    def on_message(data) -> None:
        # SDK 对象转换集中在此；测试直接覆盖 parse_event_dict 的字典契约。
        raw = lark.JSON.marshal(data)
        import json

        handler.handle_raw(json.loads(raw))

    event_handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_message)
        .build()
    )
    client = (
        lark.ws.Client(
            settings.feishu_app_id,
            settings.feishu_app_secret,
            event_handler=event_handler,
            log_level=lark.LogLevel.WARNING,
        )
    )
    return client
