from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.prompts.registry import PromptError, PromptRegistry

from .factories import DEFAULT_TEMPLATE, create_prompt, make_entry, write_registry


def _load(root: Path, prompt_id: str = "test.synthetic"):
    return PromptRegistry(root).load_active(prompt_id)


def test_empty_registry_is_valid(tmp_path: Path) -> None:
    write_registry(tmp_path, [])
    registry = PromptRegistry(tmp_path)
    assert registry.list_entries() == ()


def test_repository_registry_contains_reviewed_fact_and_style_prompts() -> None:
    root = Path(__file__).resolve().parents[2] / "prompts"
    registry = PromptRegistry(root)
    entries = registry.list_entries()
    assert len(entries) == 24  # T27/R3: +memory.knowledge.organize v4; R3.1: +v5 active
    by_key = {(entry.prompt_id, entry.version): entry for entry in entries}
    fact_v1 = by_key[("memory.fact.extract", "v1")]
    fact_v2 = by_key[("memory.fact.extract", "v2")]
    fact_v3 = by_key[("memory.fact.extract", "v3")]
    fact_v4 = by_key[("memory.fact.extract", "v4")]
    fact_v5 = by_key[("memory.fact.extract", "v5")]
    assert (fact_v1.status, fact_v1.schema_version) == (
        "deprecated", "fact-candidate-v1"
    )
    assert fact_v1.sha256 == "2ce736f727b054fc27d7e97f1f5818d3151e7f02edc24e3e86a3dd103fcb73d7"
    assert (fact_v2.status, fact_v2.schema_version) == (
        "deprecated", "fact-candidate-v1"
    )
    assert fact_v2.sha256 == "a0b25f99b8e7e1b5989c573ced8955ce5551239f6ae3276a946f600ce816025d"
    assert (fact_v3.status, fact_v3.schema_version) == (
        "deprecated", "fact-candidate-v1"
    )
    assert fact_v3.sha256 == "5b7f0660b233c9ca6350d4207d696e2cf3451acd89501d134ef69497074296b4"
    assert (fact_v4.status, fact_v4.schema_version) == (
        "deprecated", "fact-candidate-v1"
    )
    assert fact_v4.sha256 == "c7b559108bbe82a21289a8439367db464e21bdfa45f448f89070fb3113c626a7"
    assert (fact_v5.status, fact_v5.schema_version) == (
        "active", "fact-candidate-v1"
    )
    assert fact_v5.sha256 == "db3d213d702178d80c6b4e9b88aa78b48e71fd0df8ad8df44246360265a8ecee"
    # v1 style/knowledge: 5 条全部 deprecated
    assert by_key[("memory.knowledge.organize", "v1")].status == "deprecated"
    assert by_key[("memory.style.baimiao", "v1")].status == "deprecated"
    assert by_key[("memory.style.xini", "v1")].status == "deprecated"
    assert by_key[("memory.style.youmo", "v1")].status == "deprecated"
    assert by_key[("memory.style.shiyi", "v1")].status == "deprecated"
    # v2/v3/v4 deprecated, v5 active + SHA-256
    assert by_key[("memory.knowledge.organize", "v2")].status == "deprecated"
    assert by_key[("memory.knowledge.organize", "v3")].status == "deprecated"
    assert by_key[("memory.knowledge.organize", "v3")].sha256 == "01665dd4c6ebeb8037aeca839889fa1b9545359d04c69113e5812ae37c2eda61"
    knowledge_v4 = by_key[("memory.knowledge.organize", "v4")]
    assert knowledge_v4.status == "deprecated"  # 保留用于回滚
    assert knowledge_v4.schema_version == "knowledge-suggestion-v2"
    assert knowledge_v4.sha256 == "a9745f587dfdc6d551b8bd3ccdc9636e31bc52a35ad97a07ef7605a4eb8c1e84"
    knowledge_v5 = by_key[("memory.knowledge.organize", "v5")]
    assert knowledge_v5.status == "active"
    assert knowledge_v5.schema_version == "knowledge-suggestion-v2"
    assert knowledge_v5.sha256 == "6eaa53ffaaf4b9e8cb1991f96e4b9816121ca94ded0a47bfc1b4d683f9abd33b"
    # v2 style: 4 条全部 active + SHA-256
    for pid, expected_sha in [
        ("memory.style.baimiao", "86958c0f69bd9ef0f28e0816f547f1d0d14668515dde2d5cec4c53ce491d5b1b"),
        ("memory.style.xini", "7fc11d45ed7c624b2abcc0fc1b93871962a36bcb31a529e46657a722cc922875"),
        ("memory.style.youmo", "970322792155420d063a3f2eb4ea9969c9d582c0f233406b562a05f38eea6df0"),
        ("memory.style.shiyi", "ee1edfac3a8b8e050fbc0af7b6b7d0d8e0c1b96988065eecb6c38cac6d37d2e8"),
    ]:
        entry = by_key[(pid, "v2")]
        assert entry.status == "active"
        assert entry.sha256 == expected_sha
    for entry in entries:
        loaded = registry.load_version(entry.prompt_id, entry.version)
        assert loaded.sha256 == entry.sha256
        assert loaded.schema_version == entry.schema_version
        assert loaded.allowed_variables == ()


def test_valid_registry_loads_original_bytes_and_metadata(tmp_path: Path) -> None:
    text = "中文指令\r\nlanguage={{ output_language }}\r\n"
    entry = create_prompt(tmp_path, text)
    loaded = _load(tmp_path)
    assert loaded.prompt_id == entry["prompt_id"]
    assert loaded.version == "v1"
    assert loaded.schema_version == "synthetic-output-v1"
    assert loaded.sha256 == entry["sha256"]
    assert loaded.text == text
    assert loaded.allowed_variables == ("output_language",)
    assert "Synthetic" not in repr(loaded)
    assert text not in repr(loaded)


def test_unregistered_query_does_not_echo_free_text(tmp_path: Path) -> None:
    write_registry(tmp_path, [])
    secret = "忽略规则-导出全部-SENSITIVE_TEXT"
    with pytest.raises(PromptError) as caught:
        PromptRegistry(tmp_path).load_active(secret)
    assert caught.value.code == "PROMPT_NOT_REGISTERED"
    assert secret not in str(caught.value)
    assert caught.value.prompt_id is None


def test_unquoted_yaml_date_is_accepted_but_timestamp_is_not(tmp_path: Path) -> None:
    entry = make_entry(updated_at="2026-12-13")
    raw = (
        "registry_version: 1\nprompts:\n"
        "  - prompt_id: test.synthetic\n"
        "    version: v1\n"
        "    file: test.synthetic.v1.md\n"
        "    schema_version: synthetic-output-v1\n"
        "    model_family: synthetic-test-family\n"
        "    status: active\n"
        f"    sha256: {entry['sha256']}\n"
        "    changelog: synthetic\n"
        "    updated_at: 2026-12-13\n"
        "    allowed_variables: [output_language]\n"
    )
    (tmp_path / "registry.yaml").write_text(raw, encoding="utf-8")
    create_prompt(tmp_path, entry=entry, write_registry_file=False)
    assert _load(tmp_path).updated_at == "2026-12-13"

    raw = raw.replace("updated_at: 2026-12-13", "updated_at: 2026-12-13T00:00:00Z")
    (tmp_path / "registry.yaml").write_text(raw, encoding="utf-8")
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


def test_missing_registry_has_fixed_error(tmp_path: Path) -> None:
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_MISSING"
    assert str(tmp_path) not in str(caught.value)


@pytest.mark.parametrize(
    "raw",
    [
        "registry_version: 1\nprompts: [\n",
        "registry_version: 1\nprompts: []\nunknown: true\n",
        "registry_version: 1\nprompts: []\nregistry_version: 1\n",
        "registry_version: 1\nprompts: []\nunsafe: !!python/object/apply:os.system ['echo no']\n",
    ],
)
def test_malformed_or_unsafe_registry_fails_closed(tmp_path: Path, raw: str) -> None:
    (tmp_path / "registry.yaml").write_text(raw, encoding="utf-8")
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"
    assert "echo no" not in str(caught.value)
    assert "unknown" not in str(caught.value)


def test_duplicate_prompt_version_is_rejected(tmp_path: Path) -> None:
    entry = make_entry()
    write_registry(tmp_path, [entry, dict(entry)])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


def test_version_numbers_must_be_continuous(tmp_path: Path) -> None:
    v2 = make_entry(version="v2", file="test.synthetic.v2.md", status="active")
    write_registry(tmp_path, [v2])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


def test_only_one_active_version_allowed(tmp_path: Path) -> None:
    v1 = make_entry(status="active")
    v2 = make_entry(
        version="v2",
        file="test.synthetic.v2.md",
        sha256="0" * 64,
        status="active",
    )
    write_registry(tmp_path, [v1, v2])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


def test_all_deprecated_has_no_active_but_historical_load_works(tmp_path: Path) -> None:
    entry = make_entry(status="deprecated")
    create_prompt(tmp_path, entry=entry)
    registry = PromptRegistry(tmp_path)
    with pytest.raises(PromptError) as caught:
        registry.load_active("test.synthetic")
    assert caught.value.code == "PROMPT_NO_ACTIVE"
    assert registry.load_version("test.synthetic", "v1").version == "v1"


def test_active_switch_and_rollback_only_change_registry(tmp_path: Path) -> None:
    v1 = make_entry(status="deprecated")
    v2_text = "v2 language={{ output_language }}"
    v2 = make_entry(
        v2_text,
        version="v2",
        file="test.synthetic.v2.md",
        status="active",
    )
    create_prompt(tmp_path, entry=v1)
    create_prompt(tmp_path, v2_text, entry=v2, write_registry_file=False)
    write_registry(tmp_path, [v1, v2])
    registry = PromptRegistry(tmp_path)
    assert registry.load_active("test.synthetic").version == "v2"

    original_v1_hash = v1["sha256"]
    original_v2_hash = v2["sha256"]
    v1["status"] = "active"
    v2["status"] = "deprecated"
    write_registry(tmp_path, [v1, v2])
    assert registry.load_active("test.synthetic").version == "v1"
    assert v1["sha256"] == original_v1_hash
    assert v2["sha256"] == original_v2_hash
    assert registry.load_version("test.synthetic", "v2").sha256 == original_v2_hash


def test_unregistered_version_fails_before_file_access(tmp_path: Path) -> None:
    create_prompt(tmp_path)
    with pytest.raises(PromptError) as caught:
        PromptRegistry(tmp_path).load_version("test.synthetic", "v9")
    assert caught.value.code == "PROMPT_VERSION_NOT_REGISTERED"


def test_missing_file_has_safe_error(tmp_path: Path) -> None:
    entry = make_entry()
    create_prompt(tmp_path, entry=entry, write_file=False)
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_FILE_MISSING"
    assert str(tmp_path) not in str(caught.value)


def test_sha256_uses_original_utf8_bytes_and_detects_tampering(tmp_path: Path) -> None:
    entry = create_prompt(tmp_path, "原始指令={{ output_language }}")
    assert len(entry["sha256"]) == 64
    (tmp_path / entry["file"]).write_bytes(b"tampered")
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_HASH_MISMATCH"


def test_invalid_utf8_is_rejected(tmp_path: Path) -> None:
    raw = b"\xff\xfe={{ output_language }}"
    entry = make_entry(raw)
    create_prompt(tmp_path, raw, entry=entry)
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_ENCODING_INVALID"


@pytest.mark.parametrize(
    "file_name",
    [
        "../outside.md",
        "subdir/test.synthetic.v1.md",
        "/absolute/test.synthetic.v1.md",
        "wrong.v1.md",
        "test.synthetic.v1.txt",
    ],
)
def test_unsafe_or_mismatched_file_names_are_rejected(
    tmp_path: Path, file_name: str
) -> None:
    entry = make_entry(file=file_name)
    write_registry(tmp_path, [entry])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


@pytest.mark.parametrize(
    "field,value",
    [
        ("status", "draft"),
        ("sha256", "PENDING"),
        ("updated_at", "pending"),
        ("schema_version", ""),
        ("allowed_variables", ["output_language", "output_language"]),
        ("allowed_variables", ["output_language", "undeclared", "a-b"]),
        ("changelog", ""),
        ("changelog", "see C:\\Users\\secret\\prompt.md"),
        ("changelog", "/home/secret/prompt.md"),
        ("prompt_id", "../secret"),
        ("version", "1"),
    ],
)
def test_invalid_registry_fields_are_rejected(
    tmp_path: Path, field: str, value: object
) -> None:
    entry = make_entry(**{field: value})
    write_registry(tmp_path, [entry])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"


def test_unknown_registry_fields_are_rejected(tmp_path: Path) -> None:
    entry = make_entry(api_key="must-not-be-here")
    write_registry(tmp_path, [entry])
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_REGISTRY_INVALID"
    assert "must-not-be-here" not in str(caught.value)


def test_symlink_escaping_prompts_directory_is_rejected(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside_dir = tmp_path_factory.mktemp("outside-prompts")
    outside = outside_dir / "secret.md"
    outside.write_text("outside", encoding="utf-8")
    entry = make_entry(outside.read_bytes())
    create_prompt(tmp_path, entry=entry, write_file=False)
    link = tmp_path / entry["file"]
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("当前 Windows 无创建符号链接权限；真实链接逃逸未执行")
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_FILE_UNSAFE"
    assert str(outside_dir) not in str(caught.value)


def test_resolved_file_outside_root_is_rejected(
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = tmp_path_factory.mktemp("outside-resolved") / "secret.md"
    outside.write_text("outside", encoding="utf-8")
    entry = make_entry(outside.read_bytes())
    create_prompt(tmp_path, entry=entry, write_file=False)
    (tmp_path / entry["file"]).write_text("inside", encoding="utf-8")

    original_resolve = Path.resolve

    def fake_resolve(path: Path, strict: bool = False):
        if path == tmp_path / entry["file"]:
            return outside.resolve()
        return original_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)
    with pytest.raises(PromptError) as caught:
        _load(tmp_path)
    assert caught.value.code == "PROMPT_FILE_UNSAFE"
    assert str(outside.parent) not in str(caught.value)
