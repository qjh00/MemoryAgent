from __future__ import annotations

import pytest

from app.config import ConfigurationError, Settings


def test_model_mapping_matches_owner_2026_12_14_choice_and_calls_default_off() -> None:
    assert Settings.from_env({"APP_ENV": "dev"}).model_name == "qwen3.8-flash"
    assert Settings.from_env({"APP_ENV": "staging", "MEMORY_AGENT_SESSION_SECRET": "s" * 32}).model_name == "qwen3.8-flash"
    assert Settings.from_env({"APP_ENV": "prod", "MEMORY_AGENT_SESSION_SECRET": "s" * 32}).model_name == "qwen3.8-flash"
    test_settings = Settings.from_env({"APP_ENV": "test"})
    assert test_settings.model_name == "fake-model"
    assert test_settings.model_calls_enabled is False


def test_host_port_and_log_level_defaults() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.log_level == "INFO"


@pytest.mark.parametrize("value", ["unknown", "production", ""])
def test_invalid_environment_is_rejected_without_echoing_value(value: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({"APP_ENV": value})
    assert "CONFIG_VALIDATION_ERROR" in str(caught.value)
    if value:
        assert value not in str(caught.value)


@pytest.mark.parametrize("port", ["0", "65536", "not-a-number"])
def test_invalid_port_is_rejected(port: str) -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env({"APP_ENV": "test", "MEMORY_AGENT_PORT": port})


def test_invalid_log_level_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env({"APP_ENV": "test", "MEMORY_AGENT_LOG_LEVEL": "VERBOSE"})


def test_prod_requires_session_secret() -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env({"APP_ENV": "prod"})


def test_staging_rejects_short_secret_without_echoing_it() -> None:
    short_secret = "SHORT_SECRET_SENSITIVE_VALUE"
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({"APP_ENV": "staging", "MEMORY_AGENT_SESSION_SECRET": short_secret})
    assert short_secret not in str(caught.value)
    assert "SESSION_SECRET_INVALID" in str(caught.value)


def test_prod_accepts_secret_of_minimum_length() -> None:
    settings = Settings.from_env({"APP_ENV": "prod", "MEMORY_AGENT_SESSION_SECRET": "x" * 32})
    assert settings.app_env == "prod"
    assert settings.docs_enabled is False


def test_database_path_defaults_to_ignored_local_data_directory() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.database_path == "data/memory-agent.sqlite3"


def test_database_path_accepts_filesystem_path() -> None:
    settings = Settings.from_env(
        {"APP_ENV": "test", "MEMORY_AGENT_DATABASE_PATH": "data/test-dbs/synthetic.sqlite3"}
    )
    assert settings.database_path == "data/test-dbs/synthetic.sqlite3"


@pytest.mark.parametrize(
    "database_path",
    ["", "sqlite:///memory.sqlite3", "postgresql://user:SENSITIVE_PASSWORD@host/db"],
)
def test_database_path_rejects_urls_and_empty_values_without_echoing_secret(
    database_path: str,
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env(
            {"APP_ENV": "test", "MEMORY_AGENT_DATABASE_PATH": database_path}
        )
    assert "database_path" in str(caught.value)
    assert "SENSITIVE_PASSWORD" not in str(caught.value)
    assert "postgresql://" not in str(caught.value)


def test_secondary_backup_root_reads_owner_location_and_empty_disables() -> None:
    settings = Settings.from_env({
        "APP_ENV": "test",
        "MEMORY_AGENT_BACKUP_SECONDARY_ROOT": r"F:\Memory Agent",
    })
    assert settings.backup_secondary_root == r"F:\Memory Agent"
    disabled = Settings.from_env({
        "APP_ENV": "test",
        "MEMORY_AGENT_BACKUP_SECONDARY_ROOT": "  ",
    })
    assert disabled.backup_secondary_root is None


def test_auth_defaults_seven_day_session_and_five_failures() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.session_ttl_seconds == 604800
    assert settings.login_max_failures == 5
    assert settings.login_lock_seconds == 900
    assert settings.cookie_secure is False


def test_prod_cookie_secure_cannot_be_disabled() -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env(
            {
                "APP_ENV": "prod",
                "MEMORY_AGENT_SESSION_SECRET": "x" * 32,
                "MEMORY_AGENT_COOKIE_SECURE": "false",
            }
        )
    assert "cookie_secure" in str(caught.value)


def test_dev_cookie_secure_can_be_enabled_for_local_https() -> None:
    settings = Settings.from_env(
        {"APP_ENV": "dev", "MEMORY_AGENT_COOKIE_SECURE": "true"}
    )
    assert settings.cookie_secure is True


@pytest.mark.parametrize("value", ["299", "2592001", "not-a-number"])
def test_invalid_session_ttl_is_rejected(value: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env(
            {"APP_ENV": "test", "MEMORY_AGENT_SESSION_TTL_SECONDS": value}
        )
    assert "session_ttl_seconds" in str(caught.value)


@pytest.mark.parametrize("value", ["2", "21"])
def test_login_failure_threshold_has_bounds(value: str) -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {"APP_ENV": "test", "MEMORY_AGENT_LOGIN_MAX_FAILURES": value}
        )


def test_capture_defaults_are_temporary_and_bounded() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.record_max_chars == 20000
    assert settings.inbox_page_size == 50


def test_capture_limits_can_be_configured_within_safe_bounds() -> None:
    settings = Settings.from_env(
        {
            "APP_ENV": "test",
            "MEMORY_AGENT_RECORD_MAX_CHARS": "20000",
            "MEMORY_AGENT_INBOX_PAGE_SIZE": "100",
        }
    )
    assert settings.record_max_chars == 20000
    assert settings.inbox_page_size == 100


@pytest.mark.parametrize(
    ("variable", "value", "field"),
    [
        ("MEMORY_AGENT_RECORD_MAX_CHARS", "0", "record_max_chars"),
        ("MEMORY_AGENT_RECORD_MAX_CHARS", "100001", "record_max_chars"),
        ("MEMORY_AGENT_RECORD_MAX_CHARS", "not-a-number", "record_max_chars"),
        ("MEMORY_AGENT_INBOX_PAGE_SIZE", "0", "inbox_page_size"),
        ("MEMORY_AGENT_INBOX_PAGE_SIZE", "101", "inbox_page_size"),
        ("MEMORY_AGENT_INBOX_PAGE_SIZE", "not-a-number", "inbox_page_size"),
    ],
)
def test_invalid_capture_limits_name_only_the_field(
    variable: str, value: str, field: str
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({"APP_ENV": "test", variable: value})
    assert field in str(caught.value)
    assert value not in str(caught.value)


def test_feishu_is_disabled_by_default_and_does_not_require_secrets() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.feishu_enabled is False
    assert settings.feishu_reply_enabled is True
    assert settings.feishu_app_secret is None
    assert settings.feishu_allowed_open_id is None


def _feishu_env(**overrides: str) -> dict[str, str]:
    values = {
        "APP_ENV": "test",
        "MEMORY_AGENT_FEISHU_ENABLED": "true",
        "MEMORY_AGENT_FEISHU_APP_ID": "cli_synthetic_app",
        "MEMORY_AGENT_FEISHU_APP_SECRET": "synthetic-secret-only",
        "MEMORY_AGENT_FEISHU_ALLOWED_OPEN_ID": "ou_synthetic",
        "MEMORY_AGENT_FEISHU_ALLOWED_CHAT_ID": "oc_synthetic",
    }
    values.update(overrides)
    return values


def test_feishu_enabled_requires_all_identity_and_secret_fields() -> None:
    for variable in (
        "MEMORY_AGENT_FEISHU_APP_ID",
        "MEMORY_AGENT_FEISHU_APP_SECRET",
        "MEMORY_AGENT_FEISHU_ALLOWED_OPEN_ID",
        "MEMORY_AGENT_FEISHU_ALLOWED_CHAT_ID",
    ):
        values = _feishu_env()
        del values[variable]
        with pytest.raises(ConfigurationError) as caught:
            Settings.from_env(values)
        assert "feishu_" in str(caught.value)


def test_feishu_rejects_credentials_in_workspace_url_and_unknown_boolean() -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env(
            _feishu_env(
                MEMORY_AGENT_FEISHU_WORKSPACE_BASE_URL="https://user:password@example.test/path"
            )
        )
    assert "feishu_workspace_base_url" in str(caught.value)
    assert "password" not in str(caught.value)

    with pytest.raises(ConfigurationError):
        Settings.from_env(_feishu_env(MEMORY_AGENT_FEISHU_ENABLED="maybe"))


def test_feishu_config_accepts_synthetic_test_values() -> None:
    settings = Settings.from_env(
        _feishu_env(MEMORY_AGENT_FEISHU_WORKSPACE_BASE_URL="http://127.0.0.1:8000/")
    )
    assert settings.feishu_enabled is True
    assert settings.feishu_workspace_base_url == "http://127.0.0.1:8000"


def test_model_gateway_security_defaults() -> None:
    settings = Settings.from_env({"APP_ENV": "test"})
    assert settings.model_calls_enabled is False
    assert settings.model_api_key is None
    assert settings.model_base_url is None
    assert settings.model_timeout_seconds == 90
    assert settings.model_max_output_tokens == 2000


def test_model_api_key_is_hidden_from_repr_and_errors() -> None:
    secret = "SYNTHETIC_MODEL_KEY_SENSITIVE_123"
    settings = Settings.from_env(
        {"APP_ENV": "dev", "MODEL_API_KEY": secret}
    )
    assert settings.model_api_key is not None
    assert settings.model_api_key.get_secret_value() == secret
    assert secret not in repr(settings)
    assert secret not in str(settings)


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:password@example.test/v1",
        "https://example.test/v1?api_key=SENSITIVE",
        "https://example.test/v1#fragment",
        "ftp://example.test/v1",
        "not-a-url",
    ],
)
def test_model_base_url_rejects_credentials_query_fragment_and_bad_scheme(
    base_url: str,
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env(
            {"APP_ENV": "dev", "MODEL_BASE_URL": base_url}
        )
    assert "model_base_url" in str(caught.value)
    assert "SENSITIVE" not in str(caught.value)
    assert "password" not in str(caught.value)


def test_model_base_url_allows_https_and_loopback_http() -> None:
    https = Settings.from_env(
        {"APP_ENV": "dev", "MODEL_BASE_URL": "https://example.test/compatible-mode/v1/"}
    )
    local = Settings.from_env(
        {"APP_ENV": "dev", "MODEL_BASE_URL": "http://127.0.0.1:8765/v1"}
    )
    assert https.model_base_url == "https://example.test/compatible-mode/v1"
    assert local.model_base_url == "http://127.0.0.1:8765/v1"


def test_non_loopback_http_model_base_url_is_rejected() -> None:
    with pytest.raises(ConfigurationError):
        Settings.from_env(
            {"APP_ENV": "dev", "MODEL_BASE_URL": "http://example.test/v1"}
        )


@pytest.mark.parametrize(
    ("variable", "value", "field"),
    [
        ("MODEL_TIMEOUT_SECONDS", "0", "model_timeout_seconds"),
        ("MODEL_TIMEOUT_SECONDS", "121", "model_timeout_seconds"),
        ("MODEL_TIMEOUT_SECONDS", "fast", "model_timeout_seconds"),
        ("MODEL_MAX_OUTPUT_TOKENS", "0", "model_max_output_tokens"),
        ("MODEL_MAX_OUTPUT_TOKENS", "32769", "model_max_output_tokens"),
        ("MODEL_MAX_OUTPUT_TOKENS", "many", "model_max_output_tokens"),
        ("MODEL_CALLS_ENABLED", "maybe", "model_calls_enabled"),
    ],
)
def test_invalid_model_numeric_configuration_names_only_field(
    variable: str, value: str, field: str
) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({"APP_ENV": "dev", variable: value})
    assert field in str(caught.value)
    assert value not in str(caught.value)


# ---- Worker autostart (v0.3 new) ----

def test_worker_autostart_defaults_false() -> None:
    s = Settings.from_env({"APP_ENV": "dev"})
    assert s.worker_autostart is False
    assert s.worker_poll_interval_seconds == 15


def test_worker_autostart_reads_env_true() -> None:
    s = Settings.from_env({
        "APP_ENV": "dev",
        "MEMORY_AGENT_WORKER_AUTOSTART": "true",
    })
    assert s.worker_autostart is True


@pytest.mark.parametrize("raw", ["false", "0", "no", "off", ""])
def test_worker_autostart_false_variants(raw: str) -> None:
    s = Settings.from_env({
        "APP_ENV": "dev",
        "MEMORY_AGENT_WORKER_AUTOSTART": raw,
    })
    assert s.worker_autostart is False


def test_worker_autostart_prod_defaults_off() -> None:
    s = Settings.from_env({
        "APP_ENV": "prod",
        "MEMORY_AGENT_SESSION_SECRET": "x" * 40,
    })
    assert s.worker_autostart is False


def test_poll_interval_bounds_accepted() -> None:
    s = Settings.from_env({"APP_ENV": "dev", "MEMORY_AGENT_WORKER_POLL_INTERVAL_SECONDS": "5"})
    assert s.worker_poll_interval_seconds == 5
    s = Settings.from_env({"APP_ENV": "dev", "MEMORY_AGENT_WORKER_POLL_INTERVAL_SECONDS": "300"})
    assert s.worker_poll_interval_seconds == 300


@pytest.mark.parametrize("raw", ["4", "301", "0", "-1", "abc"])
def test_poll_interval_out_of_bounds_rejected(raw: str) -> None:
    with pytest.raises(ConfigurationError) as caught:
        Settings.from_env({
            "APP_ENV": "dev",
            "MEMORY_AGENT_WORKER_POLL_INTERVAL_SECONDS": raw,
        })
    assert "worker_poll_interval" in str(caught.value)
