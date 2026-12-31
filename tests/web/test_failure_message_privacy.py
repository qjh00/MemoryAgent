from __future__ import annotations

from tests.identity.conftest import login_authenticated

SECRET_DATE = "2026-12-14-TOP_SECRET_RECORD_BODY"


def test_export_and_deletion_date_errors_do_not_echo_input(
    identity_client, initialized_owner
) -> None:
    csrf = login_authenticated(identity_client)
    requests = [
        (
            "/exports/preview",
            {
                "csrf_token": csrf,
                "scope_type": "DAY",
                "record_day": SECRET_DATE,
            },
        ),
        (
            "/exports",
            {
                "csrf_token": csrf,
                "scope_type": "DAY",
                "record_day": SECRET_DATE,
                "idempotency_key": "private-export-error",
            },
        ),
        (
            "/deletions/preview",
            {
                "csrf_token": csrf,
                "scope_type": "DAY",
                "mode": "RECORD",
                "record_day": SECRET_DATE,
            },
        ),
        (
            "/deletions",
            {
                "csrf_token": csrf,
                "scope_type": "DAY",
                "mode": "RECORD",
                "record_day": SECRET_DATE,
                "idempotency_key": "private-deletion-error",
            },
        ),
    ]
    for path, data in requests:
        response = identity_client.post(path, data=data, follow_redirects=False)
        assert response.status_code == 400, (path, response.status_code)
        assert "TOP_SECRET_RECORD_BODY" not in response.text, path
        assert "Invalid isoformat string" not in response.text, path


def test_job_diagnostic_fields_reject_free_text(
    identity_client, identity_session_factory, initialized_owner
) -> None:
    from app.jobs.service import JobService
    from tests.jobs.factories import make_confirmed_grant

    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        job = JobService(session).create(
            initialized_owner,
            grant.id,
            max_attempts=1,
            idempotency_key="unsafe-display-job",
        )
        job_id = job.id
        job.error_code = "MODEL OUTPUT TOP_SECRET_BODY"
        job.items[0].error_code = "PROMPT TOP_SECRET_BODY"
        job.items[0].result_ref = "SEARCH TERM TOP_SECRET_BODY"
        session.commit()

    login_authenticated(identity_client)
    response = identity_client.get(f"/analysis/jobs/{job_id}")
    assert response.status_code == 200
    assert "TOP_SECRET_BODY" not in response.text
    assert "MODEL OUTPUT" not in response.text
    assert "INVALID_CODE" in response.text
    assert "INVALID_REFERENCE" in response.text
