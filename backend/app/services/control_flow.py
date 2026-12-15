"""Семантика Condition / Router / Loop / Merge (Stage 3).

Worker остаётся исполнителем; здесь — чистые правила для ветвления,
итераций и join, чтобы Orchestrator и валидатор говорили на одном языке.
"""
from __future__ import annotations

from typing import Any, Optional

from .expressions import coerce_bool, evaluate_expression, render_template


def evaluate_condition(expression: str, context: dict) -> bool:
    try:
        result = evaluate_expression(expression or "False", context)
        return coerce_bool(result)
    except Exception:
        return False


def route_switch(value: Any, cases: list | str, default: str = "default") -> str:
    """
    cases: list of {label, value} or comma-separated string of labels.
    Returns branch label.
    """
    rendered = value if not isinstance(value, str) else value.strip()
    labels: list[str] = []
    if isinstance(cases, str):
        labels = [c.strip() for c in cases.split(",") if c.strip()]
        for lab in labels:
            if str(rendered).casefold() == lab.casefold():
                return lab
        return default
    if isinstance(cases, list):
        for c in cases:
            if isinstance(c, dict):
                lab = str(c.get("label") or c.get("case") or "")
                match = c.get("value", lab)
                if str(rendered).casefold() == str(match).casefold():
                    return lab or str(match)
            else:
                if str(rendered).casefold() == str(c).casefold():
                    return str(c)
        return default
    return default


def normalize_loop_items(config: dict, context: dict) -> list:
    """Возвращает список элементов для Loop/Iterator."""
    cfg = config or {}
    raw = cfg.get("items") or cfg.get("collection")
    if raw is not None:
        if isinstance(raw, str):
            rendered = render_template(raw, context)
            # если после рендера снова строка — пробуем как имя из context
            if isinstance(rendered, str) and rendered in context:
                rendered = context[rendered]
            # JSON array/object literal: "[1,2]", "{"a":1}"
            if isinstance(rendered, str):
                s = rendered.strip()
                if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
                    try:
                        import json
                        rendered = json.loads(s)
                    except Exception:
                        pass
            if isinstance(rendered, list):
                items = rendered
            elif isinstance(rendered, dict):
                items = list(rendered.items())
            else:
                items = [rendered] if rendered not in (None, "") else []
        elif isinstance(raw, list):
            items = raw
        else:
            items = list(raw) if raw is not None else []
    elif cfg.get("count") is not None:
        try:
            n = int(evaluate_expression(str(cfg["count"]), context) if isinstance(cfg["count"], str) else cfg["count"])
        except Exception:
            n = int(cfg.get("count") or 0)
        items = list(range(max(0, n)))
    else:
        items = []

    max_iter = cfg.get("max_iterations") or cfg.get("limit") or 1000
    try:
        max_iter = int(max_iter)
    except (TypeError, ValueError):
        max_iter = 1000
    return items[: max(0, max_iter)]


def iteration_path(parent_path: str, loop_node_id: str, index: int) -> str:
    base = parent_path.strip("/") if parent_path else ""
    segment = f"{loop_node_id}:{index}"
    return f"{base}/{segment}" if base else segment


def merge_results(
    branch_outputs: dict[str, Any],
    policy: str = "all",
) -> dict:
    """
    policy:
      - all: все ветви как словарь
      - first: первое непустое
      - array: список значений
    """
    if policy == "first":
        for v in branch_outputs.values():
            if v not in (None, "", {}, []):
                return {"result": v, "branches": branch_outputs}
        return {"result": None, "branches": branch_outputs}
    if policy == "array":
        return {"result": list(branch_outputs.values()), "branches": branch_outputs}
    return {"result": branch_outputs, "branches": branch_outputs}


def join_ready(
    expected_branches: set[str],
    completed: set[str],
    failed: set[str],
    policy: str = "all_success",
) -> tuple[bool, Optional[str]]:
    """
    Возвращает (ready, status_hint).
    policies: all_success | all_done | any_success
    """
    if policy == "any_success":
        if completed:
            return True, "completed"
        if failed and not (expected_branches - failed - completed):
            return True, "failed"
        return False, None
    if policy == "all_done":
        if expected_branches <= (completed | failed):
            return True, "completed" if not failed else "partially_completed"
        return False, None
    # all_success
    if failed & expected_branches:
        return True, "failed"
    if expected_branches <= completed:
        return True, "completed"
    return False, None
