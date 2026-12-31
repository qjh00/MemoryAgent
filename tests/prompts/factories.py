from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PROMPT_ID = "test.synthetic"
SCHEMA_VERSION = "synthetic-output-v1"
DEFAULT_TEMPLATE = "Synthetic instruction language={{ output_language }}"


def make_entry(
    text: str | bytes = DEFAULT_TEMPLATE,
    *,
    prompt_id: str = PROMPT_ID,
    version: str = "v1",
    sha256: str | None = None,
    **overrides: Any,
) -> dict[str, Any]:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    entry: dict[str, Any] = {
        "prompt_id": prompt_id,
        "version": version,
        "file": f"{prompt_id}.{version}.md",
        "schema_version": SCHEMA_VERSION,
        "model_family": "synthetic-test-family",
        "status": "active",
        "sha256": sha256 or hashlib.sha256(raw).hexdigest(),
        "changelog": "synthetic test entry only",
        "updated_at": "2026-12-13",
        "allowed_variables": ["output_language"],
    }
    entry.update(overrides)
    return entry


def write_prompt_file(
    root: Path,
    entry: dict[str, Any],
    text: str | bytes = DEFAULT_TEMPLATE,
    *,
    write: bool = True,
) -> Path:
    path = root / entry["file"]
    if write:
        path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return path


def write_registry(root: Path, entries: list[dict[str, Any]]) -> Path:
    path = root / "registry.yaml"
    path.write_text(
        json.dumps({"registry_version": 1, "prompts": entries}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def create_prompt(
    root: Path,
    text: str | bytes = DEFAULT_TEMPLATE,
    *,
    entry: dict[str, Any] | None = None,
    write_file: bool = True,
    write_registry_file: bool = True,
) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    value = entry or make_entry(text)
    write_prompt_file(root, value, text, write=write_file)
    if write_registry_file:
        write_registry(root, [value])
    return value
