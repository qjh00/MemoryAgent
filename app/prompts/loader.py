from __future__ import annotations

import re
from collections.abc import Mapping

from jinja2 import Environment, StrictUndefined

from app.prompts.registry import LoadedPrompt, PromptError

CONTROLLED_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")


def render_prompt(loaded: LoadedPrompt, variables: Mapping[str, object]) -> str:
    """只渲染已通过 AST 检查的简单变量，值必须是短受控标记。"""
    if set(variables) != set(loaded.allowed_variables):
        raise PromptError(
            "PROMPT_VARIABLE_MISMATCH",
            prompt_id=loaded.prompt_id,
            version=loaded.version,
        )

    safe_values: dict[str, str] = {}
    for name in loaded.allowed_variables:
        value = variables[name]
        if not isinstance(value, str) or not CONTROLLED_VALUE.fullmatch(value):
            raise PromptError(
                "PROMPT_VARIABLE_VALUE_INVALID",
                prompt_id=loaded.prompt_id,
                version=loaded.version,
            )
        safe_values[name] = value

    # loaded.text 已通过“仅 TemplateData + 简单 Name”AST 检查，
    # 因此 from_string 不会获得条件、过滤器、属性访问或 include 能力。
    environment = Environment(autoescape=False, undefined=StrictUndefined)
    try:
        return environment.from_string(loaded.text).render(**safe_values)
    except Exception:
        raise PromptError(
            "PROMPT_TEMPLATE_INVALID",
            prompt_id=loaded.prompt_id,
            version=loaded.version,
        ) from None
