"""Подготовка Simple Mode: тот же канонический граф nodes/edges (Stage 3).

UI Simple Mode может вызываться позже; ядро уже умеет строить Visual-совместимый Workflow
из пошагового описания без отдельной runtime-модели.
"""
from __future__ import annotations

def _as_dict(cfg) -> dict:
    if cfg is None:
        return {}
    if isinstance(cfg, dict):
        return dict(cfg)
    if isinstance(cfg, str):
        # treat plain string as print value convenience
        return {"value": cfg}
    return {}


from typing import Any, Optional
from uuid import uuid4


def _nid(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:8]}"


def build_graph_from_simple_steps(steps: list[dict]) -> dict:
    """
    steps: [
      {"kind": "trigger", "type": "webhook"|"manual"|"schedule", "config": {...}},
      {"kind": "action", "type": "http"|"email_send"|..., "config": {...}, "mapping": {...}},
      {"kind": "condition", "expression": "...", "then": [...steps], "else": [...steps]},
      ...
    ]
    Возвращает {"nodes": [...], "edges": [...]} — совместимо с Visual/Developer.
    """
    nodes: list[dict] = []
    edges: list[dict] = []

    def add_node(ntype: str, config: Optional[dict] = None, **extra) -> str:
        nid = _nid(ntype)
        node = {"id": nid, "type": ntype, "config": config or {}}
        node.update(extra)
        nodes.append(node)
        return nid

    def link(a: str, b: str, condition: Optional[str] = None):
        e = {"id": f"{a}-{b}-{uuid4().hex[:6]}", "from_node": a, "to_node": b}
        if condition is not None:
            e["condition"] = condition
        edges.append(e)

    def walk(step_list: list[dict], prev_id: Optional[str]) -> Optional[str]:
        last = prev_id
        for step in step_list or []:
            kind = (step.get("kind") or step.get("type") or "action").lower()
            if kind == "trigger":
                ntype = step.get("type") or "manual"
                last = add_node(ntype, step.get("config") or {})
            elif kind in ("condition",):
                cid = add_node("condition", {
                    "expression": step.get("expression") or step.get("config", {}).get("expression") or "True",
                    **(step.get("config") or {}),
                })
                if last:
                    link(last, cid)
                then_last = walk(step.get("then") or [], cid)
                else_last = walk(step.get("else") or [], cid)
                # label edges from condition
                for e in edges:
                    if e["from_node"] == cid and e["to_node"] == (step.get("then") or [{}])[0:1] and False:
                        pass
                # re-link: first node of then/else
                then_steps = step.get("then") or []
                else_steps = step.get("else") or []
                # walk already linked sequentially from cid only if we pass cid as prev —
                # fix: walk links from prev; for branches set condition on first edge
                if then_steps:
                    # find edges from cid without condition — assign
                    pass
                last = then_last or else_last or cid
                # assign true/false on edges leaving cid
                outs = [e for e in edges if e["from_node"] == cid and "condition" not in e]
                if len(outs) >= 1:
                    outs[0]["condition"] = "true"
                if len(outs) >= 2:
                    outs[1]["condition"] = "false"
            elif kind in ("loop", "iterator"):
                lid = add_node("loop", step.get("config") or {"items": step.get("items", "{input}")})
                if last:
                    link(last, lid)
                last = lid
            else:
                ntype = step.get("type") or "http"
                cfg = _as_dict(step.get("config"))
                if step.get("mapping"):
                    cfg["mapping"] = step["mapping"]
                nid = add_node(ntype, cfg)
                if last:
                    link(last, nid)
                last = nid
        return last

    if not steps:
        add_node("manual", {})
        return {"nodes": nodes, "edges": edges}

    # ensure first is trigger
    if (steps[0].get("kind") or "").lower() != "trigger" and steps[0].get("type") not in (
        "manual", "webhook", "schedule", "telegram_trigger", "email_trigger",
    ):
        steps = [{"kind": "trigger", "type": "manual", "config": {}}] + list(steps)

    walk(steps, None)
    return {"nodes": nodes, "edges": edges}


def simple_http_flow(
    *,
    method: str = "GET",
    url: str,
    body: Any = None,
    trigger: str = "manual",
) -> dict:
    """Минимальный пример: trigger → HTTP — для тестов Simple Mode."""
    return build_graph_from_simple_steps([
        {"kind": "trigger", "type": trigger, "config": {}},
        {"kind": "action", "type": "http", "config": {"method": method, "url": url, "body": body or ""}},
    ])


TRIGGER_TYPES = {"manual", "webhook", "schedule", "telegram_trigger", "email_trigger"}


def graph_to_simple_steps(nodes: list, edges: list) -> list[dict]:
    """Грубое обратное преобразование Visual-графа в linear Simple steps (best-effort).

    Cycles и сложные join не поддерживаются — возвращается топологический список actions.
    """
    nodes = nodes or []
    edges = edges or []
    by_id = {n["id"]: n for n in nodes if isinstance(n, dict) and n.get("id")}
    incoming = {nid: 0 for nid in by_id}
    outgoing: dict[str, list[str]] = {nid: [] for nid in by_id}
    for e in edges:
        if not isinstance(e, dict):
            continue
        a, b = e.get("from_node"), e.get("to_node")
        if a in by_id and b in by_id:
            outgoing[a].append(b)
            incoming[b] = incoming.get(b, 0) + 1

    # starts: triggers or zero-incoming
    starts = [
        nid for nid, n in by_id.items()
        if n.get("type") in TRIGGER_TYPES or incoming.get(nid, 0) == 0
    ]
    if not starts and by_id:
        starts = [next(iter(by_id))]

    visited: set[str] = set()
    order: list[str] = []

    def dfs(nid: str):
        if nid in visited:
            return
        visited.add(nid)
        order.append(nid)
        for nxt in outgoing.get(nid, []):
            dfs(nxt)

    for s in starts:
        dfs(s)
    for nid in by_id:
        if nid not in visited:
            dfs(nid)

    steps: list[dict] = []
    for nid in order:
        n = by_id[nid]
        ntype = n.get("type") or "http"
        cfg = dict(n.get("config") or {})
        if ntype in TRIGGER_TYPES:
            steps.append({"kind": "trigger", "type": ntype, "config": cfg, "id": nid})
        elif ntype == "condition":
            steps.append({
                "kind": "condition",
                "expression": cfg.get("expression") or cfg.get("condition") or "True",
                "config": cfg,
                "id": nid,
                "then": [],
                "else": [],
            })
        else:
            step: dict[str, Any] = {"kind": "action", "type": ntype, "config": cfg, "id": nid}
            if cfg.get("mapping") or cfg.get("input_mapping"):
                step["mapping"] = cfg.get("input_mapping") or cfg.get("mapping")
            steps.append(step)
    return steps


def validate_simple_steps(steps: list) -> list[str]:
    """Лёгкая проверка Simple steps перед компиляцией в граф."""
    errors: list[str] = []
    if not steps:
        errors.append("steps empty")
        return errors
    kinds = [(s.get("kind") or "").lower() for s in steps if isinstance(s, dict)]
    if "trigger" not in kinds and not any(
        (s.get("type") in TRIGGER_TYPES) for s in steps if isinstance(s, dict)
    ):
        # build_graph_from_simple_steps добавит manual — только warning-уровень здесь
        pass
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            errors.append(f"step[{i}] not an object")
            continue
        kind = (s.get("kind") or "action").lower()
        if kind == "condition" and not (s.get("expression") or (s.get("config") or {}).get("expression")):
            errors.append(f"step[{i}] condition without expression")
        if kind == "action" and not s.get("type"):
            errors.append(f"step[{i}] action without type")
    return errors
