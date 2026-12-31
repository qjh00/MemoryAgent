from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.identity.conftest import TEST_SECRET, login_authenticated

from .factories import create_record, create_test_policy


def _real_settings(database_path) -> Settings:
    return Settings.from_env(
        {
            "APP_ENV": "dev",
            "MEMORY_AGENT_DATABASE_PATH": str(database_path),
            "MEMORY_AGENT_SESSION_SECRET": TEST_SECRET,
            "MODEL_RUNTIME_MODE": "real",
            "MEMORY_AGENT_EXPLICIT_REAL_CALLS": "true",
            "MODEL_CALLS_ENABLED": "true",
            "MODEL_API_KEY": "test-only-not-a-real-key",
            "MODEL_BASE_URL": "https://model.example.test/v1",
            "MODEL_NAME": "qwen3.8-flash",
        }
    )


def test_runtime_mode_defaults_to_fake_and_real_requires_explicit_safe_config() -> None:
    from app.model_gateway.runtime import gateway_identity

    dev = Settings.from_env({"APP_ENV": "dev"})
    assert gateway_identity(dev) == ("fake", "fake-model")
    test = Settings.from_env({"APP_ENV": "test", "MODEL_RUNTIME_MODE": "real"})
    assert gateway_identity(test) == ("fake", "fake-model")

    real = _real_settings("data/test-dbs/unused.sqlite3")
    assert gateway_identity(real) == ("bailian", "qwen3.8-flash")

    missing_key = {
        "APP_ENV": "dev",
        "MODEL_RUNTIME_MODE": "real",
        "MEMORY_AGENT_EXPLICIT_REAL_CALLS": "true",
        "MODEL_CALLS_ENABLED": "true",
        "MODEL_BASE_URL": "https://model.example.test/v1",
        "MODEL_NAME": "qwen3.8-flash",
    }
    for overrides, expected in [
        ({}, "model_api_key"),
        ({"MODEL_API_KEY": "test-only", "MODEL_BASE_URL": ""}, "model_base_url"),
        (
            {"MODEL_API_KEY": "test-only", "MODEL_BASE_URL": "https://model.example.test/v1",
             "MODEL_CALLS_ENABLED": "false"},
            "model_calls_enabled",
        ),
    ]:
        values = {**missing_key, **overrides}
        try:
            Settings.from_env(values)
        except Exception as exc:
            assert expected in str(exc)
        else:
            raise AssertionError(f"real mode must fail closed for {expected}")

    try:
        Settings.from_env({"APP_ENV": "dev", "MODEL_RUNTIME_MODE": "sometimes"})
    except Exception as exc:
        assert "model_runtime_mode" in str(exc)
    else:
        raise AssertionError("invalid runtime mode must fail closed")


def test_web_preview_uses_configured_real_identity(
    identity_db_path,
    identity_session_factory,
    identity_engine,
    initialized_owner,
    clock,
) -> None:
    owner_id = initialized_owner
    with identity_session_factory() as session:
        from datetime import timedelta

        from app.budget.service import BudgetService
        from app.db.base import utc_now
        from app.grants.external_policy import ExternalApprovalService

        create_test_policy(session, owner_id)
        record = create_record(session, owner_id, text="V02 synthetic runtime identity")
        expires_at = utc_now() + timedelta(minutes=15)
        policy = BudgetService(session).create_external_synthetic_policy(
            owner_id,
            max_total_calls=1,
            max_total_output_tokens=2000,
            expires_at=expires_at,
        )
        ExternalApprovalService(session).create(
            owner_id,
            policy=policy,
            provider="bailian",
            model="qwen3.8-flash",
            action="FACT_EXTRACT",
            records=[record],
            max_calls=1,
            max_attempts=1,
            expires_at=expires_at,
        )
        session.commit()
        record_id = record.id

    settings = _real_settings(identity_db_path)
    app = create_app(
        settings,
        session_factory=identity_session_factory,
        clock=clock,
    )
    client = TestClient(app)
    csrf = login_authenticated(client)
    response = client.post(
        "/analysis/grants/preview",
        data={"csrf_token": csrf, "action": "FACT_EXTRACT", "record_ids": record_id},
    )
    assert response.status_code == 200, response.text

    from app.grants.models import ModelGrant

    with identity_session_factory() as session:
        grant = session.query(ModelGrant).one()
        assert grant.provider == "bailian"
        assert grant.model == "qwen3.8-flash"
