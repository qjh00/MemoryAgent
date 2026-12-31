from __future__ import annotations

import io
import zipfile
import logging

from tests.exports.test_export_service import make_archive
from tests.identity.conftest import login_authenticated


def test_web_preview_create_download_and_one_time_cleanup(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    identity_client.app.state.export_root = tmp_path
    with identity_session_factory() as session:
        record, _archive = make_archive(session, initialized_owner)
        record_id = record.id
        session.commit()
    csrf = login_authenticated(identity_client)
    preview = identity_client.post("/exports/preview", data={
        "csrf_token": csrf, "scope_type": "DAY", "record_day": "2026-12-14",
    })
    assert preview.status_code == 200
    assert "1 条记录" in preview.text
    created = identity_client.post("/exports", data={
        "csrf_token": csrf, "scope_type": "DAY", "record_day": "2026-12-14",
        "idempotency_key": "web-export-1",
    }, follow_redirects=False)
    assert created.status_code == 303
    detail = identity_client.get(created.headers["location"])
    assert detail.status_code == 200
    export_id = created.headers["location"].rsplit("/", 1)[-1]
    assert len(list(tmp_path.glob("*/*.zip"))) == 1
    old_get = identity_client.get(f"/exports/{export_id}/download")
    assert old_get.status_code == 405
    assert len(list(tmp_path.glob("*/*.zip"))) == 1
    response = identity_client.post(
        f"/exports/{export_id}/download", data={"csrf_token": csrf}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        assert zf.testzip() is None
        assert "正式版：蓝鲸" in zf.read("records/001.md").decode("utf-8")
    assert not list(tmp_path.glob("*/*.zip"))
    second = identity_client.post(
        f"/exports/{export_id}/download", data={"csrf_token": csrf}
    )
    assert second.status_code == 404
    assert "已下载" in second.text
    bad_csrf = identity_client.post(
        f"/exports/{export_id}/download", data={"csrf_token": "invalid"}
    )
    assert bad_csrf.status_code == 403


def test_new_preview_gets_fresh_key_but_same_form_replay_is_idempotent(
    identity_client, identity_session_factory, initialized_owner, tmp_path
):
    import re

    identity_client.app.state.export_root = tmp_path
    with identity_session_factory() as session:
        record, _archive = make_archive(session, initialized_owner)
        session.commit()
    csrf = login_authenticated(identity_client)
    data = {"csrf_token": csrf, "scope_type": "DAY", "record_day": "2026-12-14"}

    first_preview = identity_client.post("/exports/preview", data=data)
    second_preview = identity_client.post("/exports/preview", data=data)
    assert first_preview.status_code == second_preview.status_code == 200
    first_key = re.search(r'name="idempotency_key" value="([^"]+)"', first_preview.text).group(1)
    second_key = re.search(r'name="idempotency_key" value="([^"]+)"', second_preview.text).group(1)
    assert first_key != second_key

    first_form = {**data, "idempotency_key": first_key}
    created = identity_client.post("/exports", data=first_form, follow_redirects=False)
    replay = identity_client.post("/exports", data=first_form, follow_redirects=False)
    assert created.status_code == replay.status_code == 303
    assert created.headers["location"] == replay.headers["location"]

    new_export = identity_client.post(
        "/exports", data={**data, "idempotency_key": second_key}, follow_redirects=False
    )
    assert new_export.status_code == 303
    assert new_export.headers["location"] != created.headers["location"]
    with identity_session_factory() as session:
        from app.exports.models import ExportJob

        assert session.query(ExportJob).count() == 2


def test_export_requires_login_and_csrf(identity_client):
    response = identity_client.get("/exports", follow_redirects=False)
    assert response.status_code == 303
    login_page = identity_client.get("/login")
    assert login_page.status_code == 200
    denied = identity_client.post("/exports/preview", data={
        "scope_type": "DAY", "record_day": "2026-12-14",
    }, follow_redirects=False)
    assert denied.status_code == 303
    assert denied.headers["location"].startswith("/login")


def test_forged_export_detail_is_404(identity_client, initialized_owner):
    csrf = login_authenticated(identity_client)
    assert csrf
    response = identity_client.get("/exports/" + "0" * 36)
    assert response.status_code == 404
    assert "导出不存在" in response.text


def test_commit_failure_cleans_generated_zip_and_returns_503(
    identity_client, identity_session_factory, initialized_owner, tmp_path, monkeypatch
):
    identity_client.app.state.export_root = tmp_path
    with identity_session_factory() as session:
        record, _archive = make_archive(session, initialized_owner)
        session.commit()
    csrf = login_authenticated(identity_client)

    def fail_commit(_session):
        raise RuntimeError("synthetic database commit failure")

    monkeypatch.setattr("app.web.exports.Session.commit", fail_commit)
    response = identity_client.post("/exports", data={
        "csrf_token": csrf, "scope_type": "DAY", "record_day": "2026-12-14",
        "idempotency_key": "commit-failure",
    }, follow_redirects=False)
    assert response.status_code == 503
    assert not list(tmp_path.glob("*/*.zip"))
    assert not [path for path in tmp_path.iterdir() if path.is_dir()]


def test_cleanup_failure_is_logged_and_job_remains_ready(
    identity_client, identity_session_factory, initialized_owner,
    tmp_path, monkeypatch, caplog,
):
    identity_client.app.state.export_root = tmp_path
    with identity_session_factory() as session:
        record, _archive = make_archive(session, initialized_owner)
        session.commit()
    csrf = login_authenticated(identity_client)
    created = identity_client.post("/exports", data={
        "csrf_token": csrf, "scope_type": "DAY", "record_day": "2026-12-14",
        "idempotency_key": "cleanup-failure",
    }, follow_redirects=False)
    export_id = created.headers["location"].rsplit("/", 1)[-1]

    def fail_rmtree(path, ignore_errors=False):
        raise PermissionError("synthetic locked file")

    monkeypatch.setattr("app.web.exports.shutil.rmtree", fail_rmtree)
    with caplog.at_level(logging.ERROR, logger="memory_agent.export_cleanup"):
        response = identity_client.post(
            f"/exports/{export_id}/download", data={"csrf_token": csrf}
        )
    assert response.status_code == 200
    assert "export_file_cleanup_failed" in caplog.text
    with identity_session_factory() as session:
        from app.exports.models import ExportJob

        job = session.get(ExportJob, export_id)
        assert job.status == "READY"
        assert job.downloaded_at is None
        assert job.file_path is not None
