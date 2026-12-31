from __future__ import annotations

from pathlib import Path

from alembic import command
from sqlalchemy import inspect, text

from tests.db.conftest import database_revision, run_alembic


def test_empty_database_upgrades_to_expected_foundation(db_path: Path) -> None:
    run_alembic(db_path, revision="0001_initial")

    from app.db.session import create_database_engine

    engine = create_database_engine(db_path)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {"app_user", "audit_log", "idempotency_record"} <= tables

        user_columns = {column["name"] for column in inspector.get_columns("app_user")}
        assert {"id", "display_name", "status", "created_at", "updated_at"} <= user_columns

        audit_columns = {column["name"] for column in inspector.get_columns("audit_log")}
        assert {
            "id",
            "owner_id",
            "actor_type",
            "action",
            "entity_type",
            "entity_id",
            "request_id",
            "trace_id",
            "metadata_json",
            "created_at",
        } <= audit_columns

        idem_columns = {column["name"] for column in inspector.get_columns("idempotency_record")}
        assert {
            "id",
            "owner_id",
            "idempotency_key",
            "request_hash",
            "state",
            "response_status",
            "response_body_ref",
            "expires_at",
            "created_at",
            "updated_at",
        } <= idem_columns

        uniques = inspector.get_unique_constraints("idempotency_record")
        assert any(
            set(item["column_names"]) == {"owner_id", "idempotency_key"}
            for item in uniques
        )

        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert version == "0001_initial"
    finally:
        engine.dispose()


def test_identity_database_upgrades_to_capture_head(db_path: Path) -> None:
    run_alembic(db_path, revision="0003_capture")
    run_alembic(db_path, revision="0004_feishu")

    from app.db.session import create_database_engine

    engine = create_database_engine(db_path)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert {
            "owner_binding",
            "owner_credential",
            "auth_session",
            "login_attempt_state",
            "source_record",
        } <= tables
        assert {"app_user", "audit_log", "idempotency_record"} <= tables
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert version == "0004_feishu"
            indexes = connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='index'")
            ).scalars().all()
            assert "uq_source_feishu_message" in indexes
    finally:
        engine.dispose()


def test_v02_settlement_upgrade_preserves_legacy_call_and_budget(db_path: Path) -> None:
    run_alembic(db_path, revision="0016_knowledge_input_hash")
    from app.db.session import create_database_engine

    engine = create_database_engine(db_path)
    try:
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO app_user (id, display_name, status, created_at, updated_at)
                VALUES ('legacy-owner', 'legacy', 'ACTIVE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """))
            connection.execute(text("""
                INSERT INTO budget_policy (
                    id, owner_id, name, is_active, is_test_only, max_records_per_batch,
                    max_calls_per_batch, max_total_calls, max_output_tokens_per_batch,
                    max_total_output_tokens, output_tokens_per_call, created_at, updated_at
                ) VALUES (
                    'legacy-policy', 'legacy-owner', 'legacy', 1, 1, 1, 1, 3,
                    100, 300, 100, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """))
            connection.execute(text("""
                INSERT INTO budget_usage (
                    id, policy_id, reserved_calls, consumed_calls,
                    reserved_output_tokens, consumed_output_tokens, created_at, updated_at
                ) VALUES (
                    'legacy-usage', 'legacy-policy', 0, 1, 0, 1686,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """))
            connection.execute(text("""
                INSERT INTO source_record (
                    id, owner_id, source_type, record_kind, privacy_level,
                    current_text, content_hash, content_version, version,
                    received_at, record_date, record_timezone,
                    event_time_precision, event_time_status, created_at, updated_at
                ) VALUES (
                    'legacy-record', 'legacy-owner', 'WEB', 'MEMORY', 'NORMAL',
                    'legacy synthetic', :hash, 1, 1, CURRENT_TIMESTAMP,
                    '2026-12-16', 'Asia/Shanghai', 'UNKNOWN', 'NONE',
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """), {"hash": "a" * 64})
            connection.execute(text("""
                INSERT INTO model_grant (
                    id, owner_id, action, provider, model, schema_version, status,
                    request_fingerprint, input_snapshot_json, scope_snapshot_json,
                    record_count, excluded_strict_count, expires_at,
                    budget_policy_id, budget_usage_id, budget_state, trace_id,
                    created_at, updated_at
                ) VALUES (
                    'legacy-grant', 'legacy-owner', 'FACT_EXTRACT', 'fake',
                    'fake-model', 'fact-candidate-v1', 'CONSUMED', :fingerprint,
                    '[]', '{}', 1, 0, CURRENT_TIMESTAMP,
                    'legacy-policy', 'legacy-usage', 'CONSUMED', 'legacy-trace',
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """), {"fingerprint": "b" * 64})
            connection.execute(text("""
                INSERT INTO analysis_job (
                    id, owner_id, grant_id, action, provider, model, schema_version,
                    status, max_attempts, attempt_count, initial_reserved_calls,
                    initial_released_calls, idempotency_key, request_hash, trace_id,
                    lease_version, available_at, cancel_requested, unknown_outcome,
                    created_at, updated_at
                ) VALUES (
                    'legacy-job', 'legacy-owner', 'legacy-grant', 'FACT_EXTRACT',
                    'fake', 'fake-model', 'fact-candidate-v1', 'SUCCEEDED', 1, 1,
                    1, 0, 'legacy-job-key', :request_hash, 'legacy-trace', 0,
                    CURRENT_TIMESTAMP, 0, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """), {"request_hash": "c" * 64})
            connection.execute(text("""
                INSERT INTO analysis_item (
                    id, job_id, source_record_id, position, input_content_version,
                    input_content_hash, status, attempt_count, created_at, updated_at
                ) VALUES (
                    'legacy-item', 'legacy-job', 'legacy-record', 0, 1, :hash,
                    'SUCCEEDED', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """), {"hash": "a" * 64})
            connection.execute(text("""
                INSERT INTO model_call (
                    id, job_id, item_id, attempt_no, call_id, trace_id, provider,
                    model, prompt_id, prompt_version, prompt_sha256, schema_version,
                    status, input_tokens, output_tokens, latency_ms,
                    started_at, finished_at, created_at
                ) VALUES (
                    'legacy-call', 'legacy-job', 'legacy-item', 1,
                    'legacy-gateway-call', 'legacy-trace', 'fake', 'fake-model',
                    'fact.v1', 'v1', :prompt_hash, 'fact-candidate-v1', 'SUCCEEDED',
                    494, 1686, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
            """), {"prompt_hash": "d" * 64})
        run_alembic(db_path, revision="0018_call_settlement")
        with engine.connect() as connection:
            values = connection.execute(text(
                "SELECT consumed_calls, consumed_output_tokens FROM budget_usage WHERE id='legacy-usage'"
            )).one()
            assert tuple(values) == (1, 1686)
            legacy_call = connection.execute(text(
                "SELECT output_tokens, reserved_output_tokens, settlement_status "
                "FROM model_call WHERE id='legacy-call'"
            )).one()
            assert tuple(legacy_call) == (1686, None, "LEGACY")
        inspector = inspect(engine)
        columns = {c["name"]: c for c in inspector.get_columns("model_call")}
        assert columns["settlement_status"]["default"] == "'LEGACY'"
        run_alembic(db_path, action="downgrade", revision="0017_external_approval")
        assert database_revision(db_path) == "0017_external_approval"
        # 0018 downgrade drops new columns but must not touch existing budget values.
        with engine.connect() as connection:
            values = connection.execute(text(
                "SELECT consumed_calls, consumed_output_tokens FROM budget_usage WHERE id='legacy-usage'"
            )).one()
            assert tuple(values) == (1, 1686)
        run_alembic(db_path, revision="0018_call_settlement")
        assert database_revision(db_path) == "0018_call_settlement"
        with engine.connect() as connection:
            legacy_call = connection.execute(text(
                "SELECT output_tokens, reserved_output_tokens, settlement_status "
                "FROM model_call WHERE id='legacy-call'"
            )).one()
            assert tuple(legacy_call) == (1686, None, "LEGACY")
    finally:
        engine.dispose()


def test_upgrade_head_is_idempotent(migrated_db_path: Path) -> None:
    run_alembic(migrated_db_path)
    run_alembic(migrated_db_path)
    run_alembic(migrated_db_path, action="current")


def test_downgrade_base_removes_foundation_tables(db_path: Path) -> None:
    run_alembic(db_path)

    from alembic.config import Config

    from tests.db.conftest import ROOT

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["db_path"] = str(db_path)
    command.downgrade(config, "base")

    from app.db.session import create_database_engine

    engine = create_database_engine(db_path)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "app_user" not in tables
        assert "audit_log" not in tables
        assert "idempotency_record" not in tables
        assert "owner_binding" not in tables
        assert "owner_credential" not in tables
        assert "auth_session" not in tables
        assert "login_attempt_state" not in tables
        assert "source_record" not in tables
        with engine.connect() as connection:
            indexes = connection.execute(
                text("SELECT name FROM sqlite_master WHERE type='index'")
            ).scalars().all()
            assert "uq_source_feishu_message" not in indexes
    finally:
        engine.dispose()
