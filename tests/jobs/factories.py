from __future__ import annotations

from sqlalchemy.orm import Session

from app.db.base import new_uuid
from app.grants.models import ModelGrant
from app.grants.service import GrantService
from tests.grants.factories import create_record, create_test_policy


def make_confirmed_grant(
    session: Session,
    owner_id: str,
    *,
    record_count: int = 1,
    max_total_calls: int = 100,
    max_total_output_tokens: int = 1000,
    max_calls_per_batch: int = 20,
    max_output_tokens_per_batch: int = 2000,
    records=None,
    output_tokens_per_call: int = 10,
) -> ModelGrant:
    if records is None:
        create_test_policy(
            session,
            owner_id,
            max_total_calls=max_total_calls,
            max_total_output_tokens=max_total_output_tokens,
            max_calls_per_batch=max_calls_per_batch,
            max_output_tokens_per_batch=max_output_tokens_per_batch,
            output_tokens_per_call=output_tokens_per_call,
        )
        records = [create_record(session, owner_id) for _ in range(record_count)]
    grant = GrantService(session).preview(
        owner_id, "FACT_EXTRACT", [record.id for record in records]
    )
    return GrantService(session).confirm(
        owner_id,
        grant.id,
        grant.request_fingerprint,
        idempotency_key=f"grant-confirm-{new_uuid()}",
    )
