from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.jobs.models import ModelCall
from app.model_gateway.base import ModelCallMetadata


class DatabaseModelCallSink:
    """把 T07 不可变调用元数据关联到已预建的 job/item/attempt。

    Worker 已预建 `(item_id, attempt_no)`；Sink 只更新该次尝试，不保存正文。
    若元数据无法关联，必须显式失败，不能悄悄退化成“已记录”。
    """

    def __init__(self, session_factory: sessionmaker, item_id: str, attempt_no: int) -> None:
        self.session_factory = session_factory
        self.item_id = item_id
        self.attempt_no = attempt_no

    def __call__(self, metadata: ModelCallMetadata) -> None:
        with self.session_factory() as session:
            call = session.scalar(
                select(ModelCall).where(
                    ModelCall.item_id == self.item_id,
                    ModelCall.attempt_no == self.attempt_no,
                )
            )
            if call is None:
                raise LookupError("model attempt not found")
            call.call_id = metadata.call_id
            call.trace_id = metadata.trace_id
            call.provider = metadata.provider
            call.model = metadata.model
            call.prompt_id = metadata.prompt_id
            call.prompt_version = metadata.prompt_version
            call.prompt_sha256 = metadata.prompt_sha256
            call.schema_version = metadata.schema_version
            call.status = metadata.status.value
            call.error_class = metadata.error_class.value if metadata.error_class else None
            call.input_tokens = metadata.input_tokens
            call.output_tokens = metadata.output_tokens
            call.estimated_cost = metadata.estimated_cost
            call.currency = metadata.currency
            call.latency_ms = metadata.latency_ms
            call.started_at = metadata.started_at
            call.finished_at = metadata.finished_at
            session.commit()
