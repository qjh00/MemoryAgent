from __future__ import annotations

import pytest

from tests.identity.conftest import *  # noqa: F401,F403


@pytest.fixture(autouse=True)
def _ensure_t06_owner(initialized_owner):
    return initialized_owner
