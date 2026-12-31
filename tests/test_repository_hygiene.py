from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ignored_patterns() -> set[str]:
    text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    return {line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")}


def test_gitignore_covers_secrets_runtime_data_backups_and_root_exports() -> None:
    patterns = _ignored_patterns()
    required = {".env", ".venv/", "data/", "logs/", "backup/", "/exports/", "*.sqlite3", "*.db"}
    missing = required - patterns
    assert not missing, f"missing gitignore patterns: {sorted(missing)}"


def test_gitignore_actually_ignores_root_exports_but_not_app_export_source(tmp_path: Path) -> None:
    git = shutil.which("git")
    if git is None:
        import pytest

        pytest.skip("Git is required to verify ignore semantics")
    (tmp_path / ".gitignore").write_text(
        (ROOT / ".gitignore").read_text(encoding="utf-8"), encoding="utf-8"
    )
    subprocess.run([git, "init", "-q"], cwd=tmp_path, check=True, capture_output=True)

    def ignored(relative_path: str) -> bool:
        result = subprocess.run(
            [git, "check-ignore", "-q", "--no-index", "--", relative_path],
            cwd=tmp_path,
            check=False,
            capture_output=True,
        )
        assert result.returncode in {0, 1}, result.stderr.decode("utf-8", errors="replace")
        return result.returncode == 0

    assert ignored("exports/memory.zip")
    assert ignored(".env")
    assert ignored("data/private.sqlite3")
    assert ignored("backup/private.sqlite3")
    assert not ignored("app/exports/models.py")
    assert not ignored("app/exports/service.py")
    assert not ignored(".env.example")


def test_env_example_has_only_safe_placeholders() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "MODEL_CALLS_ENABLED=false" in text
    secret_lines = [line for line in text.splitlines() if "SESSION_SECRET" in line and not line.strip().startswith("#")]
    assert secret_lines
    for line in secret_lines:
        assert line.split("=", 1)[1] == ""
    assert "sk-" not in text
    assert "SENSITIVE_" not in text


def test_pyproject_declares_python_and_t01_dependencies() -> None:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires-python = ">=3.12,<3.13"' in text
    for dependency in ["fastapi", "pydantic", "pydantic-settings", "uvicorn"]:
        assert dependency in text.lower()
    assert "pytest" in text.lower()
    assert "httpx" in text.lower()


def test_uv_lock_exists_for_reproducible_install() -> None:
    assert (ROOT / "uv.lock").is_file()
