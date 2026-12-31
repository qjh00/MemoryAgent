from __future__ import annotations

from typing import Protocol


class ReplyClient(Protocol):
    def reply_text(self, *, message_id: str, text: str) -> None:
        """Send a fixed text reply. Implementations must not log message bodies."""


class SDKReplyClient:
    """Official SDK adapter; imported only when the real entrypoint is started."""

    def __init__(self, app_id: str, app_secret: str) -> None:
        import lark_oapi as lark
        from lark_oapi.api.im.v1 import ReplyMessageRequest, ReplyMessageRequestBody

        self._client = (
            lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
        )
        self._request_class = ReplyMessageRequest
        self._body_class = ReplyMessageRequestBody

    def reply_text(self, *, message_id: str, text: str) -> None:
        import json

        request = (
            self._request_class.builder()
            .message_id(message_id)
            .request_body(
                self._body_class.builder()
                .msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .build()
            )
            .build()
        )
        response = self._client.im.v1.message.reply(request)
        if not response.success():
            # 不记录 response.body：其中可能含消息内容或平台标识。
            raise RuntimeError(f"feishu reply failed: code={response.code}")
