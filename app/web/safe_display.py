from __future__ import annotations

import re

ERROR_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,79}$")
REFERENCE_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")


def safe_error_code(value: object, *, fallback: str = "REQUEST_REJECTED") -> str:
    """Return a fixed diagnostic code, never an arbitrary exception message."""
    if isinstance(value, str) and ERROR_CODE_PATTERN.fullmatch(value):
        return value
    return fallback


def display_error_code(value: object) -> str:
    if value is None or value == "":
        return "—"
    return safe_error_code(value, fallback="INVALID_CODE")


def display_reference(value: object) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, str) and REFERENCE_PATTERN.fullmatch(value):
        return value
    return "INVALID_REFERENCE"
