from __future__ import annotations

import json

import pytest

from app.integrations.feishu.client import SDKReplyClient


class _Request:
    @classmethod
    def builder(cls):
        return _RequestBuilder()


class _RequestBuilder:
    def message_id(self, value):
        self.message_id = value
        return self

    def request_body(self, value):
        self.body = value
        return self

    def build(self):
        return self


class _Body:
    @classmethod
    def builder(cls):
        return _BodyBuilder()


class _BodyBuilder:
    def msg_type(self, value):
        self.msg_type = value
        return self

    def content(self, value):
        self.content = value
        return self

    def build(self):
        return self


class _MessageAPI:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def reply(self, request):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return self.response


class _Client:
    def __init__(self, api):
        self.im = type("IM", (), {"v1": type("V1", (), {"message": api})()})()


def _client(api):
    client = SDKReplyClient.__new__(SDKReplyClient)
    client._client = _Client(api)
    client._request_class = _Request
    client._body_class = _Body
    return client


def test_reply_text_sends_json_body_and_accepts_success():
    api = _MessageAPI(response=type("Response", (), {"success": lambda self: True})())
    client = _client(api)
    client.reply_text(message_id="om_synthetic", text="已保存 /records/1")

    request = api.calls[0]
    assert request.message_id == "om_synthetic"
    assert json.loads(request.body.content) == {"text": "已保存 /records/1"}


def test_platform_failure_raises_code_without_message_body():
    response = type(
        "Response", (), {
            "success": lambda self: False,
            "code": 429,
            "body": "sensitive response body must not be logged",
        }
    )()
    client = _client(_MessageAPI(response=response))
    secret_text = "不应出现在异常中的原话与令牌"
    with pytest.raises(RuntimeError, match="code=429") as caught:
        client.reply_text(message_id="om_synthetic", text=secret_text)
    assert secret_text not in str(caught.value)
    assert "sensitive response body" not in str(caught.value)


@pytest.mark.parametrize("error", [TimeoutError("synthetic timeout"), ConnectionError("synthetic disconnect")])
def test_transport_errors_propagate_to_outbox_without_swallowing(error):
    client = _client(_MessageAPI(error=error))
    with pytest.raises(type(error), match="synthetic"):
        client.reply_text(message_id="om_synthetic", text="合成回复")
