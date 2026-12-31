from __future__ import annotations

from app.config import Settings


def gateway_identity(settings: Settings) -> tuple[str, str]:
    """Return the non-secret provider/model identity used by Web and Worker."""
    if settings.app_env == "test" or settings.model_runtime_mode != "real":
        return "fake", "fake-model"
    return "bailian", settings.model_name
