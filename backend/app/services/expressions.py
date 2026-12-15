"""Единый движок Mapping / expressions (Stage 3).

Один контракт для Condition, Router, Set, HTTP body, Mapping Editor (позже UI).
Шаблоны: {node_id}, {node_id.field}, {vars.key}, {input}, {item} (в Loop).
Выражения: safe_eval поверх контекста.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping, Optional

from .safe_eval import UnsafeExpression, safe_eval

# Re-export path helpers from worker-compatible implementation
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][\w\-]*)((?:\.[\w\-]+|\[\d+\])*)\}")
PATH_PART_RE = re.compile(r"\.([\w\-]+)|\[(\d+)\]")
MAX_RENDER_CHARS = 20000


def loose_json(value: Any) -> Optional[dict]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return None
    start, end = value.find("{"), value.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(value[start : end + 1])
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def resolve_path(value: Any, path: str) -> tuple[bool, Any]:
    """Идёт по пути .a.b[0]. Возвращает (найдено, значение)."""
    for key, index in PATH_PART_RE.findall(path):
        if index:
            if not isinstance(value, list) or int(index) >= len(value):
                return False, None
            value = value[int(index)]
            continue
        container = value if isinstance(value, (dict, list)) else loose_json(value)
        if isinstance(container, dict) and key in container:
            value = container[key]
        elif isinstance(container, list) and key.isdigit() and int(key) < len(container):
            value = container[int(key)]
        else:
            return False, None
    return True, value


def render_value(value: Any) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value)
    return text[:MAX_RENDER_CHARS]


def build_context(
    node_outputs: Mapping[str, Any],
    *,
    trigger: Optional[dict] = None,
    variables: Optional[Mapping[str, Any]] = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> dict:
    """Собирает единый names/context для шаблонов и safe_eval."""
    ctx: dict[str, Any] = {}
    if trigger:
        ctx["input"] = trigger.get("input", trigger)
        ctx["trigger"] = trigger
        for k, v in trigger.items():
            if k not in ctx:
                ctx[k] = v
    for k, v in (node_outputs or {}).items():
        ctx[k] = v
    if variables:
        ctx["vars"] = dict(variables)
        for k, v in variables.items():
            # Плоские vars.key доступны и как vars_key при необходимости
            safe_key = re.sub(r"[^\w]", "_", str(k))
            if safe_key and safe_key not in ctx:
                ctx[f"var_{safe_key}"] = v
    if extra:
        ctx.update(extra)
    return ctx


def render_template(template: Any, context: Mapping[str, Any], *, missing: str = "") -> Any:
    """Подставляет {name.path} в строке; dict/list обходятся рекурсивно."""
    if template is None:
        return None
    if isinstance(template, dict):
        return {k: render_template(v, context, missing=missing) for k, v in template.items()}
    if isinstance(template, list):
        return [render_template(v, context, missing=missing) for v in template]
    if not isinstance(template, str):
        return template
    if "{" not in template:
        return template

    def repl(m: re.Match) -> str:
        name, path = m.group(1), m.group(2) or ""
        if name not in context:
            return missing
        found, value = (True, context[name]) if not path else resolve_path(context[name], path)
        if not found:
            return missing
        return render_value(value)

    return PLACEHOLDER_RE.sub(repl, template)


def evaluate_expression(expression: str, context: Mapping[str, Any]) -> Any:
    """Вычисляет выражение через safe_eval. Пустое → None."""
    expr = (expression or "").strip()
    if not expr:
        return None
    # Сначала подставляем простые плейсхолдеры, если выражение смешанное
    if "{" in expr and "}" in expr:
        # Для condition часто пишут len({input}) — превращаем в безопасные имена
        rendered = render_template(expr, context, missing="None")
        try:
            return safe_eval(rendered, dict(context))
        except UnsafeExpression:
            # fallback: только safe_eval исходного
            return safe_eval(expr, dict(context))
    return safe_eval(expr, dict(context))


def apply_mapping(
    mapping: Mapping[str, Any] | list | None,
    context: Mapping[str, Any],
) -> Any:
    """
    Mapping Editor contract (Stage 3 core, UI later):
    - dict of field -> template/expression string or nested structure
    - list of {target, source|expression} items
    """
    if mapping is None:
        return None
    if isinstance(mapping, list):
        out: dict[str, Any] = {}
        for item in mapping:
            if not isinstance(item, dict):
                continue
            target = item.get("target") or item.get("key")
            if not target:
                continue
            if "expression" in item:
                out[str(target)] = evaluate_expression(str(item["expression"]), context)
            elif "source" in item:
                out[str(target)] = render_template(str(item["source"]), context)
            elif "value" in item:
                out[str(target)] = render_template(item["value"], context)
        return out
    return render_template(mapping, context)


def coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "none", "null")
    return bool(value)


# Alias used by worker / simple_mode / docs
resolve_template = render_template
