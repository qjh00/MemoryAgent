from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

from app.db.base import new_uuid, utc_now
from app.db.session import create_database_engine
from app.grants.models import ModelGrant
from app.grants.service import GrantService
from app.jobs.models import AnalysisJob, ModelCall
from app.jobs.service import JobService
from app.jobs.worker import AttemptResult, SingleWorker
from app.workflows.models import FactCandidate, FactExtractionRun
from tests.db.conftest import database_revision, get_alembic_head, run_alembic
from tests.grants.factories import create_record, create_test_policy
from tests.jobs.factories import make_confirmed_grant


SNAPSHOT_TABLES = [
    "source_record",
    "model_grant",
    "budget_policy",
    "budget_usage",
    "analysis_job",
    "analysis_item",
    "model_call",
    "fact_extraction_run",
    "fact_candidate",
]


def _snapshot(db_path, fixed_columns=None):
    """Compare every persisted 0016 column, not a hand-picked subset.

    The first call captures the 0016 column set; the post-upgrade call reuses
    it so newly introduced 0017/0018 columns do not obscure value changes.
    """
    engine = create_database_engine(db_path)
    try:
        inspector = inspect(engine)
        existing = set(inspector.get_table_names())
        with engine.connect() as connection:
            result = {}
            captured_columns = {}
            for table in SNAPSHOT_TABLES:
                if table not in existing:
                    continue
                columns = (
                    fixed_columns[table]
                    if fixed_columns is not None
                    else [c["name"] for c in inspector.get_columns(table)]
                )
                captured_columns[table] = columns
                order = "id" if "id" in columns else "rowid"
                rows = connection.execute(
                    text(f"SELECT {', '.join(columns)} FROM {table} ORDER BY {order}")
                ).mappings().all()
                result[table] = []
                for row in rows:
                    value = dict(row)
                    for key, item in value.items():
                        if key.endswith("_json") and isinstance(item, str):
                            value[key] = json.loads(item)
                    result[table].append(value)
            return result, captured_columns
    finally:
        engine.dispose()


def _scenario(session, owner_id, *, job_status="QUEUED", with_call=False):
    create_test_policy(
        session, owner_id,
        max_total_calls=3,
        max_total_output_tokens=6000,
        max_calls_per_batch=1,
        max_output_tokens_per_batch=2000,
        output_tokens_per_call=2000,
    )
    record = create_record(session, owner_id, text=f"legacy synthetic {owner_id}")
    grant = make_confirmed_grant(session, owner_id, records=[record])
    if job_status == "CONFIRMED":
        session.commit()
        return {"grant_id": grant.id, "record_id": record.id}

    job = JobService(session).create(
        owner_id, grant.id, max_attempts=2, idempotency_key=f"legacy-job-{owner_id}"
    )
    item = job.items[0]
    now = utc_now()
    if job_status == "FAILED_RETRYABLE":
        job.status = "FAILED_RETRYABLE"
        job.available_at = now - timedelta(seconds=1)
        job.attempt_count = 1
        item.status = "FAILED_RETRYABLE"
        item.attempt_count = 1
        grant.budget_state = "CONSUMED"
        grant.status = "CONSUMED"
        usage_id = grant.budget_usage_id
        session.execute(text(
            "UPDATE budget_usage SET consumed_calls=1, consumed_output_tokens=2000, "
            "reserved_calls=0, reserved_output_tokens=0 WHERE id=:id"
        ), {"id": usage_id})
    elif job_status == "RUNNING":
        job.status = "RUNNING"
        job.worker_id = "old-worker"
        job.lease_expires_at = now - timedelta(seconds=1)
        job.attempt_count = 1
        item.status = "RUNNING"
        item.attempt_count = 1
        session.execute(text(
            "UPDATE budget_usage SET consumed_calls=1, consumed_output_tokens=2000, "
            "reserved_calls=0, reserved_output_tokens=0 WHERE id=:id"
        ), {"id": grant.budget_usage_id})
    elif job_status == "SUCCEEDED":
        job.status = "SUCCEEDED"
        job.attempt_count = 1
        job.finished_at = now
        item.status = "SUCCEEDED"
        item.attempt_count = 1
        run = FactExtractionRun(
            id=new_uuid(), job_id=job.id, item_id=item.id,
            source_record_id=record.id, attempt_no=1,
            content_hash=record.content_hash, status="SUCCEEDED",
            unresolved_json=[], prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="a" * 64, created_at=now,
        )
        session.add(run)
        session.flush()
        item.result_ref = run.id
        item.finished_at = now
        session.add(FactCandidate(
            id=new_uuid(), run_id=run.id, job_id=job.id, item_id=item.id,
            source_record_id=record.id, candidate_key="legacy-candidate",
            status="PENDING_REVIEW", evidence_status="LOCATABLE",
            statement="Legacy synthetic candidate", event_key="NONE",
            payload_json={"statement": "Legacy synthetic candidate"},
            content_hash=record.content_hash, created_at=now,
        ))
        session.execute(text(
            "UPDATE budget_usage SET consumed_calls=1, consumed_output_tokens=2000, "
            "reserved_calls=0, reserved_output_tokens=0 WHERE id=:id"
        ), {"id": grant.budget_usage_id})

    if with_call:
        call_status = "RUNNING" if job_status == "RUNNING" else (
            "FAILED" if job_status == "FAILED_RETRYABLE" else "SUCCEEDED"
        )
        session.add(ModelCall(
            id=new_uuid(), job_id=job.id, item_id=item.id, attempt_no=1,
            call_id=f"old-gateway-{owner_id}", trace_id="legacy-matrix", provider="fake",
            model="fake-model", prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="a" * 64, schema_version="fact-candidate-v1",
            status=call_status, input_tokens=494, output_tokens=1686,
            latency_ms=1, started_at=now, finished_at=now, created_at=now,
        ))
    session.commit()
    return {"job_id": job.id, "item_id": item.id, "grant_id": grant.id}


def test_0016_job_matrix_upgrades_preserves_snapshot_and_continues_allowed_work(db_path):
    run_alembic(db_path, revision="head")
    engine = create_database_engine(db_path)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    ids = {}
    try:
        with factory() as session:
            for name, status, with_call in [
                ("queued", "QUEUED", False),
                ("retry", "FAILED_RETRYABLE", True),
                ("running", "RUNNING", True),
                ("terminal", "SUCCEEDED", True),
                ("confirmed", "CONFIRMED", False),
                ("real", "QUEUED", False),
            ]:
                ids[name] = _scenario(session, f"legacy-{name}", job_status=status, with_call=with_call)
            real_grant = session.get(ModelGrant, ids["real"]["grant_id"])
            real_grant.provider = "bailian"
            real_grant.model = "qwen3.8-flash"
            real_grant.request_fingerprint = GrantService._fingerprint(
                real_grant.owner_id, real_grant.action, real_grant.provider,
                real_grant.model, real_grant.schema_version,
                real_grant.input_snapshot_json, real_grant.request_options_json,
            )
            # Model a legacy real job whose persisted identity already matches
            # its grant. This scenario targets missing approval, not job tampering.
            real_job = session.get(AnalysisJob, ids["real"]["job_id"])
            real_job.provider = real_grant.provider
            real_job.model = real_grant.model
            session.commit()
    finally:
        engine.dispose()

    # 真实执行 downgrade；低版本 upgrade 对 current 是空操作，不能省略断言。
    assert database_revision(db_path) == get_alembic_head()
    run_alembic(db_path, action="downgrade", revision="0017_external_approval")
    assert database_revision(db_path) == "0017_external_approval"
    run_alembic(db_path, action="downgrade", revision="0016_knowledge_input_hash")
    assert database_revision(db_path) == "0016_knowledge_input_hash"
    before, snapshot_columns = _snapshot(db_path)
    assert len(before["analysis_job"]) == 5
    assert "fact_candidate" in before
    pre_engine = create_database_engine(db_path)
    try:
        inspector = inspect(pre_engine)
        assert "settlement_status" not in {c["name"] for c in inspector.get_columns("model_call")}
        assert "external_approval_id" not in {c["name"] for c in inspector.get_columns("model_grant")}
        with pre_engine.connect() as connection:
            assert connection.execute(text(
                "SELECT output_tokens FROM model_call ORDER BY id LIMIT 1"
            )).scalar_one() == 1686
    finally:
        pre_engine.dispose()

    run_alembic(db_path, revision="head")
    assert database_revision(db_path) == get_alembic_head()
    after, _ = _snapshot(db_path, snapshot_columns)
    assert after == before

    engine = create_database_engine(db_path)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    dispatched = []

    def handler(item, attempt, sink):
        dispatched.append(item.job_id)
        return AttemptResult(
            status="NEEDS_REVIEW", output_tokens=1500 if attempt == 2 else 1000,
            result_ref=f"new-result-{attempt}",
        )

    worker = SingleWorker(factory, handler)
    try:
        with factory() as session:
            old_calls = session.query(ModelCall).all()
            assert old_calls
            assert all(call.settlement_status == "LEGACY" for call in old_calls)
            assert all(call.output_tokens == 1686 for call in old_calls)

        assert worker.recover_expired() == 1
        with factory() as session:
            running = session.get(AnalysisJob, ids["running"]["job_id"])
            assert running.status == "UNKNOWN_OUTCOME"
            assert running.items[0].status == "UNKNOWN_OUTCOME"
            assert session.query(ModelCall).filter_by(job_id=running.id).one().settlement_status == "LEGACY"

        for name in ("queued", "retry", "real"):
            job_id = ids[name]["job_id"]
            assert worker.claim_one(job_id) == job_id
            worker.execute(job_id)

        with factory() as session:
            confirmed = JobService(session).create(
                "legacy-confirmed", ids["confirmed"]["grant_id"], max_attempts=1,
                idempotency_key="confirmed-after-upgrade",
            )
            confirmed_id = confirmed.id
            session.commit()
        assert worker.claim_one(confirmed_id) == confirmed_id
        worker.execute(confirmed_id)

        assert ids["terminal"]["job_id"] not in dispatched
        assert ids["running"]["job_id"] not in dispatched
        assert ids["real"]["job_id"] not in dispatched
        assert set(dispatched) == {
            ids["queued"]["job_id"], ids["retry"]["job_id"], confirmed_id
        }

        with factory() as session:
            queued = session.get(AnalysisJob, ids["queued"]["job_id"])
            retry = session.get(AnalysisJob, ids["retry"]["job_id"])
            real = session.get(AnalysisJob, ids["real"]["job_id"])
            terminal = session.get(AnalysisJob, ids["terminal"]["job_id"])
            assert queued.status == "SUCCEEDED"
            assert retry.status == "SUCCEEDED"
            assert retry.items[0].attempt_count == 2
            assert len(retry.items[0].calls) == 2
            old_retry_call = next(call for call in retry.items[0].calls if call.attempt_no == 1)
            assert old_retry_call.settlement_status == "LEGACY"
            assert old_retry_call.output_tokens == 1686
            assert real.status == "SECURITY_BLOCKED"
            assert real.items[0].error_code == "EXTERNAL_APPROVAL_REQUIRED"
            assert session.query(ModelCall).filter_by(job_id=real.id).count() == 0
            assert terminal.status == "SUCCEEDED"
            terminal_run_id = terminal.items[0].result_ref
            terminal_run = session.get(FactExtractionRun, terminal_run_id)
            assert terminal_run is not None
            candidate = session.query(FactCandidate).filter_by(run_id=terminal_run_id).one()
            assert candidate.statement == "Legacy synthetic candidate"
            assert candidate.payload_json == {"statement": "Legacy synthetic candidate"}
            assert candidate.status == "PENDING_REVIEW"
            assert session.get(ModelGrant, ids["real"]["grant_id"]).provider == "bailian"
    finally:
        engine.dispose()
