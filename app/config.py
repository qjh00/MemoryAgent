from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

try:
    from dotenv import load_dotenv as _load_dotenv

    _DOTENV_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    _DOTENV_AVAILABLE = False

from app.analysis_limits import (
    Q07_OUTPUT_TOKENS_PER_CALL,
    Q07_RECORD_MAX_CHARS,
    Q07_REQUEST_TIMEOUT_SECONDS,
)

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
)

AppEnv = Literal["dev", "test", "staging", "prod"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
ModelRuntimeMode = Literal["fake", "real"]

_MODEL_BY_ENV: dict[AppEnv, str] = {
    "dev": "qwen3.8-flash",
    "test": "fake-model",
    "staging": "qwen3.8-flash",
    "prod": "qwen3.8-flash",
}


class ConfigurationError(RuntimeError):
    """安全配置无效；消息只允许包含字段名和通用规则。"""


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)

    app_env: AppEnv
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    log_level: LogLevel = "INFO"
    database_path: str = "data/memory-agent.sqlite3"
    backup_secondary_root: str | None = None
    model_name: str
    model_runtime_mode: ModelRuntimeMode = "fake"
    model_calls_enabled: bool = False
    model_api_key: SecretStr | None = None
    model_base_url: str | None = None
    # Q07 于 2026-12-14 批准 60 秒；2026-12-18 phase9-heldout 3 案精确卡在 60s 边界（F09/F14/F16），
    # 放宽到 90s 覆盖 API 尾部抖动。2026-12-19 T24 重跑 F09/F16 仍超时，但 120s 均成功（实际 52.9s/62.1s），
    # 确认 90s 不足以覆盖网络抖动；默认 120s，上限也保持 120s。
    model_timeout_seconds: int = Field(default=120, ge=1, le=120)
    model_max_output_tokens: int = Field(
        default=Q07_OUTPUT_TOKENS_PER_CALL, ge=1, le=32768
    )
    # v0.3 Worker autostart: Web lifespan 内启动轻量轮询器。
    # 默认关闭；dev/test 可显式开启，prod 默认关闭（防止多实例重复派发）。
    worker_autostart: bool = False
    worker_poll_interval_seconds: int = Field(default=15, ge=5, le=300)
    # T24: 日志文件清理保留天数。默认 90 天，测试环境可设更小值加速验证。
    log_file_retention_days: int = Field(default=90, ge=1, le=365)
    session_secret: str | None = None
    session_ttl_seconds: int = Field(default=604800, ge=300, le=2592000)
    idle_lock_seconds: int = Field(default=10800, ge=60, le=86400)
    cookie_secure: bool
    login_max_failures: int = Field(default=5, ge=3, le=20)
    login_lock_seconds: int = Field(default=900, ge=60, le=86400)
    record_max_chars: int = Field(default=Q07_RECORD_MAX_CHARS, ge=1, le=100000)
    inbox_page_size: int = Field(default=50, ge=1, le=100)
    feishu_enabled: bool = False
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_allowed_open_id: str | None = None
    feishu_allowed_chat_id: str | None = None
    feishu_workspace_base_url: str = "http://127.0.0.1:8000"
    feishu_reply_enabled: bool = True

    @field_validator("feishu_workspace_base_url")
    @classmethod
    def validate_workspace_base_url(cls, value: str) -> str:
        try:
            url = AnyHttpUrl(value)
        except ValidationError:
            raise ValueError("invalid feishu_workspace_base_url") from None
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("invalid feishu_workspace_base_url")
        return str(url).rstrip("/")

    @field_validator("model_base_url")
    @classmethod
    def validate_model_base_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        try:
            url = AnyHttpUrl(value)
        except ValidationError:
            raise ValueError("invalid model_base_url") from None
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("invalid model_base_url")
        host = (url.host or "").lower()
        loopback = host in {"127.0.0.1", "::1", "localhost"}
        if url.scheme != "https" and not (url.scheme == "http" and loopback):
            raise ValueError("invalid model_base_url")
        return str(url).rstrip("/")

    @property
    def docs_enabled(self) -> bool:
        return self.app_env in {"dev", "test"}

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        # 仅 dev/test 环境自动加载 .env，避免 prod 意外带入秘密。
        # override=False：os.environ 已显式设置的变量不会被 .env 覆盖。
        # _DOTENV_AVAILABLE=False 时优雅降级（python-dotenv 未装）。
        source = os.environ if environ is None else environ
        # 先读 APP_ENV，再决定要不要加载 .env（prod 不加载）
        _pre_env = source.get("APP_ENV", "dev")
        if environ is None and _DOTENV_AVAILABLE and _pre_env in {"dev", "test"}:
            dotenv_path = Path(__file__).resolve().parents[1] / ".env"
            _load_dotenv(dotenv_path=dotenv_path, override=False)

        raw_env = source.get("APP_ENV", "dev")
        if raw_env not in _MODEL_BY_ENV:
            raise ConfigurationError("CONFIG_VALIDATION_ERROR: invalid APP_ENV")
        app_env: AppEnv = raw_env  # type: ignore[assignment]

        session_secret = source.get("MEMORY_AGENT_SESSION_SECRET") or None
        if app_env in {"staging", "prod"} and (
            session_secret is None or len(session_secret) < 32
        ):
            raise ConfigurationError(
                "SESSION_SECRET_INVALID: staging/prod requires at least 32 characters"
            )

        database_path = source.get("MEMORY_AGENT_DATABASE_PATH", "data/memory-agent.sqlite3")
        if not database_path.strip() or "://" in database_path:
            raise ConfigurationError(
                "CONFIG_VALIDATION_ERROR: invalid database_path; expected filesystem path"
            )

        backup_secondary_root = source.get("MEMORY_AGENT_BACKUP_SECONDARY_ROOT") or None
        if backup_secondary_root is not None and not backup_secondary_root.strip():
            backup_secondary_root = None
        if backup_secondary_root is not None and "://" in backup_secondary_root:
            raise ConfigurationError(
                "CONFIG_VALIDATION_ERROR: invalid backup_secondary_root"
            )

        raw_cookie_secure = source.get("MEMORY_AGENT_COOKIE_SECURE")
        if raw_cookie_secure is None or raw_cookie_secure == "":
            cookie_secure = app_env in {"staging", "prod"}
        elif raw_cookie_secure.strip().lower() in {"true", "1", "yes", "on"}:
            cookie_secure = True
        elif raw_cookie_secure.strip().lower() in {"false", "0", "no", "off"}:
            cookie_secure = False
        else:
            raise ConfigurationError("CONFIG_VALIDATION_ERROR: invalid cookie_secure")
        if app_env in {"staging", "prod"} and not cookie_secure:
            raise ConfigurationError(
                "CONFIG_VALIDATION_ERROR: invalid cookie_secure; staging/prod requires true"
            )

        boolean_fields = {
            "feishu_enabled": "MEMORY_AGENT_FEISHU_ENABLED",
            "feishu_reply_enabled": "MEMORY_AGENT_FEISHU_REPLY_ENABLED",
            # v0.3 Worker autostart 默认 false；dev/test 可显式开启，prod 不自动开。
            "worker_autostart": "MEMORY_AGENT_WORKER_AUTOSTART",
        }
        parsed_booleans: dict[str, bool] = {}
        for field, variable in boolean_fields.items():
            raw = source.get(variable)
            if raw is None or raw.strip() == "":
                parsed_booleans[field] = field == "feishu_reply_enabled"
            elif raw.strip().lower() in {"true", "1", "yes", "on"}:
                parsed_booleans[field] = True
            elif raw.strip().lower() in {"false", "0", "no", "off"}:
                parsed_booleans[field] = False
            else:
                raise ConfigurationError(f"CONFIG_VALIDATION_ERROR: invalid {field}")

        feishu_values = {
            "feishu_app_id": (source.get("MEMORY_AGENT_FEISHU_APP_ID") or "").strip() or None,
            "feishu_app_secret": source.get("MEMORY_AGENT_FEISHU_APP_SECRET") or None,
            "feishu_allowed_open_id": (
                source.get("MEMORY_AGENT_FEISHU_ALLOWED_OPEN_ID") or ""
            ).strip() or None,
            "feishu_allowed_chat_id": (
                source.get("MEMORY_AGENT_FEISHU_ALLOWED_CHAT_ID") or ""
            ).strip() or None,
        }
        if parsed_booleans["feishu_enabled"]:
            missing = sorted(name for name, value in feishu_values.items() if not value)
            if missing:
                raise ConfigurationError(
                    "CONFIG_VALIDATION_ERROR: feishu_enabled requires " + ", ".join(missing)
                )

        raw_runtime_mode = (
            source.get("MODEL_RUNTIME_MODE")
            or source.get("MEMORY_AGENT_MODEL_RUNTIME_MODE")
            or ""
        ).strip().lower()
        if not raw_runtime_mode:
            raw_runtime_mode = "fake"
        if raw_runtime_mode not in {"fake", "real"}:
            raise ConfigurationError("CONFIG_VALIDATION_ERROR: invalid model_runtime_mode")
        if app_env == "test":
            raw_runtime_mode = "fake"
        if raw_runtime_mode == "real" and app_env != "dev":
            raise ConfigurationError(
                "CONFIG_VALIDATION_ERROR: real model runtime is only allowed in dev"
            )
        # dev 环境默认强制 fake，防止用户机器上残留的全局真实模型变量
        # （MODEL_RUNTIME_MODE=real + API Key）被 demo-init / 手工测试误触。
        # 只有显式设置 MEMORY_AGENT_EXPLICIT_REAL_CALLS=true 才允许 real 模式。
        if app_env == "dev" and raw_runtime_mode == "real":
            explicit_real = (
                source.get("MEMORY_AGENT_EXPLICIT_REAL_CALLS", "")
                .strip().lower() in {"true", "1", "yes", "on"}
            )
            if not explicit_real:
                import sys as _sys
                print(
                    "[MEMORY_AGENT] dev env: MODEL_RUNTIME_MODE=real overridden to fake. "
                    "To enable real model calls, set MEMORY_AGENT_EXPLICIT_REAL_CALLS=true "
                    "in addition to real mode + key + calls_enabled.",
                    file=_sys.stderr,
                )
                raw_runtime_mode = "fake"
        model_name = _MODEL_BY_ENV[app_env]
        if raw_runtime_mode == "real":
            model_name = (source.get("MODEL_NAME") or source.get("MEMORY_AGENT_MODEL_NAME") or "").strip()
            if not model_name or not (1 <= len(model_name) <= 120):
                raise ConfigurationError("CONFIG_VALIDATION_ERROR: invalid model_name")
            calls_enabled = (
                source.get("MODEL_CALLS_ENABLED") or source.get("MEMORY_AGENT_MODEL_CALLS_ENABLED") or ""
            ).strip().lower()
            if calls_enabled not in {"true", "1", "yes", "on"}:
                raise ConfigurationError(
                    "MODEL_REAL_CONFIG_REQUIRED: model_calls_enabled"
                )
            api_key = source.get("MODEL_API_KEY") or source.get("DASHSCOPE_API_KEY") or source.get("MEMORY_AGENT_MODEL_API_KEY")
            if not api_key:
                raise ConfigurationError("MODEL_REAL_CONFIG_REQUIRED: model_api_key")
            base_url = source.get("MODEL_BASE_URL") or source.get("MEMORY_AGENT_MODEL_BASE_URL")
            if not (base_url or "").strip():
                raise ConfigurationError("MODEL_REAL_CONFIG_REQUIRED: model_base_url")

        raw_values: dict[str, object] = {
            "app_env": app_env,
            "host": source.get("MEMORY_AGENT_HOST", "127.0.0.1"),
            "port": source.get("MEMORY_AGENT_PORT", "8000"),
            "log_level": source.get("MEMORY_AGENT_LOG_LEVEL", "INFO").upper(),
            "database_path": database_path,
            "backup_secondary_root": backup_secondary_root,
            "model_name": model_name,
            "model_runtime_mode": raw_runtime_mode,
            "model_calls_enabled": source.get("MODEL_CALLS_ENABLED") or source.get("MEMORY_AGENT_MODEL_CALLS_ENABLED") or "false",
            "model_api_key": source.get("MODEL_API_KEY") or source.get("DASHSCOPE_API_KEY") or source.get("MEMORY_AGENT_MODEL_API_KEY") or None,
            "model_base_url": source.get("MODEL_BASE_URL") or source.get("MEMORY_AGENT_MODEL_BASE_URL") or None,
            "model_timeout_seconds": source.get("MODEL_TIMEOUT_SECONDS", "90"),
            "model_max_output_tokens": source.get(
                "MODEL_MAX_OUTPUT_TOKENS", str(Q07_OUTPUT_TOKENS_PER_CALL)
            ),
            "worker_poll_interval_seconds": source.get(
                "MEMORY_AGENT_WORKER_POLL_INTERVAL_SECONDS", "15"
            ),
            # T24: 日志文件清理保留天数（默认 90 天）
            "log_file_retention_days": source.get(
                "MEMORY_AGENT_LOG_RETENTION_DAYS", "90"
            ),
            "session_secret": session_secret,
            "session_ttl_seconds": source.get("MEMORY_AGENT_SESSION_TTL_SECONDS", "604800"),
            "idle_lock_seconds": source.get("MEMORY_AGENT_IDLE_LOCK_SECONDS", "10800"),
            "cookie_secure": cookie_secure,
            "login_max_failures": source.get("MEMORY_AGENT_LOGIN_MAX_FAILURES", "5"),
            "login_lock_seconds": source.get("MEMORY_AGENT_LOGIN_LOCK_SECONDS", "900"),
            "record_max_chars": source.get("MEMORY_AGENT_RECORD_MAX_CHARS", "20000"),
            "inbox_page_size": source.get("MEMORY_AGENT_INBOX_PAGE_SIZE", "50"),
            **parsed_booleans,
            **feishu_values,
            "feishu_workspace_base_url": source.get(
                "MEMORY_AGENT_FEISHU_WORKSPACE_BASE_URL", "http://127.0.0.1:8000"
            ),
        }
        try:
            return cls.model_validate(raw_values)
        except ValidationError as exc:
            fields = sorted({".".join(str(part) for part in error["loc"]) for error in exc.errors()})
            raise ConfigurationError(
                f"CONFIG_VALIDATION_ERROR: invalid fields {', '.join(fields)}"
            ) from None
