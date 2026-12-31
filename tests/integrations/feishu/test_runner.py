from __future__ import annotations

import pytest

from app.cli import main
from app.integrations.feishu.runner import run_long_connection


class FakeConnection:
    def __init__(self) -> None:
        self.started = False

    def start(self) -> None:
        self.started = True


def test_disabled_runner_never_builds_or_starts_connection(feishu_settings) -> None:
    settings = feishu_settings.model_copy(update={"feishu_enabled": False})

    def fail_factory(*_args, **_kwargs):
        raise AssertionError("connection factory must not be called")

    with pytest.raises(ValueError, match="disabled"):
        run_long_connection(
            settings,
            lambda: object(),
            connection_factory=fail_factory,
        )


def test_explicit_runner_calls_connection_once(feishu_settings) -> None:
    connection = FakeConnection()
    seen = []

    def factory(settings, handler):
        seen.append((settings, handler))
        return connection

    run_long_connection(
        feishu_settings,
        lambda: "handler",
        connection_factory=factory,
    )
    assert connection.started is True
    assert seen == [(feishu_settings, "handler")]


def test_cli_run_feishu_fails_closed_when_disabled(monkeypatch, capsys) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("MEMORY_AGENT_FEISHU_ENABLED", raising=False)
    code = main(["run-feishu"])
    assert code == 2
    assert "FEISHU_DISABLED" in capsys.readouterr().err


def test_cli_run_feishu_rejects_missing_secrets_before_database_or_network(
    monkeypatch, capsys
) -> None:
    env = {
        "APP_ENV": "test",
        "MEMORY_AGENT_FEISHU_ENABLED": "true",
        "MEMORY_AGENT_FEISHU_APP_ID": "cli_synthetic",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("MEMORY_AGENT_FEISHU_APP_SECRET", raising=False)
    code = main(["run-feishu"])
    assert code == 2
    error = capsys.readouterr().err
    assert "FEISHU_CONFIG_INVALID" in error
    assert "synthetic-secret" not in error
