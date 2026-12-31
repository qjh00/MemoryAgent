from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from app.config import ConfigurationError, Settings
from app.db.base import utc_now
from app.db.session import create_database_engine, create_session_factory
from app.identity.passwords import PasswordHasher
from app.identity.service import (
    DEFAULT_OWNER_ID,
    IdentityService,
    OwnerInitializationError,
    validate_owner_id,
)


def _hash_password() -> int:
    first = getpass.getpass("New password (at least 12 characters): ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        print("PASSWORDS_DO_NOT_MATCH", file=sys.stderr)
        return 2
    try:
        encoded = PasswordHasher().hash(first)
    except ValueError as exc:
        print(f"INVALID_PASSWORD: {exc}", file=sys.stderr)
        return 2
    print(encoded)
    print("Store this hash in MEMORY_AGENT_OWNER_PASSWORD_HASH; it is not saved by this command.", file=sys.stderr)
    return 0


def _init_owner(rotate_password: bool) -> int:
    try:
        settings = Settings.from_env()
        owner_id = validate_owner_id(os.environ.get("MEMORY_AGENT_OWNER_ID", DEFAULT_OWNER_ID))
        encoded_hash = os.environ.get("MEMORY_AGENT_OWNER_PASSWORD_HASH", "")
        if not encoded_hash:
            print("OWNER_PASSWORD_HASH_REQUIRED", file=sys.stderr)
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            session_factory = create_session_factory(engine)
            with session_factory() as session:
                result = IdentityService(session).initialize_owner(
                    owner_id=owner_id,
                    password_hash=encoded_hash,
                    rotate_password=rotate_password,
                )
                session.commit()
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError, OwnerInitializationError) as exc:
        # 异常消息不得包含密码哈希或数据库连接串。
        print(f"OWNER_INIT_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if result.created:
        print(f"OWNER_INITIALIZED owner_id={result.owner_id}")
    elif result.rotated:
        print(f"OWNER_PASSWORD_ROTATED owner_id={result.owner_id}; existing sessions revoked")
    else:
        print(f"OWNER_ALREADY_INITIALIZED owner_id={result.owner_id}; password unchanged")
    return 0


def _run_feishu() -> int:
    try:
        settings = Settings.from_env()
        if not settings.feishu_enabled:
            print("FEISHU_DISABLED: set MEMORY_AGENT_FEISHU_ENABLED=true", file=sys.stderr)
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            session_factory = create_session_factory(engine)
            with session_factory() as session:
                binding = IdentityService(session).get_binding()
                if binding is None:
                    print("OWNER_NOT_INITIALIZED", file=sys.stderr)
                    return 2
                owner_id = binding.owner_id

            from app.integrations.feishu.client import SDKReplyClient
            from app.integrations.feishu.handler import FeishuEventHandler
            from app.integrations.feishu.runner import (
                build_sdk_connection,
                run_long_connection,
            )

            reply_client = SDKReplyClient(
                settings.feishu_app_id, settings.feishu_app_secret
            )
            handler = FeishuEventHandler(
                session_factory=session_factory,
                owner_id=owner_id,
                settings=settings,
                reply_client=reply_client,
                clock=utc_now,
            )
            print("FEISHU_STARTING: private-chat text capture; real connection not yet verified")
            run_long_connection(
                settings,
                lambda: handler,
                connection_factory=build_sdk_connection,
            )
            return 0
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError) as exc:
        print(f"FEISHU_CONFIG_INVALID: {type(exc).__name__}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("FEISHU_STOPPED", file=sys.stderr)
        return 0


def _run_worker(*, once: bool, loop: bool, fake: bool) -> int:
    if once and loop:
        print("WORKER_MODE_CONFLICT: choose --once or --loop, not both", file=sys.stderr)
        return 2
    try:
        settings = Settings.from_env()
        if fake and settings.app_env == "prod":
            print("FAKE_GATEWAY_FORBIDDEN_IN_PROD", file=sys.stderr)
            return 2
        if not fake and settings.model_runtime_mode != "real":
            print(
                "MODEL_RUNTIME_FAKE: use --fake for demo, or set "
                "MODEL_RUNTIME_MODE=real with explicit approval for external calls",
                file=sys.stderr,
            )
            return 2
        if not fake and not settings.model_calls_enabled:
            print(
                "MODEL_CALLS_DISABLED: enable the explicitly approved real gateway "
                "or use --fake in dev/test; no external call was made",
                file=sys.stderr,
            )
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            session_factory = create_session_factory(engine)
            from app.analysis_limits import Q07_WORKER_LEASE_SECONDS
            from app.jobs.dispatcher import ActionDispatcher
            from app.jobs.worker import SingleWorker

            gateway = None
            if fake:
                from app.model_gateway.demo import DemoFactGateway

                # 仅 CLI 合成演示使用；测试直接构造 FakeModelGateway，行为不变。
                gateway = DemoFactGateway()
            if gateway is None:
                from app.model_gateway.bailian import BailianGateway

                gateway = BailianGateway(settings)
            worker = SingleWorker(
                session_factory, ActionDispatcher(session_factory, gateway=gateway),
                worker_id="cli-worker-1", lease_seconds=Q07_WORKER_LEASE_SECONDS,
                rethrow_handler_errors=True,
            )
            if once:
                job_id = worker.run_once()
                print(f"WORKER_ONCE job_id={job_id or 'NONE'}")
                return 0
            print("WORKER_LOOP_STARTED: Ctrl+C to stop; one lease at a time")
            while True:
                job_id = worker.run_once()
                if job_id is None:
                    import time

                    time.sleep(2)
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError) as exc:
        print(f"WORKER_CONFIG_INVALID: {type(exc).__name__}", file=sys.stderr)
        return 2
    except Exception as exc:
        # 不打印供应商正文、请求头、密钥或底层可能含 URL 的异常。
        from app.model_gateway.base import ModelGatewayError

        if isinstance(exc, ModelGatewayError):
            print(f"WORKER_MODEL_BLOCKED class={exc.error_class.value}", file=sys.stderr)
            return 2
        print(f"WORKER_FAILED type={type(exc).__name__}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("WORKER_STOPPED", file=sys.stderr)
        return 0


def _backup_now(reason: str, backup_root: str | None = None) -> int:
    from app.backup.service import BackupError, BackupService

    try:
        settings = Settings.from_env()
        database_path = Path(settings.database_path).resolve()
        project_root = Path(__file__).resolve().parent.parent
        root = Path(backup_root) if backup_root else project_root / "backup"
        result = BackupService(
            database_path, root,
            secondary_root=settings.backup_secondary_root,
        ).create_backup(reason=reason)
        secondary = (
            f" secondary={settings.backup_secondary_root}"
            if settings.backup_secondary_root else " secondary=not_configured"
        )
        print(
            f"BACKUP_READY id={result.backup_id} encrypted=false "
            f"path={result.database_path}{secondary}"
        )
        return 0
    except (ConfigurationError, BackupError, OSError) as exc:
        print(f"BACKUP_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


def _backup_retention() -> int:
    from app.backup.service import BackupService

    try:
        settings = Settings.from_env()
        database_path = Path(settings.database_path).resolve()
        # data/<db> 使用项目根 backup/；data/demo/<db> 同样向上找到项目根。
        project_root = Path(__file__).resolve().parent.parent
        root = project_root / "backup"
        result = BackupService(
            database_path, root,
            secondary_root=settings.backup_secondary_root,
        ).apply_retention()
        secondary = result.get("secondary", "not_configured")
        print(
            f"BACKUP_RETENTION deleted={result['deleted']} "
            f"retained={result['retained']} errors={result['errors']} "
            f"secondary={secondary}"
        )
        return 0 if result["errors"] == 0 else 1
    except ConfigurationError as exc:
        print(f"BACKUP_RETENTION_FAILED {type(exc).__name__}", file=sys.stderr)
        return 2


def _restore_isolated(manifest: str, isolation_dir: str, deletion_manifest: str) -> int:
    from app.backup.restore import RestoreService
    from app.backup.service import BackupError

    try:
        result = RestoreService(
            manifest, isolation_dir, deletion_manifest=deletion_manifest
        ).restore()
        print(
            f"RESTORE_READY_ISOLATED backup={result['backup_id']} "
            f"records={result['checks']['record_rows']} "
            f"visible={result['checks']['visible_records']} "
            f"report={result['report_path']} production_switched=false"
        )
        return 0
    except (BackupError, OSError, ValueError) as exc:
        print(f"RESTORE_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


def _demo_init(password: str) -> int:
    """Create an isolated synthetic owner/records and Q07 test budget."""
    from datetime import date, timedelta

    from sqlalchemy import select

    from app.analysis_limits import (
        Q07_MAX_CALLS_PER_BATCH,
        Q07_MAX_OUTPUT_TOKENS_PER_BATCH,
    )
    from app.budget.service import BudgetService
    from app.capture.models import SourceRecord
    from app.capture.service import CaptureService
    from app.identity.passwords import PasswordHasher
    from app.identity.service import IdentityService
    from app.model_gateway.demo import DEMO_RECORD_PREFIX

    # 早拒绝：prod 环境禁止 demo-init，不依赖 Settings 完整加载
    app_env = os.environ.get("APP_ENV", "dev")
    if app_env not in {"dev", "test"}:
        print("DEMO_INIT_FORBIDDEN_OUTSIDE_DEV_TEST", file=sys.stderr)
        return 2

    try:
        settings = Settings.from_env()
        if len(password) < 12:
            print("DEMO_PASSWORD_TOO_SHORT: at least 12 characters", file=sys.stderr)
            return 2
        database_path = Path(settings.database_path).resolve()
        if "demo" not in database_path.stem.lower():
            print(
                "DEMO_DATABASE_PATH_REQUIRED: use a separate path whose filename contains 'demo'; "
                "the default/real database is never modified by demo-init",
                file=sys.stderr,
            )
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            session_factory = create_session_factory(engine)
            owner_id = DEFAULT_OWNER_ID
            with session_factory() as session:
                identity = IdentityService(session)
                binding = identity.get_binding()
                if binding is None:
                    identity.initialize_owner(
                        owner_id=owner_id,
                        password_hash=PasswordHasher().hash(password),
                    )
                elif binding.owner_id != owner_id:
                    print(
                        "DEMO_DATABASE_HAS_DIFFERENT_OWNER: use a separate demo database",
                        file=sys.stderr,
                    )
                    return 2

                from app.budget.models import BudgetPolicy

                policy = session.scalar(
                    select(BudgetPolicy).where(
                        BudgetPolicy.owner_id == owner_id,
                        BudgetPolicy.is_active.is_(True),
                    )
                )
                if policy is None:
                    BudgetService(session).create_q07_policy(
                        owner_id,
                        max_total_calls=Q07_MAX_CALLS_PER_BATCH,
                        max_total_output_tokens=Q07_MAX_OUTPUT_TOKENS_PER_BATCH,
                        expires_at=utc_now() + timedelta(days=7),
                        is_test_only=True,
                    )
                capture = CaptureService(session)
                samples = (
                    ("demo-a", "2026-12-14", f"{DEMO_RECORD_PREFIX}2026年12月14日，小林在合成城市整理了一本关于记忆的书。"),
                    ("demo-b", "2026-12-14", f"{DEMO_RECORD_PREFIX}2026年12月14日，小林决定每天花十分钟记录一件普通小事。"),
                    ("demo-c", "2026-12-13", "这是一条不含真实个人信息的演示文本，可用于手动整理或测试无候选结果。"),
                )
                created = 0
                for key, record_day, text in samples:
                    existing = session.scalar(
                        select(SourceRecord).where(
                            SourceRecord.owner_id == owner_id,
                            SourceRecord.current_text == text,
                            SourceRecord.deleted_at.is_(None),
                        )
                    )
                    if existing is not None:
                        record = existing
                    else:
                        record = capture.create_text_record(
                            owner_id=owner_id, text=text, form_key=key,
                            record_kind=(
                                "MEMORY" if text.startswith(DEMO_RECORD_PREFIX)
                                else "UNCLASSIFIED"
                            ),
                        )
                        created += 1
                    if (
                        text.startswith(DEMO_RECORD_PREFIX)
                        and record.record_kind == "UNCLASSIFIED"
                    ):
                        record.record_kind = "MEMORY"
                    date.fromisoformat(record_day)
                    record.record_date = record_day
                session.commit()
                print(
                    f"DEMO_READY owner={owner_id} created_records={created} "
                    "budget=Q07_TEST calls=20 output_tokens=40000 "
                    "external_calls=false"
                )
                for key, _day, _text in samples:
                    row = session.scalar(select(SourceRecord).where(
                        SourceRecord.owner_id == owner_id,
                        SourceRecord.current_text == dict((k, t) for k, _d, t in samples)[key],
                    ))
                    if row is not None:
                        print(f"DEMO_RECORD {key} {row.id} day={row.record_date}")
                print("DEMO_NEXT: start Web, create FACT_EXTRACT grants, then run-worker --once --fake")
                return 0
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError) as exc:
        print(f"DEMO_INIT_FAILED {type(exc).__name__}", file=sys.stderr)
        return 2


def _v02_smoke_demo_init(password: str) -> int:
    from app.grants.smoke import SmokeCommandError, create_smoke_demo_record

    try:
        settings = Settings.from_env()
        if settings.app_env != "dev":
            print("V02_SMOKE_DEV_REQUIRED", file=sys.stderr)
            return 2
        if len(password) < 12:
            print("V02_SMOKE_PASSWORD_TOO_SHORT", file=sys.stderr)
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            factory = create_session_factory(engine)
            with factory() as session:
                identity = IdentityService(session)
                binding = identity.get_binding()
                if binding is None:
                    identity.initialize_owner(
                        owner_id=DEFAULT_OWNER_ID,
                        password_hash=PasswordHasher().hash(password),
                    )
                elif binding.owner_id != DEFAULT_OWNER_ID:
                    print("V02_SMOKE_OWNER_MISMATCH", file=sys.stderr)
                    return 2
                record = create_smoke_demo_record(
                    session,
                    owner_id=DEFAULT_OWNER_ID,
                    database_path=Path(settings.database_path),
                )
                session.commit()
                print(f"V02_SMOKE_DEMO_READY record_id={record.id}")
                return 0
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError, SmokeCommandError) as exc:
        print(f"V02_SMOKE_DEMO_BLOCKED code={getattr(exc, 'code', type(exc).__name__)}", file=sys.stderr)
        return 2


def _approve_v02_smoke(phrase: str) -> int:
    from app.grants.smoke import (
        WEB_SMOKE_MAX_OUTPUT_TOKENS,
        WEB_SMOKE_MODEL,
        SmokeCommandError,
        approve_synthetic_smoke,
    )

    try:
        settings = Settings.from_env()
        if settings.app_env != "dev" or settings.model_runtime_mode != "real":
            print("V02_APPROVAL_REAL_DEV_REQUIRED", file=sys.stderr)
            return 2
        if settings.model_name != WEB_SMOKE_MODEL or not settings.model_calls_enabled:
            print("V02_APPROVAL_MODEL_CONFIG_MISMATCH", file=sys.stderr)
            return 2
        if settings.model_api_key is None or not settings.model_api_key.get_secret_value():
            print("V02_APPROVAL_API_KEY_REQUIRED", file=sys.stderr)
            return 2
        engine = create_database_engine(settings.database_path)
        try:
            factory = create_session_factory(engine)
            with factory() as session:
                approval = approve_synthetic_smoke(
                    session,
                    owner_id=DEFAULT_OWNER_ID,
                    database_path=Path(settings.database_path),
                    phrase=phrase,
                    provider="bailian",
                    model=settings.model_name,
                    max_calls=1,
                    max_output_tokens=WEB_SMOKE_MAX_OUTPUT_TOKENS,
                )
                session.commit()
                print(
                    f"V02_SMOKE_APPROVED approval_id={approval.id} "
                    "records=1 max_calls=1 max_attempts=1 reserved_output=2000"
                )
                return 0
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError, SmokeCommandError) as exc:
        session = locals().get("session")
        if session is not None:
            session.rollback()
        print(f"V02_APPROVAL_BLOCKED code={getattr(exc, 'code', type(exc).__name__)}", file=sys.stderr)
        return 2


def _e06_qwen_run() -> int:
    """Closed one-shot E06 entry; new sends require exact v0.2 approval."""
    print(
        "E06_LEGACY_BATCH_CLOSED: this historical three-record approval cannot be "
        "reused; create a new exact v0.2 approval instead.",
        file=sys.stderr,
    )
    return 2


def _e06_qwen_run_legacy_disabled() -> int:
    """Historical implementation retained for audit; not reachable from CLI."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.analysis_limits import Q07_OUTPUT_TOKENS_PER_CALL
    from app.budget.service import BudgetService
    from app.capture.models import SourceRecord
    from app.capture.service import CaptureService
    from app.grants.service import GrantService
    from app.jobs.models import AnalysisJob, ModelCall
    from app.jobs.service import JobService
    from app.jobs.worker import SingleWorker
    from app.jobs.dispatcher import ActionDispatcher
    from app.model_gateway.bailian import BailianGateway
    from app.workflows.models import FactCandidate, FactExtractionRun

    expected_url = "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    expected_texts = (
        "演示记录（非真实个人数据）：2026年12月14日，小林在合成城市整理了一本关于记忆的书。",
        "演示记录（非真实个人数据）：2026年12月14日，小林决定每天花十分钟记录一件普通小事。",
        "这是一条不含真实个人信息的演示文本，可用于手动整理或测试无候选结果。",
    )
    try:
        settings = Settings.from_env()
        database_path = Path(settings.database_path).resolve()
        if database_path.stem != "e06-qwen-demo":
            print("E06_DB_REQUIRED: use data/demo/e06-qwen-demo.sqlite3", file=sys.stderr)
            return 2
        if settings.app_env not in {"dev", "test"} or settings.app_env == "test":
            print("E06_ENV_REQUIRED_DEV", file=sys.stderr)
            return 2
        if not settings.model_calls_enabled:
            print("E06_MODEL_CALLS_DISABLED", file=sys.stderr)
            return 2
        if settings.model_name != "qwen3.8-flash":
            print("E06_MODEL_MISMATCH", file=sys.stderr)
            return 2
        if settings.model_base_url != expected_url:
            print("E06_URL_MISMATCH", file=sys.stderr)
            return 2
        if settings.model_max_output_tokens != Q07_OUTPUT_TOKENS_PER_CALL:
            print("E06_OUTPUT_LIMIT_MISMATCH", file=sys.stderr)
            return 2
        if settings.model_api_key is None or not settings.model_api_key.get_secret_value():
            print("E06_API_KEY_REQUIRED", file=sys.stderr)
            return 2

        engine = create_database_engine(settings.database_path)
        try:
            factory = create_session_factory(engine)
            with factory() as session:
                records = list(session.scalars(select(SourceRecord).where(
                    SourceRecord.owner_id == DEFAULT_OWNER_ID,
                    SourceRecord.deleted_at.is_(None),
                )).all())
                if len(records) != 3 or {r.current_text for r in records} != set(expected_texts):
                    print("E06_SCOPE_MISMATCH: exactly the three approved demo texts are required", file=sys.stderr)
                    return 2
                if session.scalar(select(func.count()).select_from(AnalysisJob)) != 0:
                    print("E06_ALREADY_RUN: this one-shot database already has a job", file=sys.stderr)
                    return 2

                capture = CaptureService(session)
                for record in records:
                    if record.record_kind != "MEMORY":
                        capture.update_metadata(
                            owner_id=DEFAULT_OWNER_ID,
                            record_id=record.id,
                            expected_version=record.version,
                            record_kind="MEMORY",
                            privacy_level=record.privacy_level,
                            event_time_precision=record.event_time_precision,
                            event_time_value=record.event_time_value,
                            event_time_text=record.event_time_text,
                        )
                policy = BudgetService(session).create_q07_policy(
                    DEFAULT_OWNER_ID,
                    max_total_calls=3,
                    max_total_output_tokens=3 * Q07_OUTPUT_TOKENS_PER_CALL,
                    expires_at=utc_now() + timedelta(hours=1),
                    is_test_only=True,
                )
                grant_service = GrantService(session)
                grant = grant_service.preview(
                    DEFAULT_OWNER_ID,
                    "FACT_EXTRACT",
                    [r.id for r in records],
                    provider="bailian",
                    model="qwen3.8-flash",
                    schema_version="fact-candidate-v1",
                    trace_id="e06-qwen38flash-20261214",
                )
                grant = grant_service.confirm(
                    DEFAULT_OWNER_ID, grant.id, grant.request_fingerprint,
                    idempotency_key="e06-qwen-approved-confirm-v1",
                )
                job = JobService(session).create(
                    DEFAULT_OWNER_ID, grant.id, max_attempts=1,
                    idempotency_key="e06-qwen-approved-job-v1",
                    trace_id="e06-qwen38flash-20261214",
                )
                job_id = job.id
                session.commit()

            gateway = BailianGateway(settings)
            worker = SingleWorker(
                factory,
                ActionDispatcher(factory, gateway=gateway),
                worker_id="e06-qwen-one-shot",
                lease_seconds=180,
                rethrow_handler_errors=True,
            )
            executed_job_id = worker.run_once()
            if executed_job_id != job_id:
                print("E06_JOB_CLAIM_MISMATCH", file=sys.stderr)
                return 2

            with factory() as session:
                job = session.get(AnalysisJob, job_id)
                calls = list(session.scalars(select(ModelCall).where(
                    ModelCall.job_id == job_id
                )).all())
                runs = list(session.scalars(select(FactExtractionRun).where(
                    FactExtractionRun.job_id == job_id
                )).all())
                candidates = list(session.scalars(select(FactCandidate).where(
                    FactCandidate.job_id == job_id
                )).all())
                input_tokens = [c.input_tokens for c in calls if c.input_tokens is not None]
                output_tokens = [c.output_tokens for c in calls if c.output_tokens is not None]
                print(
                    f"E06_RESULT job={job_id} status={job.status} "
                    f"items={len(job.items)} calls={len(calls)} "
                    f"call_statuses={','.join(c.status for c in calls)} "
                    f"input_tokens={sum(input_tokens) if len(input_tokens)==len(calls) else 'unknown'} "
                    f"output_tokens={sum(output_tokens) if len(output_tokens)==len(calls) else 'unknown'} "
                    f"runs={len(runs)} candidates={len(candidates)} "
                    f"prompt_versions={','.join(sorted({c.prompt_version for c in calls}))} "
                    f"estimated_cost_cny_by_list_price=pending"
                )
                return 0 if job.status == "SUCCEEDED" else 1
        finally:
            engine.dispose()
    except (ConfigurationError, ValueError) as exc:
        print(f"E06_BLOCKED type={type(exc).__name__}", file=sys.stderr)
        return 2
    except Exception as exc:
        from app.model_gateway.base import ModelGatewayError

        if isinstance(exc, ModelGatewayError):
            print(f"E06_MODEL_BLOCKED class={exc.error_class.value}", file=sys.stderr)
            return 2
        print(f"E06_FAILED type={type(exc).__name__}", file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="memory-agent")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("hash-password", help="interactively generate an Argon2 hash")
    init_parser = subparsers.add_parser("init-owner", help="initialize the single Web owner")
    init_parser.add_argument("--rotate-password", action="store_true")
    subparsers.add_parser("run-feishu", help="run the explicit Feishu long-connection capture process")
    worker_parser = subparsers.add_parser("run-worker", help="run queued model jobs with action dispatch")
    worker_mode = worker_parser.add_mutually_exclusive_group()
    worker_mode.add_argument("--once", action="store_true", help="process at most one queued job then exit")
    worker_mode.add_argument("--loop", action="store_true", help="poll continuously until interrupted (default)")
    worker_parser.add_argument("--fake", action="store_true", help="explicitly use deterministic local demo responses in dev/test")
    demo_parser = subparsers.add_parser("demo-init", help="initialize isolated synthetic owner, records and Q07 test budget")
    demo_parser.add_argument("--password", required=True, help="new demo owner password (only used on first initialization)")
    subparsers.add_parser(
        "create-v02-smoke-demo",
        help="create only WEB-SMOKE-01 in a separate *demo* database",
    ).add_argument("--password", required=True, help="new local demo owner password")
    approve_smoke_parser = subparsers.add_parser(
        "approve-synthetic-smoke",
        help="explicitly approve the one fixed synthetic WEB-SMOKE-01 record",
    )
    approve_smoke_parser.add_argument("--phrase", required=True)
    subparsers.add_parser("e06-qwen-run", help="one approved three-record E06 run; requires exact e06-qwen-demo database")
    backup_parser = subparsers.add_parser("backup-now", help="create an unencrypted consistent SQLite backup")
    backup_parser.add_argument("--reason", choices=["DAILY", "PRE_HIGH_IMPACT", "MANUAL"], default="MANUAL")
    backup_parser.add_argument("--backup-root", help="override backup directory (for isolated drills)")
    subparsers.add_parser("backup-retention", help="delete expired valid system backups only")
    restore_parser = subparsers.add_parser("restore-isolated", help="verify and restore a backup into an isolated directory")
    restore_parser.add_argument("--manifest", required=True)
    restore_parser.add_argument("--isolation-dir", required=True)
    restore_parser.add_argument("--deletion-manifest", required=True)

    args = parser.parse_args(argv)
    if args.command == "hash-password":
        return _hash_password()
    if args.command == "init-owner":
        return _init_owner(args.rotate_password)
    if args.command == "demo-init":
        return _demo_init(args.password)
    if args.command == "create-v02-smoke-demo":
        return _v02_smoke_demo_init(args.password)
    if args.command == "approve-synthetic-smoke":
        return _approve_v02_smoke(args.phrase)
    if args.command == "e06-qwen-run":
        return _e06_qwen_run()
    if args.command == "run-feishu":
        return _run_feishu()
    if args.command == "run-worker":
        return _run_worker(once=args.once, loop=args.loop, fake=args.fake)
    if args.command == "backup-now":
        return _backup_now(args.reason, args.backup_root)
    if args.command == "backup-retention":
        return _backup_retention()
    if args.command == "restore-isolated":
        return _restore_isolated(args.manifest, args.isolation_dir, args.deletion_manifest)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
