"""Compensation / saga helpers (Stage 3 reliability).

При failed Execution можно запустить compensating actions, описанные
в config узлов как compensation: { type, config } или на уровне workflow.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Execution, utcnow
from .execution_plane import STATUS_COMPENSATING, STATUS_FAILED, enqueue_outbox

log = logging.getLogger("flowmind.compensation")


def collect_compensation_plan(nodes: list, logs: list) -> list[dict]:
    """Собирает compensating actions для узлов, которые успешно отработали (reverse order)."""
    done_ids = []
    for entry in logs or []:
        out = entry.get("output")
        from ..worker import is_error_output
        if not is_error_output(out):
            done_ids.append(entry.get("node_id"))

    by_id = {n.get("id"): n for n in (nodes or []) if isinstance(n, dict)}
    plan = []
    for nid in reversed(done_ids):
        node = by_id.get(nid)
        if not node:
            continue
        cfg = node.get("config") or {}
        comp = cfg.get("compensation")
        if not comp:
            continue
        plan.append({
            "node_id": nid,
            "type": node.get("type"),
            "compensation": comp,
        })
    return plan


async def start_compensation(
    db: AsyncSession,
    execution: Execution,
    nodes: list,
    logs: list,
) -> dict:
    """Помечает execution compensating и пишет plan в result + outbox."""
    plan = collect_compensation_plan(nodes, logs)
    execution.status = STATUS_COMPENSATING
    result = dict(execution.result or {}) if isinstance(execution.result, dict) else {}
    result["compensation"] = {
        "plan": plan,
        "started_at": utcnow().isoformat(),
        "status": "planned" if plan else "nothing_to_compensate",
    }
    execution.result = result
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="execution.compensating",
        payload={"plan_size": len(plan)},
    )
    await db.flush()
    return result["compensation"]


async def run_compensation_actions(
    engine_context: dict,
    plan: list[dict],
    handler_map: Optional[dict] = None,
) -> list[dict]:
    """Выполняет compensation actions (best-effort). handler_map: type -> async callable(config)."""
    results = []
    for step in plan or []:
        comp = step.get("compensation") or {}
        ctype = comp.get("type") or "noop"
        config = comp.get("config") or {}
        try:
            if handler_map and ctype in handler_map:
                out = await handler_map[ctype](config)
            elif ctype == "noop":
                out = {"ok": True}
            else:
                out = {"skipped": True, "reason": f"no handler for {ctype}"}
            results.append({"node_id": step.get("node_id"), "ok": True, "output": out})
        except Exception as exc:
            log.exception("compensation failed for %s", step.get("node_id"))
            results.append({"node_id": step.get("node_id"), "ok": False, "error": str(exc)})
    return results
