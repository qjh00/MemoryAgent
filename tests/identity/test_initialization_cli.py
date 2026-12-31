from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AppUser
from app.identity.models import OwnerBinding, OwnerCredential
from app.identity.service import IdentityService


def test_initialize_creates_single_binding_and_credential(
    identity_session_factory: sessionmaker[Session], password_hasher
) -> None:
    encoded = password_hasher.hash("cli-test-password-123")
    with identity_session_factory() as session:
        result = IdentityService(session).initialize_owner(
            owner_id="owner_cli_test", password_hash=encoded
        )
        session.commit()
        assert result.created is True

    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AppUser)) == 1
        binding = session.scalar(select(OwnerBinding))
        credential = session.scalar(select(OwnerCredential))
        assert binding.owner_id == "owner_cli_test"
        assert credential.owner_id == "owner_cli_test"
        assert credential.password_hash == encoded


def test_repeated_initialization_does_not_overwrite_without_rotation(
    identity_session_factory: sessionmaker[Session], password_hasher
) -> None:
    first_hash = password_hasher.hash("first-test-password-123")
    second_hash = password_hasher.hash("second-test-password-123")
    with identity_session_factory() as session:
        IdentityService(session).initialize_owner(
            owner_id="owner_cli_test", password_hash=first_hash
        )
        session.commit()

    with identity_session_factory() as session:
        result = IdentityService(session).initialize_owner(
            owner_id="owner_cli_test", password_hash=second_hash
        )
        session.commit()
        assert result.created is False
        assert result.rotated is False

    with identity_session_factory() as session:
        assert session.scalar(select(OwnerCredential)).password_hash == first_hash


def test_other_owner_cannot_be_initialized_after_binding(
    identity_session_factory: sessionmaker[Session], password_hasher
) -> None:
    with identity_session_factory() as session:
        IdentityService(session).initialize_owner(
            owner_id="owner_first", password_hash=password_hasher.hash("first-password-123")
        )
        session.commit()

    with identity_session_factory() as session:
        try:
            IdentityService(session).initialize_owner(
                owner_id="owner_second",
                password_hash=password_hasher.hash("second-password-123"),
            )
        except ValueError as exc:
            assert "already bound" in str(exc)
        else:
            raise AssertionError("second owner must be rejected")
        session.rollback()

    with identity_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AppUser)) == 1


def test_rotation_revokes_existing_sessions(
    identity_session_factory: sessionmaker[Session], password_hasher
) -> None:
    with identity_session_factory() as session:
        service = IdentityService(session)
        service.initialize_owner(
            owner_id="owner_rotate",
            password_hash=password_hasher.hash("first-password-123"),
        )
        session.commit()
        token, _csrf, _record = service.create_session("owner_rotate")
        session.commit()
        assert service.authenticate_session(token).owner_id == "owner_rotate"

    with identity_session_factory() as session:
        IdentityService(session).initialize_owner(
            owner_id="owner_rotate",
            password_hash=password_hasher.hash("rotated-password-123"),
            rotate_password=True,
        )
        session.commit()

    with identity_session_factory() as session:
        assert IdentityService(session).authenticate_session(token) is None
