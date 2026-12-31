from __future__ import annotations

import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.jobs.service import JobService
from tests.grants.factories import create_record, create_test_policy
from tests.identity.conftest import TEST_OWNER_ID, login
from tests.jobs.factories import make_confirmed_grant


TERMINAL_STATUSES = [
    "SUCCEEDED",
    "PARTIAL_SUCCESS",
    "FAILED_FINAL",
    "BUDGET_BLOCKED",
    "SECURITY_BLOCKED",
]


def _create_job(session, *, owner_id: str = TEST_OWNER_ID, status: str = "QUEUED"):
    create_test_policy(session, owner_id)
    record = create_record(session, owner_id)
    grant = make_confirmed_grant(session, owner_id, records=[record])
    job = JobService(session).create(
        owner_id,
        grant.id,
        max_attempts=1,
        idempotency_key=f"t28-job-{uuid.uuid4().hex}",
    )
    job.status = status
    session.commit()
    return record, job


def test_job_status_01_owner_can_query_safe_status(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _record, job = _create_job(session)
        job_id = job.id

    response = identity_client.get(f"/organize/jobs/{job_id}/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["job_id"] == job_id
    assert payload["status"] == "QUEUED"
    assert payload["status_label"] == "排队中"
    assert payload["terminal"] is False
    assert payload["items"][0]["status"] == "QUEUED"
    assert payload["job_url"] == f"/analysis/jobs/{job_id}"
    assert "api_key" not in response.text.lower()
    assert "prompt" not in response.text.lower()


def test_job_status_02_other_owner_and_missing_job_return_404(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        _other_record, other_job = _create_job(session, owner_id="owner_t28_other")
        other_job_id = other_job.id

    for job_id in (other_job_id, str(uuid.uuid4())):
        response = identity_client.get(f"/organize/jobs/{job_id}/status")
        assert response.status_code == 404
        assert response.json()["detail"] == "任务不存在或无权访问"


def test_job_status_03_terminal_statuses_ask_js_to_stop(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)

    for status in TERMINAL_STATUSES:
        with identity_session_factory() as session:
            _record, job = _create_job(session, status=status)
            job_id = job.id

        response = identity_client.get(f"/organize/jobs/{job_id}/status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == status
        assert payload["terminal"] is True
        assert payload["status_label"]


def test_job_worker_01_page_shows_config_and_start_hint_for_queued_job(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    login(identity_client)
    with identity_session_factory() as session:
        record, job = _create_job(session)
        record_id = record.id
        job_id = job.id

    identity_client.app.state.settings.worker_autostart = False
    response = identity_client.get(
        "/organize/daily",
        params={"inline_job": job_id, "inline_record": record_id},
    )

    assert response.status_code == 200
    assert 'data-job-poll="true"' in response.text
    assert f'data-job-id="{job_id}"' in response.text
    assert f'data-status-url="/organize/jobs/{job_id}/status"' in response.text
    assert 'data-poll-interval="4000"' in response.text
    assert "Worker 未在 Web 进程内开启" in response.text
    assert r"powershell -ExecutionPolicy Bypass -File .\scripts\start-local.ps1 -Port 8989" in response.text
    assert 'src="/static/job-poll.js"' in response.text
    assert "轮询间隔" in response.text and "15 秒" in response.text

    identity_client.app.state.settings.worker_autostart = True
    enabled = identity_client.get(
        "/organize/daily",
        params={"inline_job": job_id, "inline_record": record_id},
    )
    assert "Web 内 Worker：已开启" in enabled.text
    assert "Worker 未在 Web 进程内开启" not in enabled.text


def test_job_js_01_polling_script_is_external_and_templates_have_no_inline_job_script() -> None:
    script = Path("app/static/job-poll.js")
    assert script.exists()
    source = script.read_text(encoding="utf-8")
    assert "visibilitychange" in source
    assert "setInterval" in source or "setTimeout" in source
    assert "terminal" in source

    for template in (
        Path("templates/organize/daily.html"),
        Path("templates/organize/recall.html"),
        Path("templates/organize/_inline_record.html"),
    ):
        text = template.read_text(encoding="utf-8")
        assert "/static/job-poll.js" in text or template.name == "_inline_record.html"
        assert "<script>" not in text


def test_job_fake_e2e_01_worker_moves_queued_job_to_terminal_and_status_reflects_it(
    identity_client: TestClient, identity_session_factory, initialized_owner
) -> None:
    from app.jobs.dispatcher import ActionDispatcher
    from app.jobs.worker import SingleWorker
    from app.model_gateway.demo import DemoFactGateway

    login(identity_client)
    with identity_session_factory() as session:
        _record, job = _create_job(session)
        job_id = job.id

    worker = SingleWorker(
        identity_session_factory,
        ActionDispatcher(identity_session_factory, gateway=DemoFactGateway()),
    )
    processed = worker.run_once()
    assert processed == job_id

    response = identity_client.get(f"/organize/jobs/{job_id}/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"SUCCEEDED", "PARTIAL_SUCCESS", "NEEDS_REVIEW"}
    assert payload["terminal"] is True
    assert payload["result_urls"]
