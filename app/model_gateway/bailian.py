from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import Settings
from app.model_gateway.base import (
    ErrorClass,
    ModelGatewayError,
    ModelRequest,
    ModelResponse,
)

CHAT_COMPLETIONS_PATH = "/chat/completions"


class BailianGateway:
    """百炼兼容 Chat Completions 的一次性薄适配器。

    不自动重试、不跟随重定向、不发送 response_format 或 tools。
    所有供应商正文和底层异常文字均不进入公开异常。
    """

    provider = "bailian"

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        if settings.app_env == "test":
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        if not settings.model_calls_enabled:
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        if settings.model_api_key is None or not settings.model_api_key.get_secret_value():
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        if not settings.model_base_url:
            raise ModelGatewayError(ErrorClass.SECURITY_BLOCKED)
        self.model = settings.model_name
        self._api_key = settings.model_api_key.get_secret_value()
        self._base_url = settings.model_base_url
        self._timeout = settings.model_timeout_seconds
        self._max_output_tokens = settings.model_max_output_tokens
        # O1 优化：复用长连接，避免每次 generate() 都新建 + 销毁 HTTP 客户端
        # httpx.Client 内置连接池（keep-alive）和 TLS session resume，
        # 6 条 item 的 job 里可节省 ~6×70ms ≈ 420ms 握手开销。
        # 当前 SingleWorker 单线程调用，httpx.Client 线程安全边界内。
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=self._timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def generate(self, request: ModelRequest) -> ModelResponse:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": request.system_instruction},
                {
                    "role": "user",
                    "content": json.dumps(
                        request.input_data,
                        ensure_ascii=False,
                        allow_nan=False,
                        separators=(",", ":"),
                    ),
                },
            ],
            "stream": False,
            "max_tokens": self._max_output_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            response = self._client.post(
                CHAT_COMPLETIONS_PATH,
                json=payload,
                headers=headers,
            )
        except httpx.ConnectTimeout:
            raise ModelGatewayError(ErrorClass.TRANSIENT) from None
        except httpx.ConnectError:
            raise ModelGatewayError(ErrorClass.TRANSIENT) from None
        except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout):
            raise ModelGatewayError(ErrorClass.UNKNOWN_OUTCOME) from None
        except (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError):
            raise ModelGatewayError(ErrorClass.UNKNOWN_OUTCOME) from None
        except httpx.HTTPError:
            raise ModelGatewayError(ErrorClass.UNKNOWN_OUTCOME) from None

        if response.status_code in {401, 403}:
            raise ModelGatewayError(ErrorClass.AUTH_ERROR)
        if response.status_code == 429 or response.status_code >= 500:
            raise ModelGatewayError(ErrorClass.TRANSIENT)
        if not 200 <= response.status_code < 300:
            raise ModelGatewayError(ErrorClass.REQUEST_REJECTED)

        try:
            data = response.json()
            return self._parse_success(data)
        except ModelGatewayError:
            raise
        except (ValueError, TypeError, KeyError, IndexError):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT) from None

    @staticmethod
    def _parse_success(data: Any) -> ModelResponse:
        if not isinstance(data, dict):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        first = choices[0]
        if not isinstance(first, dict):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        message = first.get("message")
        if not isinstance(message, dict):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)

        content = message.get("content")
        refusal = message.get("refusal")
        finish_reason = first.get("finish_reason")
        if content is not None and not isinstance(content, str):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        if refusal is not None and not isinstance(refusal, str):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        if finish_reason is not None and not isinstance(finish_reason, str):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)

        usage = data.get("usage")
        if usage is not None and not isinstance(usage, dict):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        usage = usage or {}
        if "prompt_tokens" in usage and (
            isinstance(usage["prompt_tokens"], bool)
            or not isinstance(usage["prompt_tokens"], int)
            or usage["prompt_tokens"] < 0
        ):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)
        if "completion_tokens" in usage and (
            isinstance(usage["completion_tokens"], bool)
            or not isinstance(usage["completion_tokens"], int)
            or usage["completion_tokens"] < 0
        ):
            raise ModelGatewayError(ErrorClass.INVALID_OUTPUT)

        try:
            return ModelResponse(
                content=content,
                refusal="refusal" if refusal is not None else None,
                finish_reason=finish_reason,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            )
        except ModelGatewayError:
            raise

    def close(self) -> None:
        """释放底层连接池。进程退出或 gateway 不再使用时必须调用。"""
        self._client.close()

    def __enter__(self) -> "BailianGateway":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
