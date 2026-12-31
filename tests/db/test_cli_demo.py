from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select

from app.capture.models import SourceRecord
from app.cli import main
from app.identity.passwords import PasswordHasher
from app.identity.service import DEFAULT_OWNER_ID
from app.jobs.dispatcher import ActionDispatcher
from app.jobs.worker import SingleWorker
from app.model_gateway.demo import DemoFactGateway


def _demo_env(db_path, monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.setenv("MEMORY_AGENT_DATABASE_PATH", str(db_path))


def test_demo_init_is_idempotent_and_creates_three_synthetic_records(
    migrated_db_path, monkeypatch, capsys
):
    _demo_env(migrated_db_path, monkeypatch)
    password = "Demo-Local-2026!"

    assert main(["demo-init", "--password", password]) == 0
    first = capsys.readouterr().out
    assert "DEMO_READY" in first
    assert "created_records=3" in first

    assert main(["demo-init", "--password", "ignored-after-first-init"]) == 0
    second = capsys.readouterr().out
    assert "created_records=0" in second
    assert second.count("DEMO_RECORD demo-") == 3

    from app.db.session import create_database_engine, create_session_factory

    engine = create_database_engine(migrated_db_path)
    try:
        factory = create_session_factory(engine)
        with factory() as session:
            records = list(session.scalars(select(SourceRecord)).all())
            assert len(records) == 3
            by_date = {}
            for record in records:
                assert record.owner_id == DEFAULT_OWNER_ID
                assert record.current_text.startswith(("演示记录（非真实个人数据）：", "这是一条不含真实个人信息"))
                by_date.setdefault(record.record_date, []).append(record.current_text)
            assert len(by_date["2026-12-14"]) == 2
            assert len(by_date["2026-12-13"]) == 1
            from app.identity.models import OwnerCredential

            credential = session.get(OwnerCredential, DEFAULT_OWNER_ID)
            assert PasswordHasher().verify(password, credential.password_hash)
    finally:
        engine.dispose()


def test_backup_cli_handles_string_settings_and_default_project_root(
    migrated_db_path, monkeypatch, tmp_path, capsys
):
    import app.cli as cli_module

    _demo_env(migrated_db_path, monkeypatch)
    monkeypatch.delenv("MEMORY_AGENT_BACKUP_SECONDARY_ROOT", raising=False)
    monkeypatch.setattr(cli_module, "__file__", str(tmp_path / "app" / "cli.py"))

    assert main(["backup-now", "--reason", "MANUAL"]) == 0
    assert "BACKUP_READY" in capsys.readouterr().out
    assert list((tmp_path / "backup").glob("*.sqlite3"))
    assert main(["backup-retention"]) == 0
    output = capsys.readouterr().out
    assert "BACKUP_RETENTION" in output
    assert "retained=1" in output


def test_demo_init_refuses_non_demo_filename_before_database_access(
    tmp_path, monkeypatch, capsys
):
    _demo_env(tmp_path / "real.sqlite3", monkeypatch)
    assert main(["demo-init", "--password", "Demo-Local-2026!"]) == 2
    assert "DEMO_DATABASE_PATH_REQUIRED" in capsys.readouterr().err
    assert not (tmp_path / "real.sqlite3").exists()


def test_demo_init_rejects_non_dev_test_without_database_access(
    migrated_db_path, monkeypatch, capsys
):
    _demo_env(migrated_db_path, monkeypatch)
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("MEMORY_AGENT_SESSION_SECRET", "s" * 32)
    assert main(["demo-init", "--password", "Demo-Local-2026!"]) == 2
    assert "DEMO_INIT_FORBIDDEN_OUTSIDE_DEV_TEST" in capsys.readouterr().err


def test_cli_worker_executes_demo_fact_end_to_end(
    migrated_db_path, monkeypatch, capsys
):
    """Exercise the same dispatcher path used by run-worker, without sleep/loop."""
    _demo_env(migrated_db_path, monkeypatch)
    assert main(["demo-init", "--password", "Demo-Local-2026!"]) == 0
    capsys.readouterr()

    from app.db.session import create_database_engine, create_session_factory
    from app.grants.service import GrantService
    from app.jobs.service import JobService

    engine = create_database_engine(migrated_db_path)
    try:
        factory = create_session_factory(engine)
        with factory() as session:
            record = session.scalar(select(SourceRecord).where(
                SourceRecord.current_text.like("演示记录（非真实个人数据）：%")
            ))
            grant = GrantService(session).preview(
                DEFAULT_OWNER_ID, "FACT_EXTRACT", [record.id],
                schema_version="fact-candidate-v1",
            )
            grant = GrantService(session).confirm(
                DEFAULT_OWNER_ID, grant.id, grant.request_fingerprint,
                idempotency_key=f"test-confirm-{uuid4()}",
            )
            job = JobService(session).create(
                DEFAULT_OWNER_ID, grant.id, max_attempts=2,
                idempotency_key=f"test-job-{uuid4()}",
            )
            session.commit()
            job_id = job.id

        worker = SingleWorker(
            factory,
            ActionDispatcher(factory, gateway=DemoFactGateway()),
            worker_id="test-demo-worker",
        )
        assert worker.run_once() == job_id

        with factory() as session:
            refreshed = session.get(type(job), job_id)
            assert refreshed.status == "SUCCEEDED"
            from app.workflows.models import FactCandidate

            candidates = list(session.scalars(select(FactCandidate).where(
                FactCandidate.job_id == job_id
            )).all())
            assert len(candidates) == 1
            assert candidates[0].status == "PENDING_REVIEW"
    finally:
        engine.dispose()
