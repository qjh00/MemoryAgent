from __future__ import annotations

from sqlalchemy import select

from app.jobs.models import AnalysisItem, AnalysisJob


class UnsupportedJobAction(RuntimeError):
    def __init__(self, action: str):
        self.action = action
        super().__init__("UNSUPPORTED_JOB_ACTION")


class ActionDispatcher:
    """Dispatch by the persisted grant/job action, never by request text or client input."""

    SUPPORTED = {"FACT_EXTRACT", "STYLE_REWRITE"}

    def __init__(self, session_factory, *, gateway=None, registry=None):
        self.session_factory = session_factory
        self.gateway = gateway
        self.registry = registry
        self._handlers = {}

    @property
    def gateway_identity(self) -> tuple[str, str] | None:
        if self.gateway is None:
            return None
        return self.gateway.provider, self.gateway.model

    def _handler(self, action: str):
        if action in self._handlers:
            return self._handlers[action]
        if action == "FACT_EXTRACT":
            from app.workflows.handler import FactAttemptHandler

            handler = FactAttemptHandler(
                self.session_factory, gateway=self.gateway, registry=self.registry
            )
        elif action == "STYLE_REWRITE":
            from app.styles.handler import StyleAttemptHandler

            handler = StyleAttemptHandler(
                self.session_factory, gateway=self.gateway, registry=self.registry
            )
        else:
            raise UnsupportedJobAction(action)
        self._handlers[action] = handler
        return handler

    def __call__(self, item: AnalysisItem, attempt_no: int, sink):
        with self.session_factory() as session:
            action = session.scalar(
                select(AnalysisJob.action).join(
                    AnalysisItem, AnalysisItem.job_id == AnalysisJob.id
                ).where(AnalysisItem.id == item.id)
            )
        if action not in self.SUPPORTED:
            raise UnsupportedJobAction(str(action))
        return self._handler(action)(item, attempt_no, sink)
