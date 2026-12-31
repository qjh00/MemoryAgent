from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import TEST_SECRET


def test_health_is_minimal_and_has_request_id(client: TestClient) -> None:
    response = client.get("/health/live?verbose=true")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    request_id = response.headers["X-Request-ID"]
    assert request_id.startswith("req_")
    assert len(request_id) <= 128


def test_valid_incoming_request_id_is_preserved(client: TestClient) -> None:
    incoming_id = "req_test_0001"
    response = client.get("/health/live", headers={"X-Request-ID": incoming_id})
    assert response.headers["X-Request-ID"] == incoming_id


def test_production_docs_are_disabled() -> None:
    app = create_app(
        Settings.from_env({"APP_ENV": "prod", "MEMORY_AGENT_SESSION_SECRET": TEST_SECRET})
    )
    prod_client = TestClient(app)
    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/openapi.json").status_code == 404
