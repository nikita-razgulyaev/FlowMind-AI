"""Запуск workflow: проверка лимитов тарифа, загрузка подключений пользователя, выполнение, сохранение."""
import asyncio
import traceback
import logging
from collections import OrderedDict, defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import async_session
from ..models import Connection, Execution, User, Workflow
from ..security import decrypt_config
from ..worker import WorkflowEngine, is_error_output
from .execution_plane import (
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    complete_node_execution,
    enqueue_outbox,
    publish_pending_outbox,
    start_node_execution,
)
from .google import GOOGLE_PROVIDERS, refresh_if_needed
from .limits import check_and_count_run, get_user_plan
from .platform_ai import platform_guard

_running: dict[int, int] = defaultdict(int)

# Прогресс запусков для индикатора на холсте. В памяти процесса: после завершения хранится ещё MAX_TRACKED запусков,
# для остальных статус восстанавливается из сохранённых логов.
MAX_TRACKED = 200
_progress: "OrderedDict[int, dict[str, dict]]" = OrderedDict()
_background_tasks: set = set()
_tasks_by_execution: dict[int, asyncio.Task] = {}


def record_progress(execution_id: int, node_id: str, status: str, duration_ms: Optional[int] = None) -> None:
    nodes = _progress.setdefault(execution_id, {})
    nodes[node_id] = {"status": status, "ms": duration_ms}
    while len(_progress) > MAX_TRACKED:
        _progress.popitem(last=False)


def get_progress(execution: Execution) -> dict[str, dict]:
    if execution.id in _progress:
        return _progress[execution.id]
    return {
        entry["node_id"]: {"status": "failed" if is_error_output(entry.get("output")) else "done", "ms": None}
        for entry in (execution.logs or []) if entry.get("node_id")
    }


async def load_connections(db: AsyncSession, user_id: int) -> dict:
    rows = (await db.execute(select(Connection).where(Connection.user_id == user_id))).scalars().all()
    result = {}
    for c in rows:
        try:
            cfg = await refresh_if_needed(c, db) if c.provider in GOOGLE_PROVIDERS else decrypt_config(c.config)
        except Exception:
            # одно проблемное подключение не должно ломать запуск сценариев, которые им не пользуются
            log.warning("Не удалось подготовить подключение %s (%s)", c.id, c.provider)
            cfg = decrypt_config(c.config)
        result[c.id] = {"provider": c.provider, "config": cfg}
    return result

log = logging.getLogger("flowmind.runner")


def _version_for_run(workflow: Workflow, source: Optional[str]) -> Optional[str]:
    """Кнопка «Запустить» в редакторе гоняет рабочую копию (то, что на холсте); триггеры и расписания — боевую версию."""
    draft = getattr(workflow, "draft_version_id", None)
    live = getattr(workflow, "published_version_id", None)
    if source in ("manual", "test"):
        return draft or live
    return live or draft


async def create_execution(
    db: AsyncSession, user: User, workflow: Workflow, trigger_data: Optional[dict[str, Any]] = None,
    source: str = "manual",
) -> Execution:
    """Проверка лимитов и создание записи запуска (статус running)."""
    if _running[user.id] >= settings.max_parallel_executions_per_user:
        raise HTTPException(429, detail={"code": "too_many_runs", "message": "Слишком много одновременных запусков, дождитесь завершения предыдущих"})

    plan = await get_user_plan(db, user)
    await check_and_count_run(db, user, plan, workflow.is_ai)

    # Привязка к опубликованной (или черновой) версии Workflow + иерархия
    version_id = _version_for_run(workflow, source)
    execution = Execution(
        user_id=user.id,
        workflow_id=workflow.id,
        workflow_version_id=version_id,
        organization_id=getattr(workflow, "organization_id", None),
        project_id=getattr(workflow, "project_id", None),
        status="running",
        source=source,
        is_ai=workflow.is_ai,
        trigger_data=trigger_data,
    )
    db.add(execution)
    await db.commit()
    await db.refresh(execution)
    return execution


async def execute_execution(
    db: AsyncSession, user: User, workflow: Workflow, execution: Execution, trigger_data: Optional[dict[str, Any]] = None,
) -> Execution:
    connections = await load_connections(db, user.id)
    # Предпочитаем граф из опубликованной/черновой версии, если есть
    nodes, edges = workflow.nodes, workflow.edges
    version_id = _version_for_run(workflow, getattr(execution, "source", None))
    if version_id:
        from ..models import WorkflowVersion
        ver = await db.get(WorkflowVersion, version_id)
        if ver:
            nodes = ver.nodes or nodes
            edges = ver.edges or edges
            if not execution.workflow_version_id:
                execution.workflow_version_id = ver.id

    engine = WorkflowEngine(
        {"name": workflow.name, "nodes": nodes, "edges": edges},
        execution.id, connections=connections, llm_guard=platform_guard,
        on_progress=lambda node_id, status, ms: record_progress(execution.id, node_id, status, ms),
    )

    # Stage 3: scoped variables → context.vars
    try:
        from .variables import resolve_variables
        org_id = getattr(execution, "organization_id", None) or getattr(workflow, "organization_id", None)
        ws_id = None
        proj_id = getattr(execution, "project_id", None) or getattr(workflow, "project_id", None)
        if proj_id:
            from ..models import Project
            proj = await db.get(Project, proj_id)
            if proj:
                ws_id = proj.workspace_id
        resolved = await resolve_variables(
            db, organization_id=org_id, workspace_id=ws_id, project_id=proj_id
        )
        if resolved:
            engine.context["vars"] = resolved
            for k, v in resolved.items():
                engine.context.setdefault(f"var_{k}", v)
    except Exception:
        traceback.print_exc()

    # Stage 3: Replay seed_context (reuse upstream outputs)
    if isinstance(execution.result, dict) and execution.result.get("seed_context"):
        for nid, out in (execution.result.get("seed_context") or {}).items():
            if nid not in engine.context:
                engine.context[nid] = out

    execution.status = "running"
    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="execution.started",
        payload={"workflow_id": workflow.id, "source": execution.source},
    )
    await db.commit()

    _running[user.id] += 1
    try:
        result = await asyncio.wait_for(engine.execute(trigger_data), timeout=settings.max_execution_seconds)
        wait_marker = None
        if isinstance(result, dict) and isinstance(result.get("_flowmind_wait"), dict):
            wait_marker = result["_flowmind_wait"]
        elif isinstance(getattr(engine, "context", None), dict) and isinstance(engine.context.get("_flowmind_wait"), dict):
            wait_marker = engine.context["_flowmind_wait"]

        # Ошибки нод (LLM Error, HTTP Error и т.п.) не бросают исключение — движок продолжает.
        error_outputs = [
            entry.get("output")
            for entry in engine.logs
            if is_error_output(entry.get("output"))
        ]
        progress_nodes = _progress.get(execution.id, {})
        has_failed_progress = any(s.get("status") == "failed" for s in progress_nodes.values())
        if wait_marker and not error_outputs:
            from .execution_plane import mark_execution_waiting, STATUS_WAITING as EP_WAITING
            await mark_execution_waiting(
                db, execution,
                reason=str(wait_marker.get("reason") or "wait"),
                context_snapshot=wait_marker,
            )
            execution.status = EP_WAITING
            execution.result = _jsonable({
                "waiting": wait_marker,
                "partial_context": {
                    k: v for k, v in (result or {}).items()
                    if not str(k).startswith("_")
                },
            })
        elif error_outputs or has_failed_progress:
            execution.status = STATUS_FAILED
            # legacy: UI ещё может ждать "failed"
            payload = result if isinstance(result, dict) else {"result": result}
            if isinstance(payload, dict) and "error" not in payload:
                payload = {**payload, "error": error_outputs[0] if error_outputs else "Один или несколько шагов завершились с ошибкой"}
            execution.result = _jsonable(payload)
        else:
            # dual status: completed (канон) + success (legacy для UI)
            execution.status = "success"
            execution.result = _jsonable(result)
    except asyncio.CancelledError:                 # кнопка «Стоп»
        execution.status = "cancelled"
        execution.result = {"error": "Остановлено пользователем"}
        for state in _progress.get(execution.id, {}).values():
            if state["status"] == "running":
                state["status"] = "stopped"
    except asyncio.TimeoutError:
        execution.status = STATUS_FAILED
        execution.result = {"error": f"Превышено максимальное время выполнения ({settings.max_execution_seconds} с)"}
    except Exception as e:
        traceback.print_exc()
        execution.status = STATUS_FAILED
        execution.result = {"error": str(e)}
    finally:
        _running[user.id] -= 1

    execution.logs = _jsonable(engine.logs)
    execution.finished_at = datetime.now(timezone.utc)

    # Фиксируем NodeExecution + Attempt по логам движка (мощное ядро, UI без изменений)
    try:
        await _persist_node_executions(db, execution, engine.logs or [])
    except Exception:
        traceback.print_exc()

    await enqueue_outbox(
        db,
        aggregate_type="execution",
        aggregate_id=str(execution.id),
        event_type="execution.finished",
        payload={"status": execution.status},
    )
    try:
        await publish_pending_outbox(db)
    except Exception:
        pass
    await db.commit()
    return execution


async def _persist_node_executions(db: AsyncSession, execution: Execution, logs: list) -> None:
    """Записывает NodeExecution/Attempt из логов WorkflowEngine."""
    for entry in logs:
        node_id = entry.get("node_id") or entry.get("id")
        if not node_id:
            continue
        output = entry.get("output")
        err = is_error_output(output)
        node_exec, attempt = await start_node_execution(
            db, execution, str(node_id),
            input_data=entry.get("input"),
        )
        await complete_node_execution(
            db, node_exec, attempt,
            output_data=None if err else output,
            error=str(output)[:2000] if err else None,
            error_code="NODE_ERROR" if err else None,
        )


async def run_workflow(
    db: AsyncSession, user: User, workflow: Workflow, trigger_data: Optional[dict[str, Any]] = None,
    source: str = "manual",
) -> Execution:
    execution = await create_execution(db, user, workflow, trigger_data, source)
    return await execute_execution(db, user, workflow, execution, trigger_data)


def start_in_background(execution_id: int, user_id: int, workflow_id: int, trigger_data: Optional[dict[str, Any]]) -> None:
    """Выполняет уже созданный запуск в фоне (своя сессия БД): ответ клиенту уходит сразу, прогресс читается опросом.

    При settings.hybrid_worker_enabled — только outbox execution.queued (забирает отдельный worker_main).
    """
    from ..config import settings

    if settings.hybrid_worker_enabled:
        async def enqueue_job():
            from .hybrid_worker import enqueue_execution_job
            async with async_session() as db:
                execution = await db.get(Execution, execution_id)
                if not execution:
                    return
                await enqueue_execution_job(
                    db, execution,
                    user_id=user_id,
                    workflow_id=workflow_id,
                    trigger_data=trigger_data,
                )
                await db.commit()
        task = asyncio.create_task(enqueue_job())
        _background_tasks.add(task)
        task.add_done_callback(lambda t: _background_tasks.discard(t))
        return

    async def job():
        async with async_session() as db:
            execution = await db.get(Execution, execution_id)
            workflow = await db.get(Workflow, workflow_id)
            user = await db.get(User, user_id)
            if not (execution and workflow and user):
                return
            try:
                await execute_execution(db, user, workflow, execution, trigger_data)
            except Exception:
                traceback.print_exc()
                execution.status = "failed"
                execution.result = {"error": "Внутренняя ошибка запуска"}
                execution.finished_at = datetime.now(timezone.utc)
                await db.commit()

    task = asyncio.create_task(job())
    _background_tasks.add(task)
    _tasks_by_execution[execution_id] = task
    task.add_done_callback(lambda t: (_background_tasks.discard(t), _tasks_by_execution.pop(execution_id, None)))


def cancel_task(execution_id: int) -> bool:
    """Останавливает выполняющийся запуск. False — живой задачи нет."""
    task = _tasks_by_execution.get(execution_id)
    if not task or task.done():
        return False
    task.cancel()
    return True


def _jsonable(value):
    import json
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))
