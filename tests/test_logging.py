from __future__ import annotations

import json

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_access_log_excludes_query_headers_and_secrets(log_stream) -> None:
    app = create_app(Settings.from_env({"APP_ENV": "test"}), log_stream=log_stream)
    client = TestClient(app)
    response = client.get(
        "/health/live?access_token=SENSITIVE_QUERY_TOKEN",
        headers={
            "Authorization": "Bearer SENSITIVE_AUTH_TOKEN",
            "Cookie": "session=SENSITIVE_COOKIE_VALUE",
            "X-Request-ID": "req_log_test_0001",
        },
    )
    assert response.status_code == 200
    logs = log_stream.getvalue()
    for secret in [
        "SENSITIVE_QUERY_TOKEN",
        "SENSITIVE_AUTH_TOKEN",
        "SENSITIVE_COOKIE_VALUE",
        "access_token",
        "Authorization",
        "Cookie",
    ]:
        assert secret not in logs
    records = [json.loads(line) for line in logs.splitlines() if line.strip()]
    access = next(record for record in records if record["event"] == "http_request")
    assert access["request_id"] == "req_log_test_0001"
    assert access["path"] == "/health/live"
    assert access["method"] == "GET"
    assert access["status_code"] == 200
    assert "query" not in access


def test_exception_logs_exclude_body_and_exception_message(log_stream) -> None:
    app = create_app(Settings.from_env({"APP_ENV": "test"}), log_stream=log_stream)

    @app.post("/test/explode")
    def explode(request: Request) -> None:
        raise RuntimeError("SENSITIVE_EXCEPTION_MESSAGE")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.post("/test/explode", content="SENSITIVE_REQUEST_BODY")
    assert response.status_code == 500
    logs = log_stream.getvalue()
    assert "SENSITIVE_REQUEST_BODY" not in logs
    assert "SENSITIVE_EXCEPTION_MESSAGE" not in logs
    assert "Traceback" not in logs
    records = [json.loads(line) for line in logs.splitlines() if line.strip()]
    access = next(record for record in records if record["event"] == "http_request")
    assert access["status_code"] == 500
    assert access["error_type"] == "RuntimeError"


def test_untrusted_request_id_is_regenerated(log_stream) -> None:
    app = create_app(Settings.from_env({"APP_ENV": "test"}), log_stream=log_stream)
    client = TestClient(app)
    malicious_id = "untrusted id with spaces " + "x" * 140
    response = client.get("/health/live", headers={"X-Request-ID": malicious_id})
    request_id = response.headers["X-Request-ID"]
    assert request_id.startswith("req_")
    assert "SENSITIVE" not in request_id
    assert "X-Injected" not in response.headers


# --- T24: periodic log file cleanup ---

_LOG_CLEANUP_NS = "LOG_CLEANUP_TEST"


def _write_log(path, content="test log content", *, age_days=0) -> None:
    """Create a log file with given mtime age in days."""
    import os
    import time

    path.write_text(content, encoding="utf-8")
    if age_days > 0:
        stat = path.stat()
        past = stat.st_mtime - age_days * 86400
        os.utime(path, (past, past))


def test_retrieve_old_log_files_returns_expired(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    old = tmp_path / "old.log"
    _write_log(old, "expired log", age_days=100)
    result = retrieve_old_log_files(tmp_path, retention_days=90)
    assert old in result


def test_retrieve_old_log_files_keeps_recent(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    recent = tmp_path / "recent.log"
    _write_log(recent, "fresh log", age_days=1)
    result = retrieve_old_log_files(tmp_path, retention_days=90)
    assert recent not in result


def test_retrieve_old_log_files_skips_non_log(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    _write_log(tmp_path / "data.db", "db content", age_days=200)
    _write_log(tmp_path / "config.env", "env content", age_days=200)
    _write_log(tmp_path / "export.zip", "zip content", age_days=200)
    result = retrieve_old_log_files(tmp_path, retention_days=1)
    assert len(result) == 0


def test_retrieve_old_log_files_skips_empty(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    empty = tmp_path / "empty.log"
    _write_log(empty, "", age_days=200)
    result = retrieve_old_log_files(tmp_path, retention_days=1)
    assert empty not in result


def test_retrieve_old_log_files_handles_missing_dir(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    missing = tmp_path / "does_not_exist"
    result = retrieve_old_log_files(missing, retention_days=90)
    assert result == []


def test_retrieve_old_log_files_config_boundaries(tmp_path) -> None:
    from app.logging import retrieve_old_log_files

    f1 = tmp_path / "f1.log"
    _write_log(f1, "day2", age_days=2)
    f370 = tmp_path / "f370.log"
    _write_log(f370, "day370", age_days=370)

    r1 = retrieve_old_log_files(tmp_path, retention_days=1)
    assert f1 in r1
    assert f370 in r1

    r365 = retrieve_old_log_files(tmp_path, retention_days=365)
    assert f1 not in r365
    assert f370 in r365
