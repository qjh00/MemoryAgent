from __future__ import annotations

import hashlib
import json
import re
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analysis_limits import Q07_GRANT_TTL, Q07_MAX_ATTEMPTS
from app.audit.service import AuditService
from app.budget.models import BudgetPolicy
from app.budget.service import BudgetError, BudgetService
from app.capture.models import SourceRecord
from app.db.base import new_uuid, utc_now
from app.grants.models import ModelGrant
from app.idempotency.service import (
    IdempotencyKeyReusedError,
    IdempotencyService,
)

ACTIONS = {
    "FACT_EXTRACT": {"UNCLASSIFIED", "MEMORY"},
    "STYLE_REWRITE": {"MEMORY"},
    "KNOWLEDGE_ORGANIZE": {"KNOWLEDGE"},
}
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
GRANT_TTL = Q07_GRANT_TTL
SAFE_TRACE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$")


class GrantError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class GrantService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def preview(
        self,
        owner_id: str,
        action: str,
        record_ids: list[str],
        *,
        provider: str = "fake",
        model: str = "fake-model",
        schema_version: str = "synthetic-output-v1",
        trace_id: str = "system",
        options: dict | None = None,
    ) -> ModelGrant:
        if action not in ACTIONS or not SAFE_TRACE_PATTERN.fullmatch(trace_id):
            raise GrantError("GRANT_INVALID_SELECTION")
        if not isinstance(record_ids, list) or not record_ids:
            raise GrantError("GRANT_INVALID_SELECTION")
        if any(not isinstance(value, str) or not UUID_PATTERN.fullmatch(value) for value in record_ids):
            raise GrantError("GRANT_INVALID_SELECTION")

        requested = list(dict.fromkeys(record_ids))
        if len(requested) > 500:
            raise GrantError("GRANT_INVALID_SELECTION")
        request_options = self._validated_options(action, options)
        archive_by_record = {}
        if request_options.get("source_type") == "ARCHIVE":
            from app.review.models import CurrentArchive

            archive_by_record = {
                archive.source_record_id: archive
                for archive in self.session.scalars(select(CurrentArchive).where(
                    CurrentArchive.owner_id == owner_id,
                    CurrentArchive.source_record_id.in_(requested),
                )).all()
            }
        records = self.session.scalars(
            select(SourceRecord).where(
                SourceRecord.owner_id == owner_id,
                SourceRecord.id.in_(requested),
            )
        ).all()
        by_id = {record.id: record for record in records}
        allowed: list[SourceRecord] = []
        strict_count = 0
        scope_snapshot: list[dict] = []
        for record_id in requested:
            record = by_id.get(record_id)
            if record is None or record.deleted_at is not None:
                scope_snapshot.append({"record_id": record_id, "decision": "NOT_FOUND_OR_DELETED"})
                continue
            if record.privacy_level == "STRICT":
                strict_count += 1
                scope_snapshot.append({"record_id": record_id, "decision": "EXCLUDED_STRICT"})
                continue
            if record.record_kind not in ACTIONS[action]:
                scope_snapshot.append({"record_id": record_id, "decision": "EXCLUDED_KIND"})
                continue
            if request_options.get("source_type") == "ARCHIVE" and record.id not in archive_by_record:
                scope_snapshot.append({"record_id": record_id, "decision": "EXCLUDED_NO_ARCHIVE"})
                continue
            allowed.append(record)
            scope_snapshot.append({"record_id": record_id, "decision": "INCLUDED"})

        if not allowed:
            raise GrantError("GRANT_INVALID_SELECTION")
        budget = BudgetService(self.session)
        try:
            policy = budget.active_policy_for_identity(
                owner_id, provider=provider, model=model
            )
        except BudgetError as exc:
            raise GrantError(exc.code) from None
        if len(allowed) > policy.max_records_per_batch:
            raise GrantError("GRANT_INVALID_SELECTION")
        try:
            # Preview is a read-only admission check, not a reservation.
            # Confirm performs the atomic conditional reservation afterwards.
            budget.assert_can_start_attempt(
                policy,
                additional_calls=len(allowed),
                output_tokens=len(allowed) * policy.output_tokens_per_call,
            )
        except BudgetError as exc:
            raise GrantError(exc.code) from None
        external_approval = None
        if provider != "fake":
            from app.grants.external_policy import ExternalApprovalError, ExternalApprovalService

            try:
                external_approval = ExternalApprovalService(self.session).resolve_for_preview(
                    owner_id,
                    policy=policy,
                    provider=provider,
                    model=model,
                    action=action,
                    records=allowed,
                )
            except ExternalApprovalError as exc:
                raise GrantError(exc.code) from None

        snapshot = [self._item(record) for record in allowed]
        if request_options.get("source_type") == "ARCHIVE":
            from app.styles.workflow import hash_archive_text

            request_options["archive_snapshot"] = {
                record.id: {
                    "archive_id": archive_by_record[record.id].id,
                    "version": archive_by_record[record.id].version,
                    "hash": hash_archive_text(archive_by_record[record.id].current_text),
                }
                for record in allowed
            }
        fingerprint = self._fingerprint(
            owner_id, action, provider, model, schema_version, snapshot, request_options
        )
        now = utc_now()
        grant = ModelGrant(
            id=new_uuid(),
            owner_id=owner_id,
            action=action,
            provider=provider,
            model=model,
            schema_version=schema_version,
            status="PREVIEW",
            request_fingerprint=fingerprint,
            input_snapshot_json=snapshot,
            scope_snapshot_json=scope_snapshot,
            request_options_json=request_options,
            record_count=len(snapshot),
            excluded_strict_count=strict_count,
            expires_at=now + GRANT_TTL,
            confirmed_at=None,
            consumed_at=None,
            idempotency_key=None,
            budget_policy_id=None,
            budget_usage_id=None,
            budget_state="NONE",
            trace_id=trace_id,
            external_approval_id=external_approval.id if external_approval else None,
            created_at=now,
            updated_at=now,
        )
        self.session.add(grant)
        self.session.flush()
        AuditService(self.session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="MODEL_GRANT_PREVIEWED",
            entity_type="MODEL_GRANT",
            entity_id=grant.id,
            trace_id=trace_id,
            metadata={
                "grant_id": grant.id,
                "record_count": grant.record_count,
                "excluded_count": strict_count,
            },
        )
        self.session.flush()
        return grant

    def get_for_owner(self, owner_id: str, grant_id: str) -> ModelGrant:
        if not UUID_PATTERN.fullmatch(grant_id):
            raise GrantError("GRANT_NOT_FOUND")
        grant = self.session.scalar(
            select(ModelGrant).where(
                ModelGrant.id == grant_id,
                ModelGrant.owner_id == owner_id,
            )
        )
        if grant is None:
            raise GrantError("GRANT_NOT_FOUND")
        return grant

    def confirm(
        self,
        owner_id: str,
        grant_id: str,
        fingerprint: str,
        *,
        idempotency_key: str,
    ) -> ModelGrant:
        grant = self.get_for_owner(owner_id, grant_id)
        if not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
            raise GrantError("GRANT_FINGERPRINT_MISMATCH")

        request_hash = hashlib.sha256(
            f"grant-confirm:{grant.id}:{fingerprint}".encode()
        ).hexdigest()
        idempotency = IdempotencyService(self.session)
        try:
            reservation = idempotency.reserve(owner_id, idempotency_key, request_hash)
        except IdempotencyKeyReusedError:
            raise GrantError("GRANT_IDEMPOTENCY_REUSED") from None
        except Exception:
            raise GrantError("GRANT_STATE_INVALID") from None

        # 先落盘当前事务的显式变更；等待幂等冲突后刷新，避免沿用旧 PREVIEW。
        self.session.flush()
        self.session.refresh(grant)
        if not reservation.should_execute:
            if grant.status == "CONFIRMED":
                return grant
            raise GrantError("GRANT_STATE_INVALID")
        if grant.status == "CONFIRMED" and grant.idempotency_key == idempotency_key:
            return grant
        if grant.status != "PREVIEW":
            raise GrantError("GRANT_STATE_INVALID")
        if grant.expires_at <= utc_now():
            grant.status = "EXPIRED"
            raise GrantError("GRANT_EXPIRED")
        if fingerprint != grant.request_fingerprint:
            raise GrantError("GRANT_FINGERPRINT_MISMATCH")

        current_records = self.assert_scope_current(grant)
        budget = BudgetService(self.session)
        try:
            if grant.budget_policy_id is not None:
                policy = self.session.get(BudgetPolicy, grant.budget_policy_id)
                if (
                    policy is None
                    or policy.owner_id != owner_id
                    or not policy.is_active
                    or (policy.expires_at is not None and policy.expires_at <= utc_now())
                    or policy.usage is None
                ):
                    raise GrantError("BUDGET_POLICY_REQUIRED")
            else:
                policy = budget.active_policy_for_identity(
                    owner_id, provider=grant.provider, model=grant.model
                )
            calls = grant.record_count
            tokens = policy.output_tokens_per_call * calls
            if calls > policy.max_calls_per_batch or tokens > policy.max_output_tokens_per_batch:
                raise BudgetError("BUDGET_BLOCKED")
            budget.reserve(policy, calls=calls, output_tokens=tokens)
        except BudgetError as exc:
            raise GrantError(exc.code) from None
        if grant.provider != "fake":
            from app.grants.external_policy import (
                ExternalApprovalError,
                ExternalApprovalService,
            )

            try:
                ExternalApprovalService(self.session).assert_grant_current(
                    grant, current_records, include_current=True,
                    policy=policy, require_unique=True,
                )
            except ExternalApprovalError as exc:
                raise GrantError(exc.code) from None

        confirmed_at = utc_now()
        claimed = self.session.execute(
            update(ModelGrant)
            .where(
                ModelGrant.id == grant.id,
                ModelGrant.owner_id == owner_id,
                ModelGrant.status == "PREVIEW",
                ModelGrant.request_fingerprint == fingerprint,
            )
            .values(
                status="CONFIRMED",
                confirmed_at=confirmed_at,
                idempotency_key=idempotency_key,
                updated_at=confirmed_at,
            )
        )
        if claimed.rowcount != 1:
            # 调用方必须回滚；这会撤销本次事务中的预算预留和幂等 IN_PROGRESS。
            raise GrantError("GRANT_STATE_INVALID")
        self.session.expire(grant)
        grant.budget_policy_id = policy.id
        grant.budget_usage_id = policy.usage.id
        grant.budget_state = "RESERVED"
        idempotency.complete(
            owner_id,
            idempotency_key,
            request_hash,
            response_status=200,
            response_body_ref=f"analysis/grants/{grant.id}",
        )
        AuditService(self.session).record(
            owner_id=owner_id,
            actor_type="USER",
            action="MODEL_GRANT_CONFIRMED",
            entity_type="MODEL_GRANT",
            entity_id=grant.id,
            trace_id=grant.trace_id,
            metadata={
                "grant_id": grant.id,
                "record_count": grant.record_count,
                "budget_state": "RESERVED",
            },
        )
        self.session.flush()
        return grant

    def assert_dispatch_allowed(
        self, owner_id: str, grant_id: str, *, max_attempts: int | None = None
    ) -> ModelGrant:
        grant = self.get_for_owner(owner_id, grant_id)
        if grant.status != "CONFIRMED" or grant.budget_state != "RESERVED":
            raise GrantError("GRANT_STATE_INVALID")
        if grant.expires_at <= utc_now():
            raise GrantError("GRANT_EXPIRED")
        records = self.assert_scope_current(grant)
        policy = None
        if grant.provider != "fake":
            from app.grants.external_policy import ExternalApprovalError, ExternalApprovalService

            if grant.budget_policy_id is not None:
                policy = self.session.get(BudgetPolicy, grant.budget_policy_id)
                if (
                    policy is None
                    or policy.owner_id != owner_id
                    or not policy.is_active
                    or (policy.expires_at is not None and policy.expires_at <= utc_now())
                    or policy.usage is None
                ):
                    raise GrantError("BUDGET_POLICY_REQUIRED")
            try:
                ExternalApprovalService(self.session).assert_grant_current(
                    grant, records, include_current=True, policy=policy,
                    require_unique=True, max_attempts=max_attempts,
                )
            except ExternalApprovalError as exc:
                raise GrantError(exc.code) from None
        return grant

    def assert_dispatchable(
        self,
        grant: ModelGrant,
        records: list[SourceRecord],
        *,
        max_attempts: int | None = None,
    ) -> None:
        """Worker-side approval recheck before budget conversion or handler input."""
        if grant.provider == "fake":
            return
        from app.grants.external_policy import ExternalApprovalError, ExternalApprovalService

        try:
            ExternalApprovalService(self.session).assert_grant_current(
                grant, records, include_current=True,
                require_unique=True, max_attempts=max_attempts,
            )
        except ExternalApprovalError as exc:
            raise GrantError(exc.code) from None

    def assert_job_current(self, grant: ModelGrant, job) -> None:
        """Bind executable job rows to the approved grant snapshot.

        Workflows read AnalysisItem.source_record_id, so validating only the
        grant's own snapshot would leave a tampered item/job bypass at the
        handler boundary. No request input is trusted here.
        """
        if (
            job.owner_id != grant.owner_id
            or job.grant_id != grant.id
            or job.action != grant.action
            or job.schema_version != grant.schema_version
            or job.request_options_json != grant.request_options_json
            or not 1 <= job.max_attempts <= Q07_MAX_ATTEMPTS
            or job.initial_reserved_calls != grant.record_count
            or job.initial_released_calls < 0
            or job.attempt_count < 0
        ):
            raise GrantError("GRANT_SCOPE_CHANGED")
        if job.provider != grant.provider or job.model != grant.model:
            raise GrantError("GRANT_MODEL_MISMATCH")
        snapshots = grant.input_snapshot_json
        items = sorted(job.items, key=lambda item: item.position)
        if len(items) != len(snapshots):
            raise GrantError("GRANT_SCOPE_CHANGED")
        for position, (item, snapshot) in enumerate(zip(items, snapshots, strict=True)):
            if (
                item.position != position
                or item.source_record_id != snapshot["record_id"]
                or item.input_content_hash != snapshot["content_hash"]
                or item.input_content_version != snapshot["content_version"]
            ):
                raise GrantError("GRANT_SCOPE_CHANGED")

    def consume(self, owner_id: str, grant_id: str) -> ModelGrant:
        grant = self.assert_dispatch_allowed(owner_id, grant_id)
        consumed_at = utc_now()
        claimed = self.session.execute(
            update(ModelGrant)
            .where(
                ModelGrant.id == grant.id,
                ModelGrant.owner_id == owner_id,
                ModelGrant.status == "CONFIRMED",
                ModelGrant.budget_state == "RESERVED",
            )
            .values(
                status="CONSUMED",
                budget_state="CONSUMED",
                consumed_at=consumed_at,
                updated_at=consumed_at,
            )
        )
        if claimed.rowcount != 1:
            raise GrantError("GRANT_STATE_INVALID")
        self.session.expire(grant)
        self.session.flush()
        return grant

    def assert_scope_current(self, grant: ModelGrant) -> list[SourceRecord]:
        ids = [item["record_id"] for item in grant.input_snapshot_json]
        records = self.session.scalars(
            select(SourceRecord).where(
                SourceRecord.owner_id == grant.owner_id,
                SourceRecord.id.in_(ids),
            )
        ).all()
        by_id = {record.id: record for record in records}
        current: list[dict] = []
        for old in grant.input_snapshot_json:
            record = by_id.get(old["record_id"])
            if record is None or record.deleted_at is not None:
                raise GrantError("GRANT_SCOPE_CHANGED")
            if record.privacy_level == "STRICT":
                raise GrantError("GRANT_SCOPE_CHANGED")
            if record.record_kind not in ACTIONS[grant.action]:
                raise GrantError("GRANT_SCOPE_CHANGED")
            current.append(self._item(record))
        if current != grant.input_snapshot_json:
            raise GrantError("GRANT_SCOPE_CHANGED")
        if grant.action == "STYLE_REWRITE" and grant.request_options_json.get("source_type") == "ARCHIVE":
            from app.review.models import CurrentArchive
            from app.styles.workflow import hash_archive_text

            snapshots = grant.request_options_json.get("archive_snapshot", {})
            archives = self.session.scalars(select(CurrentArchive).where(
                CurrentArchive.owner_id == grant.owner_id,
                CurrentArchive.source_record_id.in_(ids),
            )).all()
            current_archives = {
                archive.source_record_id: {
                    "archive_id": archive.id, "version": archive.version,
                    "hash": hash_archive_text(archive.current_text),
                }
                for archive in archives
            }
            if current_archives != snapshots:
                raise GrantError("GRANT_SCOPE_CHANGED")
        expected = self._fingerprint(
            grant.owner_id,
            grant.action,
            grant.provider,
            grant.model,
            grant.schema_version,
            current,
            self._validated_options(
                grant.action, grant.request_options_json, persisted=True
            ),
        )
        if expected != grant.request_fingerprint:
            raise GrantError("GRANT_FINGERPRINT_MISMATCH")
        return [by_id[item["record_id"]] for item in grant.input_snapshot_json]

    @staticmethod
    def _item(record: SourceRecord) -> dict:
        return {
            "record_id": record.id,
            "content_version": record.content_version,
            "content_hash": record.content_hash,
            "record_version": record.version,
            "record_kind": record.record_kind,
            "privacy_level": record.privacy_level,
        }

    @staticmethod
    def _validated_options(action: str, options: dict | None, *, persisted: bool = False) -> dict:
        if options is None:
            return {}
        if not isinstance(options, dict):
            raise GrantError("GRANT_INVALID_OPTIONS")
        if action != "STYLE_REWRITE":
            if options:
                raise GrantError("GRANT_INVALID_OPTIONS")
            return {}
        # archive_snapshot 由预览查询数据库后另行生成；用户输入不得提供。
        allowed = {"style", "source_type"} | ({"archive_snapshot"} if persisted else set())
        if set(options) != allowed and not (
            persisted and set(options) == {"style", "source_type"}
        ):
            raise GrantError("GRANT_INVALID_OPTIONS")
        if options["style"] not in {"BAIMIAO", "XINI", "YOUMO", "SHIYI", "JIANJIE", "SHENCHEN", "HANXU", "WENROU"}:
            raise GrantError("GRANT_INVALID_OPTIONS")
        if options["source_type"] not in {"ORIGINAL", "ARCHIVE"}:
            raise GrantError("GRANT_INVALID_OPTIONS")
        validated = {"style": options["style"], "source_type": options["source_type"]}
        if "archive_snapshot" in options:
            if options["source_type"] != "ARCHIVE" or not isinstance(options["archive_snapshot"], dict):
                raise GrantError("GRANT_INVALID_OPTIONS")
            # 仅允许从数据库重建的固定字段；外部表单不会传入此内部快照。
            for record_id, value in options["archive_snapshot"].items():
                if (
                    not isinstance(record_id, str) or not isinstance(value, dict)
                    or set(value) != {"archive_id", "version", "hash"}
                    or not isinstance(value["archive_id"], str)
                    or not isinstance(value["version"], int)
                    or not isinstance(value["hash"], str)
                ):
                    raise GrantError("GRANT_INVALID_OPTIONS")
            validated["archive_snapshot"] = options["archive_snapshot"]
        return validated

    @staticmethod
    def _fingerprint(
        owner_id: str,
        action: str,
        provider: str,
        model: str,
        schema_version: str,
        snapshot: list[dict],
        options: dict | None = None,
    ) -> str:
        canonical = json.dumps(
            {
                "owner_id": owner_id,
                "action": action,
                "provider": provider,
                "model": model,
                "schema_version": schema_version,
                "items": snapshot,
                "options": options or {},
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()
