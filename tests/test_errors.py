from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import TEST_SECRET

ERROR_KEYS = {"code", "message", "request_id", "retryable", "field_errors", "details"}


def _app_with_routes() -> FastAPI:
    app = create_app(Settings.from_env({"APP_ENV": "test"}))

    @app.get("/test/items/{count}")
    def read_item(count: int) -> dict[str, int]:
        return {"count": count}

    @app.post("/test/explode")
    def explode(request: Request) -> None:
        raise RuntimeError("SENSITIVE_EXCEPTION_MESSAGE /private/path")

    return app


def test_404_uses_unified_error_contract(client: TestClient) -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert set(error) == ERROR_KEYS
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert error["details"] == {}


def test_422_does_not_echo_invalid_input() -> None:
    client = TestClient(_app_with_routes(), raise_server_exceptions=False)
    invalid_value = "SENSITIVE_INVALID_PATH_VALUE"
    response = client.get(f"/test/items/{invalid_value}")
    assert response.status_code == 422
    body = response.text
    assert invalid_value not in body
    assert "SENSITIVE" not in body
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["field_errors"]


def test_500_hides_exception_details() -> None:
    client = TestClient(_app_with_routes(), raise_server_exceptions=False)
    response = client.post("/test/explode", content="SENSITIVE_REQUEST_BODY")
    assert response.status_code == 500
    body = response.text
    assert "SENSITIVE_EXCEPTION_MESSAGE" not in body
    assert "/private/path" not in body
    assert "Traceback" not in body
    assert "SENSITIVE_REQUEST_BODY" not in body
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_browser_500_uses_safe_html_without_exception_details() -> None:
    client = TestClient(_app_with_routes(), raise_server_exceptions=False)
    response = client.post(
        "/test/explode",
        content="SENSITIVE_REQUEST_BODY",
        headers={"Accept": "text/html"},
    )
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("text/html")
    assert "SENSITIVE_EXCEPTION_MESSAGE" not in response.text
    assert "/private/path" not in response.text
    assert "Traceback" not in response.text
    assert "SENSITIVE_REQUEST_BODY" not in response.text
