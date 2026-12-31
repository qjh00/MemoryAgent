from __future__ import annotations

from app.config import Settings
from app.model_gateway.base import (
    CallStatus,
    ErrorClass,
    InMemoryModelCallMetadataSink,
    ModelCallMetadata,
    ModelCallMetadataSink,
    ModelGatewayError,
    ModelRequest,
    ModelResponse,
)
from app.model_gateway.calls import ModelCallService
from app.model_gateway.fake import FakeModelGateway, FakeOutput


def create_model_gateway(settings: Settings, *, transport=None):
    """test/fake 使用本地适配器；只有显式 real dev 配置才构造真实网关。"""
    from app.model_gateway.runtime import gateway_identity

    provider, _model = gateway_identity(settings)
    if provider == "fake":
        return FakeModelGateway()
    from app.model_gateway.bailian import BailianGateway

    return BailianGateway(settings, transport=transport)


__all__ = [
    "CallStatus",
    "ErrorClass",
    "FakeModelGateway",
    "FakeOutput",
    "InMemoryModelCallMetadataSink",
    "ModelCallMetadata",
    "ModelCallMetadataSink",
    "ModelCallService",
    "ModelGatewayError",
    "ModelRequest",
    "ModelResponse",
    "create_model_gateway",
]
