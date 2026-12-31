from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, nodes
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PROMPT_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
SAFE_SCHEMA_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
VARIABLE_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
USER_DATA_VARIABLES = frozenset(
    {
        "record",
        "records",
        "record_text",
        "user_text",
        "source_text",
        "input_data",
        "memory_text",
        "raw_text",
        "conversation",
        "history",
    }
)


class PromptError(RuntimeError):
    """固定、无正文的提示词配置错误。"""

    def __init__(self, code: str, *, prompt_id: str | None = None, version: str | None = None):
        self.code = code
        # 公共查询参数可能来自调用方；只有已验证的注册编号才能进入异常文本。
        self.prompt_id = (
            prompt_id
            if isinstance(prompt_id, str) and PROMPT_ID_PATTERN.fullmatch(prompt_id)
            else None
        )
        self.version = (
            version
            if isinstance(version, str) and re.fullmatch(r"v[1-9][0-9]*", version)
            else None
        )
        subject = " ".join(part for part in (self.prompt_id, self.version) if part)
        super().__init__(f"{code}: {subject}" if subject else code)


class PromptEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    prompt_id: str
    version: str
    file: str
    schema_version: str
    model_family: str
    status: str
    sha256: str
    changelog: str = Field(min_length=1, max_length=300)
    updated_at: str
    allowed_variables: list[str]

    @field_validator("prompt_id")
    @classmethod
    def validate_prompt_id(cls, value: str) -> str:
        if not PROMPT_ID_PATTERN.fullmatch(value):
            raise ValueError("invalid prompt_id")
        return value

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: str) -> str:
        if not re.fullmatch(r"v[1-9][0-9]*", value):
            raise ValueError("invalid version")
        return value

    @field_validator("file")
    @classmethod
    def validate_file_name(cls, value: str) -> str:
        if (
            not value
            or "/" in value
            or "\\" in value
            or value in {".", ".."}
            or Path(value).is_absolute()
        ):
            raise ValueError("invalid file")
        return value

    @field_validator("schema_version")
    @classmethod
    def validate_schema_version(cls, value: str) -> str:
        if not SAFE_SCHEMA_PATTERN.fullmatch(value):
            raise ValueError("invalid schema_version")
        return value

    @field_validator("model_family")
    @classmethod
    def validate_model_family(cls, value: str) -> str:
        if not value.strip() or len(value) > 100 or "\n" in value or "\r" in value:
            raise ValueError("invalid model_family")
        return value

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: str) -> str:
        if value not in {"active", "deprecated"}:
            raise ValueError("invalid status")
        return value

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        if not SHA256_PATTERN.fullmatch(value):
            raise ValueError("invalid sha256")
        return value

    @field_validator("changelog")
    @classmethod
    def validate_changelog(cls, value: str) -> str:
        if not value.strip() or "\n" in value or "\r" in value:
            raise ValueError("invalid changelog")
        if re.search(r"(?:^|\s)(?:[A-Za-z]:[\\/]|\\\\|/)", value):
            raise ValueError("invalid changelog")
        return value

    @field_validator("updated_at", mode="before")
    @classmethod
    def validate_updated_at(cls, value: object) -> str:
        # YAML 会把未加引号的 YYYY-MM-DD 解析成 date；只接受纯日期，不接受时间戳。
        if type(value) is date and not isinstance(value, datetime):
            value = value.isoformat()
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("invalid updated_at")
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise ValueError("invalid updated_at") from None
        if parsed.isoformat() != value:
            raise ValueError("invalid updated_at")
        return value

    @field_validator("allowed_variables")
    @classmethod
    def validate_variables(cls, value: list[str]) -> list[str]:
        if any(not isinstance(item, str) or not VARIABLE_PATTERN.fullmatch(item) for item in value):
            raise ValueError("invalid allowed_variables")
        if len(set(value)) != len(value) or value != sorted(value):
            raise ValueError("allowed_variables must be unique and sorted")
        return value

    @property
    def version_number(self) -> int:
        return int(self.version[1:])


class RegistryDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    registry_version: int
    prompts: list[PromptEntry]

    @field_validator("registry_version")
    @classmethod
    def validate_registry_version(cls, value: int) -> int:
        if value != 1:
            raise ValueError("unsupported registry_version")
        return value


class LoadedPrompt:
    """已通过完整性和模板契约检查的提示词；正文默认不进入 repr。"""

    __slots__ = (
        "prompt_id",
        "version",
        "file",
        "schema_version",
        "model_family",
        "status",
        "sha256",
        "changelog",
        "updated_at",
        "allowed_variables",
        "text",
        "template_variables",
    )

    def __init__(
        self,
        entry: PromptEntry,
        text: str,
        template_variables: frozenset[str],
    ) -> None:
        self.prompt_id = entry.prompt_id
        self.version = entry.version
        self.file = entry.file
        self.schema_version = entry.schema_version
        self.model_family = entry.model_family
        self.status = entry.status
        self.sha256 = entry.sha256
        self.changelog = entry.changelog
        self.updated_at = entry.updated_at
        self.allowed_variables = tuple(entry.allowed_variables)
        self.text = text
        self.template_variables = template_variables

    def __setattr__(self, name: str, value: object) -> None:
        if hasattr(self, name):
            raise AttributeError("LoadedPrompt is immutable")
        object.__setattr__(self, name, value)

    def __repr__(self) -> str:
        return (
            "LoadedPrompt("
            f"prompt_id={self.prompt_id!r}, version={self.version!r}, "
            f"sha256={self.sha256!r}, schema_version={self.schema_version!r}, "
            "text=<hidden>)"
        )


class _UniqueKeySafeLoader(yaml.SafeLoader):
    pass


def _construct_mapping(loader: _UniqueKeySafeLoader, node: yaml.MappingNode, deep: bool = False):
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found unhashable key",
                key_node.start_mark,
            ) from None
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found duplicate key",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping,
)


class PromptRegistry:
    def __init__(self, root: str | Path | None = None) -> None:
        default_root = Path(__file__).resolve().parents[2] / "prompts"
        self.root = Path(root) if root is not None else default_root

    def list_entries(self) -> tuple[PromptEntry, ...]:
        document = self._read_document()
        return tuple(document.prompts)

    def load_active(self, prompt_id: str) -> LoadedPrompt:
        entries = self._entries_for(prompt_id)
        active = [entry for entry in entries if entry.status == "active"]
        if not active:
            raise PromptError("PROMPT_NO_ACTIVE", prompt_id=prompt_id)
        return self._load_entry(active[0])

    def get_active_version(self, prompt_id: str) -> str:
        """返回当前 active 的版本号字符串，不加载全文。

        用于任务创建时快速固定 Prompt 版本（SPEC-031 Worker Prompt 版本解析）。
        """
        entries = self._entries_for(prompt_id)
        active = [entry for entry in entries if entry.status == "active"]
        if not active:
            raise PromptError("PROMPT_NO_ACTIVE", prompt_id=prompt_id)
        return active[0].version

    def load_version(self, prompt_id: str, version: str) -> LoadedPrompt:
        entries = self._entries_for(prompt_id)
        selected = next((entry for entry in entries if entry.version == version), None)
        if selected is None:
            raise PromptError(
                "PROMPT_VERSION_NOT_REGISTERED",
                prompt_id=prompt_id,
                version=version,
            )
        return self._load_entry(selected)

    def _read_document(self) -> RegistryDocument:
        path = self.root / "registry.yaml"
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raise PromptError("PROMPT_REGISTRY_MISSING") from None
        except OSError:
            raise PromptError("PROMPT_REGISTRY_INVALID") from None

        try:
            text = raw.decode("utf-8")
            data = yaml.load(text, Loader=_UniqueKeySafeLoader)
            if not isinstance(data, dict):
                raise ValueError("registry must be a mapping")
            document = RegistryDocument.model_validate(data)
        except (UnicodeDecodeError, yaml.YAMLError, ValidationError, ValueError):
            raise PromptError("PROMPT_REGISTRY_INVALID") from None

        self._validate_versions_and_active(document.prompts)
        return document

    @staticmethod
    def _validate_versions_and_active(entries: list[PromptEntry]) -> None:
        grouped: dict[str, list[PromptEntry]] = {}
        for entry in entries:
            expected_file = f"{entry.prompt_id}.{entry.version}.md"
            if entry.file != expected_file:
                raise PromptError(
                    "PROMPT_REGISTRY_INVALID",
                    prompt_id=entry.prompt_id,
                    version=entry.version,
                )
            grouped.setdefault(entry.prompt_id, []).append(entry)

        for prompt_id, versions in grouped.items():
            numbers = sorted(entry.version_number for entry in versions)
            if len(numbers) != len(set(numbers)) or numbers != list(range(1, len(numbers) + 1)):
                raise PromptError("PROMPT_REGISTRY_INVALID", prompt_id=prompt_id)
            if sum(entry.status == "active" for entry in versions) > 1:
                raise PromptError("PROMPT_REGISTRY_INVALID", prompt_id=prompt_id)

    def _entries_for(self, prompt_id: str) -> list[PromptEntry]:
        entries = [entry for entry in self._read_document().prompts if entry.prompt_id == prompt_id]
        if not entries:
            raise PromptError("PROMPT_NOT_REGISTERED", prompt_id=prompt_id)
        return entries

    def _load_entry(self, entry: PromptEntry) -> LoadedPrompt:
        candidate = self.root / entry.file
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            raise PromptError(
                "PROMPT_FILE_MISSING",
                prompt_id=entry.prompt_id,
                version=entry.version,
            ) from None
        except OSError:
            raise PromptError(
                "PROMPT_FILE_UNSAFE",
                prompt_id=entry.prompt_id,
                version=entry.version,
            ) from None

        try:
            root_resolved = self.root.resolve(strict=True)
        except OSError:
            raise PromptError("PROMPT_REGISTRY_INVALID") from None
        if not resolved.is_file() or not resolved.is_relative_to(root_resolved):
            raise PromptError(
                "PROMPT_FILE_UNSAFE",
                prompt_id=entry.prompt_id,
                version=entry.version,
            )

        try:
            raw = resolved.read_bytes()
        except OSError:
            raise PromptError(
                "PROMPT_FILE_MISSING",
                prompt_id=entry.prompt_id,
                version=entry.version,
            ) from None

        actual_hash = hashlib.sha256(raw).hexdigest()
        if actual_hash != entry.sha256:
            raise PromptError(
                "PROMPT_HASH_MISMATCH",
                prompt_id=entry.prompt_id,
                version=entry.version,
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise PromptError(
                "PROMPT_ENCODING_INVALID",
                prompt_id=entry.prompt_id,
                version=entry.version,
            ) from None

        variables = self._template_variables(text, entry)
        return LoadedPrompt(entry, text, variables)

    @staticmethod
    def _template_variables(text: str, entry: PromptEntry) -> frozenset[str]:
        environment = Environment(autoescape=False)
        try:
            if "{#" in text:
                raise PromptError(
                    "PROMPT_TEMPLATE_INVALID",
                    prompt_id=entry.prompt_id,
                    version=entry.version,
                )
            tree = environment.parse(text)
            variables: set[str] = set()
            for node in tree.body:
                if not isinstance(node, nodes.Output):
                    raise PromptError(
                        "PROMPT_TEMPLATE_INVALID",
                        prompt_id=entry.prompt_id,
                        version=entry.version,
                    )
                for output_node in node.nodes:
                    if isinstance(output_node, nodes.TemplateData):
                        continue
                    if not isinstance(output_node, nodes.Name) or output_node.ctx != "load":
                        raise PromptError(
                            "PROMPT_TEMPLATE_INVALID",
                            prompt_id=entry.prompt_id,
                            version=entry.version,
                        )
                    variables.add(output_node.name)
        except PromptError:
            raise
        except Exception:
            raise PromptError(
                "PROMPT_TEMPLATE_INVALID",
                prompt_id=entry.prompt_id,
                version=entry.version,
            ) from None

        forbidden = variables & USER_DATA_VARIABLES
        if forbidden:
            raise PromptError(
                "PROMPT_VARIABLE_FORBIDDEN",
                prompt_id=entry.prompt_id,
                version=entry.version,
            )
        if variables != set(entry.allowed_variables):
            raise PromptError(
                "PROMPT_VARIABLE_MISMATCH",
                prompt_id=entry.prompt_id,
                version=entry.version,
            )
        return frozenset(variables)
