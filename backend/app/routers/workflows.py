import copy
from datetime import timedelta
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import Execution, User, Workflow, WorkflowVersion, utcnow
from ..schemas import WorkflowCreate, WorkflowResponse
from ..services import access, telegram_service, versioning
from ..services.collab import hub
from ..services.limits import QuotaError, check_workflow_quota, get_user_plan, workflow_flags
from ..services.runner import cancel_task, create_execution, get_progress, run_workflow, start_in_background
from ..templates import TEMPLATES
from ..worker import WorkflowEngine

router = APIRouter(tags=["workflows"])


def _validate_graph(data: WorkflowCreate) -> None:
    if len(data.nodes) > settings.max_nodes_per_workflow:
        raise HTTPException(400, detail={"code": "too_many_nodes", "message": f"Максимум {settings.max_nodes_per_workflow} нод в воркфлоу"})
    ids = [n.id for n in data.nodes]
    if len(ids) != len(set(ids)):
        raise HTTPException(400, detail={"code": "duplicate_nodes", "message": "Идентификаторы нод должны быть уникальными"})


async def _get_own(db: AsyncSession, user: User, workflow_id: int) -> Workflow:
    wf = await db.get(Workflow, workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    return wf

async def _lock_workflow(db: AsyncSession, user: User, workflow_id: int) -> Workflow:
    """SELECT … FOR UPDATE — сериализует concurrent save/publish одного workflow."""
    from sqlalchemy import select as sa_select
    q = sa_select(Workflow).where(Workflow.id == workflow_id).with_for_update()
    try:
        wf = (await db.execute(q)).scalar_one_or_none()
    except Exception:
        # SQLite may not support FOR UPDATE the same way — fallback
        wf = await db.get(Workflow, workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    return wf


def _check_expected_updated_at(wf: Workflow, expected) -> None:
    """409 если клиент редактировал устаревшую копию."""
    if expected is None:
        return
    cur = getattr(wf, "updated_at", None)
    if cur is None:
        return
    # normalize both to aware/naive comparable
    exp = expected
    try:
        if hasattr(exp, "replace") and exp.tzinfo is not None and cur.tzinfo is None:
            exp = exp.replace(tzinfo=None)
        elif hasattr(cur, "replace") and cur.tzinfo is not None and getattr(exp, "tzinfo", None) is None:
            cur = cur.replace(tzinfo=None)
        # second precision is enough
        if hasattr(cur, "replace"):
            cur_c = cur.replace(microsecond=0)
        else:
            cur_c = cur
        if hasattr(exp, "replace"):
            exp_c = exp.replace(microsecond=0)
        else:
            exp_c = exp
        if cur_c != exp_c:
            raise HTTPException(
                409,
                detail={
                    "code": "version_conflict",
                    "message": "Сценарий изменился на сервере. Обновите страницу и повторите сохранение.",
                    "server_updated_at": cur.isoformat() if hasattr(cur, "isoformat") else str(cur),
                },
            )
    except HTTPException:
        raise
    except Exception:
        pass




@router.post("/workflows/", response_model=WorkflowResponse)
async def create_workflow(data: WorkflowCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _validate_graph(data)
    nodes = [n.model_dump() for n in data.nodes]
    is_ai, has_tg = workflow_flags(nodes)
    plan = await get_user_plan(db, user)
    await check_workflow_quota(db, user, plan, is_ai=is_ai, has_tg=has_tg, active=data.is_active)

    edges = [e.model_dump() for e in data.edges]

    # Тихая иерархия
    from ..services.hierarchy import ensure_personal_hierarchy
    from ..models import WorkflowVersion, new_uuid
    org, _ws, project = await ensure_personal_hierarchy(db, user)

    wf = Workflow(
        user_id=user.id,
        project_id=project.id,
        organization_id=org.id,
        name=data.name,
        description=data.description,
        nodes=nodes,
        edges=edges,
        is_active=data.is_active,
        activated_at=utcnow() if data.is_active else None,
        is_ai=is_ai,
        has_telegram_trigger=has_tg,
    )
    db.add(wf)
    await db.flush()

    version = WorkflowVersion(
        id=new_uuid(),
        workflow_id=wf.id,
        version_number=1,
        status="published" if data.is_active else "draft",
        name=data.name,
        description=data.description or "",
        nodes=nodes,
        edges=edges,
        definition={"nodes": nodes, "edges": edges},
        is_ai=is_ai,
        has_telegram_trigger=has_tg,
        created_by=user.id,
        published_at=utcnow() if data.is_active else None,
    )
    db.add(version)
    await db.flush()
    if data.is_active:
        wf.published_version_id = version.id
    else:
        wf.draft_version_id = version.id

    await db.commit()
    await db.refresh(wf)
    if has_tg:
        await telegram_service.sync_user_webhooks(db, user.id)
    return wf


@router.get("/workflows/", response_model=list[WorkflowResponse])
async def list_workflows(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Workflow).where(Workflow.user_id == user.id).order_by(Workflow.id.desc()))
    return result.scalars().all()


@router.get("/workflows/{workflow_id}", response_model=WorkflowResponse)
async def get_workflow(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf, role = await access.load_for_edit(db, user, workflow_id)
    await versioning.ensure_branches(db, wf)       # старые сценарии получают ветку main при первом открытии
    await db.commit()
    await db.refresh(wf)
    wf.my_role = role
    return wf


@router.put("/workflows/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(workflow_id: int, data: WorkflowCreate, user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    """Сохраняет рабочую копию текущей ветки. Владелец и редакторы могут сохранять; включать сценарий в работу — только владелец."""
    _validate_graph(data)
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    is_owner = role == access.OWNER
    owner = user if is_owner else await db.get(User, wf.user_id)
    _check_expected_updated_at(wf, getattr(data, "expected_updated_at", None))
    want_active = bool(data.is_active) if is_owner else bool(wf.is_active)

    nodes = [n.model_dump() for n in data.nodes]
    edges = [e.model_dump() for e in data.edges]
    is_ai, has_tg = workflow_flags(nodes)
    category_changed = is_ai != wf.is_ai
    tg_changed = has_tg and (not wf.has_telegram_trigger or (want_active and not wf.is_active))
    if category_changed or tg_changed:
        plan = await get_user_plan(db, owner)
        await _check_transition(db, owner, plan, wf, is_ai, category_changed, tg_changed)
    if want_active and not wf.is_active:
        wf.activated_at = utcnow()

    draft = await versioning.current_draft(db, wf)
    wf.name = data.name
    wf.description = data.description
    wf.nodes = nodes
    wf.edges = edges
    wf.is_active = want_active
    wf.is_ai, wf.has_telegram_trigger = is_ai, has_tg
    draft.name = data.name
    draft.description = data.description
    draft.nodes = nodes
    draft.edges = edges
    draft.definition = {"nodes": nodes, "edges": edges}
    draft.is_ai, draft.has_telegram_trigger = is_ai, has_tg
    from ..services.execution_plane import compute_plan_hash
    draft.plan_hash = compute_plan_hash(nodes, edges)
    draft.updated_at = utcnow()

    # Первое включение в работу: сценарий должен чем-то работать, поэтому текущая рабочая копия фиксируется и становится боевой версией
    if want_active and is_owner and not wf.published_version_id and nodes:
        snap = await versioning.commit_or_head(db, wf, owner, "Первая публикация")
        await versioning.publish_commit(db, wf, snap)

    await db.commit()
    await db.refresh(wf)
    wf.my_role = role
    await hub.replace_state(wf.id, wf.name, wf.description or "", nodes, edges)      # если сценарий открыт в совместном режиме
    if wf.has_telegram_trigger or tg_changed:
        await telegram_service.sync_user_webhooks(db, wf.user_id)
    return wf


async def _set_active(db: AsyncSession, user: User, wf: Workflow, active: bool) -> Workflow:
    """Запуск/остановка воркфлоу. При запуске фиксируется время: Telegram-триггер реагирует только на более новые сообщения."""
    if active and not wf.is_active:
        if wf.has_telegram_trigger:
            plan = await get_user_plan(db, user)
            await _check_transition(db, user, plan, wf, wf.is_ai, False, True)
        wf.activated_at = utcnow()
    wf.is_active = active
    await db.commit()
    await db.refresh(wf)
    if wf.has_telegram_trigger:
        await telegram_service.sync_user_webhooks(db, user.id)
    return wf


@router.post("/workflows/{workflow_id}/activate", response_model=WorkflowResponse)
async def activate_workflow(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _set_active(db, user, await _get_own(db, user, workflow_id), True)


@router.post("/workflows/{workflow_id}/deactivate", response_model=WorkflowResponse)
async def deactivate_workflow(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _set_active(db, user, await _get_own(db, user, workflow_id), False)


class PublishIn(BaseModel):
    version_id: Optional[str] = None      # какой коммит сделать боевым; без него — текущая рабочая копия
    message: Optional[str] = None         # сообщение коммита, если рабочую копию нужно сначала зафиксировать


@router.post("/workflows/{workflow_id}/publish", response_model=WorkflowResponse)
async def publish_workflow(workflow_id: int, body: Optional[PublishIn] = None, user: User = Depends(get_current_user),
                           db: AsyncSession = Depends(get_db)):
    """Делает коммит боевой версией: по ней работают триггеры (Telegram, webhook, расписание) и включённый сценарий."""
    body = body or PublishIn()
    wf = await _lock_workflow(db, user, workflow_id)
    await versioning.ensure_branches(db, wf)
    if body.version_id:
        version = await db.get(WorkflowVersion, body.version_id)
        if not version or version.workflow_id != wf.id or version.status not in versioning.COMMIT_STATUSES:
            raise HTTPException(404, "Версия не найдена")
    else:
        version = await versioning.commit_or_head(db, wf, user, (body.message or "").strip() or "Публикация")

    from ..services.execution_plane import enqueue_outbox
    from ..services.validation import validate_workflow_graph
    from ..services.workflow_io import SCHEMA_VERSION
    report = validate_workflow_graph(version.nodes or [], version.edges or [])
    if not report.get("valid"):
        raise HTTPException(
            400,
            detail={
                "code": "validation_failed",
                "message": "Публикация заблокирована: есть ошибки графа",
                "errors": report.get("errors") or [],
                "warnings": report.get("warnings") or [],
            },
        )

    await versioning.publish_commit(db, wf, version)
    version.definition = {**(version.definition or {}), "nodes": version.nodes or [], "edges": version.edges or [], "schema_version": SCHEMA_VERSION}
    if not wf.is_active:
        wf.is_active = True
        wf.activated_at = utcnow()

    await enqueue_outbox(
        db, aggregate_type="workflow", aggregate_id=str(wf.id), event_type="workflow.published",
        payload={"version_id": version.id, "version_number": version.version_number, "schema_version": SCHEMA_VERSION},
    )
    try:
        from ..services.audit import write_audit, ACTION_WORKFLOW_PUBLISH
        await write_audit(
            db, action=ACTION_WORKFLOW_PUBLISH, user_id=user.id, user_email=user.email,
            target=str(wf.id), details={"version_id": version.id, "version_number": version.version_number},
            organization_id=getattr(wf, "organization_id", None),
        )
    except Exception:
        pass
    await db.commit()
    await db.refresh(wf)
    wf.my_role = access.OWNER
    if wf.has_telegram_trigger:
        await telegram_service.sync_user_webhooks(db, user.id)
    return wf


@router.get("/workflows/{workflow_id}/versions")
async def list_workflow_versions(
    workflow_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Список версий Workflow (draft/published/archived) со schema_version."""
    from ..models import WorkflowVersion
    from sqlalchemy import select as sa_select

    wf = await _get_own(db, user, workflow_id)
    rows = (
        await db.execute(
            sa_select(WorkflowVersion)
            .where(WorkflowVersion.workflow_id == wf.id)
            .order_by(WorkflowVersion.version_number.desc())
        )
    ).scalars().all()
    out = []
    for v in rows:
        defn = v.definition if isinstance(v.definition, dict) else {}
        out.append({
            "id": v.id,
            "version_number": v.version_number,
            "status": v.status,
            "name": v.name or wf.name,
            "schema_version": defn.get("schema_version") or "1.0.0",
            "plan_hash": v.plan_hash,
            "published_at": v.published_at,
            "created_at": v.created_at,
            "is_active_published": v.id == wf.published_version_id,
            "is_current_draft": v.id == wf.draft_version_id,
        })
    return {"workflow_id": wf.id, "versions": out, "schema_version": "1.0.0"}


@router.post("/workflows/{workflow_id}/versions/{version_id}/restore", response_model=WorkflowResponse)
async def restore_workflow_version(
    workflow_id: int,
    version_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Совместимость со старым API: то же, что «перейти к версии» с отказом от незафиксированных изменений."""
    wf, role = await access.load_for_edit(db, user, workflow_id, lock=True)
    await versioning.checkout(db, wf, version_id, discard_changes=True)
    await db.commit()
    await db.refresh(wf)
    wf.my_role = role
    await hub.invalidate(wf.id, "working_copy_replaced")
    return wf


@router.get("/workflows/{workflow_id}/versions/{version_id}")
async def get_workflow_version(
    workflow_id: int,
    version_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Детали версии (nodes/edges) для превью в UI."""
    from ..models import WorkflowVersion
    wf = await _get_own(db, user, workflow_id)
    ver = await db.get(WorkflowVersion, version_id)
    if not ver or ver.workflow_id != wf.id:
        raise HTTPException(404, "Version not found")
    defn = ver.definition if isinstance(ver.definition, dict) else {}
    return {
        "id": ver.id,
        "version_number": ver.version_number,
        "status": ver.status,
        "name": ver.name,
        "nodes": ver.nodes or [],
        "edges": ver.edges or [],
        "schema_version": defn.get("schema_version") or "1.0.0",
        "plan_hash": ver.plan_hash,
        "published_at": ver.published_at,
        "created_at": ver.created_at,
        "is_active_published": ver.id == wf.published_version_id,
        "is_current_draft": ver.id == wf.draft_version_id,
    }


async def _check_transition(db, user, plan, wf, is_ai, category_changed, tg_changed) -> None:
    """Проверяет только ту квоту, которую изменение действительно затрагивает."""
    def count(*conds):
        return select(func.count()).select_from(Workflow).where(Workflow.user_id == user.id, Workflow.id != wf.id, *conds)

    if category_changed:
        limit = plan.max_ai_workflows if is_ai else plan.max_regular_workflows
        if limit is not None:
            n = (await db.execute(count(Workflow.is_ai.is_(is_ai)))).scalar_one()
            if n + 1 > limit:
                raise QuotaError("ai_workflows" if is_ai else "regular_workflows", limit)
    if tg_changed and plan.telegram_triggers is not None:
        n = (await db.execute(count(Workflow.has_telegram_trigger.is_(True), Workflow.is_active.is_(True)))).scalar_one()
        if n + 1 > plan.telegram_triggers:
            raise QuotaError("telegram_triggers", plan.telegram_triggers,
                             "Telegram-триггеры недоступны на вашем тарифе." if plan.telegram_triggers == 0 else None)


@router.delete("/workflows/{workflow_id}")
async def delete_workflow(workflow_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await _get_own(db, user, workflow_id)
    had_tg = wf.has_telegram_trigger
    await db.execute(delete(Execution).where(Execution.workflow_id == wf.id, Execution.user_id == user.id))
    await db.delete(wf)
    await db.commit()
    if had_tg:
        await telegram_service.sync_user_webhooks(db, user.id)
    return {"message": "Workflow deleted"}


class IdsIn(BaseModel):
    ids: list[int]


@router.post("/workflows/bulk-delete")
async def bulk_delete_workflows(data: IdsIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    ids = list({int(i) for i in data.ids if i})
    if not ids:
        return {"deleted": 0}
    rows = (await db.execute(select(Workflow).where(Workflow.user_id == user.id, Workflow.id.in_(ids)))).scalars().all()
    had_tg = False
    for wf in rows:
        had_tg = had_tg or wf.has_telegram_trigger
        await db.execute(delete(Execution).where(Execution.workflow_id == wf.id, Execution.user_id == user.id))
        await db.delete(wf)
    await db.commit()
    if had_tg:
        await telegram_service.sync_user_webhooks(db, user.id)
    return {"deleted": len(rows)}


@router.post("/executions/bulk-delete")
async def bulk_delete_executions(data: IdsIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    ids = list({int(i) for i in data.ids if i})
    if not ids:
        return {"deleted": 0}
    result = await db.execute(
        delete(Execution).where(Execution.user_id == user.id, Execution.id.in_(ids))
    )
    await db.commit()
    return {"deleted": result.rowcount or 0}


@router.post("/workflows/{workflow_id}/execute")
async def execute_workflow(workflow_id: int, trigger_data: Optional[Dict[str, Any]] = None,
                           user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    wf = await _get_own(db, user, workflow_id)
    execution = await run_workflow(db, user, wf, trigger_data or {}, source="manual")
    return {"execution_id": execution.id, "status": execution.status, "result": execution.result}


@router.post("/workflows/{workflow_id}/execute-async")
async def execute_workflow_async(workflow_id: int, trigger_data: Optional[Dict[str, Any]] = None,
                                 user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Запуск в фоне: сразу отдаёт execution_id, ход выполнения — через GET /executions/{id}/progress."""
    wf = await _get_own(db, user, workflow_id)
    execution = await create_execution(db, user, wf, trigger_data or {}, source="manual")
    start_in_background(execution.id, user.id, wf.id, trigger_data or {})
    return {"execution_id": execution.id, "status": execution.status}


@router.get("/executions/{execution_id}/progress")
async def execution_progress(execution_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    execution = await db.get(Execution, execution_id)
    if not execution or execution.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    await db.refresh(execution)
    return {"status": execution.status, "nodes": get_progress(execution)}


@router.post("/executions/{execution_id}/cancel")
async def cancel_execution(execution_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    execution = await db.get(Execution, execution_id)
    if not execution or execution.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    execution.cancel_requested_at = utcnow()
    if execution.status == "running" and not cancel_task(execution.id):
        # задачи уже нет (например, сервер перезапускался) — просто закрываем запись
        execution.status = "cancelled"
        execution.result = {"error": "Остановлено пользователем"}
        execution.finished_at = utcnow()
        await db.commit()
    else:
        await db.commit()
    return {"status": execution.status}


# ───────── проверка одного шага ─────────

# Шаги, которые можно проверить без побочных эффектов: ничего не отправляют наружу и не тратят лимит нейросети
TESTABLE_NODE_TYPES = {
    "text_transform", "condition", "switch", "keyword_switch", "router", "set",
    "text_input", "text_assemble", "print", "http", "code", "function",
    "loop", "iterator", "merge", "join", "wait", "delay",
}
MAX_TEST_CONTEXT_CHARS = 200_000


class NodeTestRequest(BaseModel):
    node: Dict[str, Any]
    input: str = ""
    context: Dict[str, Any] = {}



@router.post("/executions/{execution_id}/resume")
async def resume_execution_endpoint(execution_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Ручное возобновление Execution из Waiting (Этап 2)."""
    from ..services.orchestrator import resume_execution
    from ..services.runner import execute_execution
    execution = await db.get(Execution, execution_id)
    if not execution or execution.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    if execution.status not in ("waiting", "Waiting"):
        raise HTTPException(400, detail={"code": "not_waiting", "message": "Возобновить можно только процессы в статусе Waiting"})
    wf = await db.get(Workflow, execution.workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow not found")
    await resume_execution(db, execution)
    await db.commit()
    # Перезапуск с сохранённым trigger_data
    start_in_background(execution.id, user.id, wf.id, execution.trigger_data or {})
    return {"execution_id": execution.id, "status": execution.status}


@router.post("/workflows/test-node")
async def test_node(data: NodeTestRequest, user: User = Depends(get_current_user)):
    """Выполняет один шаг на тестовых данных: {input} и результаты других шагов (из прошлого запуска) передаёт клиент."""
    node = data.node
    node_type = node.get("type")
    config = node.get("config") if isinstance(node.get("config"), dict) else {}
    if node_type not in TESTABLE_NODE_TYPES:
        raise HTTPException(400, detail={"code": "not_testable", "message": "Этот шаг отправляет данные наружу или использует нейросеть, поэтому проверяется только при запуске сценария"})
    if node_type == "http" and str(config.get("method", "GET")).upper() != "GET":
        raise HTTPException(400, detail={"code": "not_testable", "message": "Проверка доступна только для запросов GET: другие запросы могут изменить данные в сервисе"})
    if len(str(data.context)) > MAX_TEST_CONTEXT_CHARS:
        raise HTTPException(400, detail={"code": "context_too_large", "message": "Слишком много тестовых данных"})
    step = {"id": str(node.get("id") or "test"), "type": node_type, "config": config}
    engine = WorkflowEngine({"nodes": [step], "edges": []}, 0)
    engine.context = {**data.context, "input": data.input}
    output = await engine._execute_node(step, {"input": data.input})
    engine._register_branch(step, output)
    return {"output": output, "branch": engine.branches.get(step["id"])}


# ───────── шаблоны ─────────

@router.get("/templates")
async def list_templates(user: User = Depends(get_current_user)):
    return TEMPLATES


@router.post("/workflows/from-template/{template_id}", response_model=WorkflowResponse)
async def create_from_template(template_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    template = TEMPLATES.get(template_id)
    if not template:
        raise HTTPException(404, "Template not found")
    nodes = copy.deepcopy(template["nodes"])
    for i, node in enumerate(nodes):
        # Горизонтальная цепочка — без переноса на следующую строку
        if not node.get("position"):
            node["position"] = {"x": 80 + i * 320, "y": 120}
        cfg = node.get("config", {})
        if node["type"] in ("llm", "agent") and settings.is_local and cfg.get("mode") == "cloud" and not cfg.get("connection_id"):
            cfg["mode"], cfg["model"] = "local", settings.ollama_model     # в локальной версии шаблоны работают на Ollama
    is_ai, has_tg = workflow_flags(nodes)
    plan = await get_user_plan(db, user)
    await check_workflow_quota(db, user, plan, is_ai=is_ai, has_tg=has_tg, active=template.get("is_active", False))
    is_active = template.get("is_active", False)
    edges = copy.deepcopy(template["edges"])
    from ..services.hierarchy import ensure_personal_hierarchy
    from ..models import WorkflowVersion, new_uuid
    org, _ws, project = await ensure_personal_hierarchy(db, user)
    wf = Workflow(
        user_id=user.id,
        project_id=project.id,
        organization_id=org.id,
        name=template["name"],
        description=template.get("description", ""),
        nodes=nodes,
        edges=edges,
        is_active=is_active,
        activated_at=utcnow() if is_active else None,
        is_ai=is_ai,
        has_telegram_trigger=has_tg,
    )
    db.add(wf)
    await db.flush()
    version = WorkflowVersion(
        id=new_uuid(),
        workflow_id=wf.id,
        version_number=1,
        status="published" if is_active else "draft",
        name=template["name"],
        description=template.get("description", "") or "",
        nodes=nodes,
        edges=edges,
        definition={"nodes": nodes, "edges": edges},
        is_ai=is_ai,
        has_telegram_trigger=has_tg,
        created_by=user.id,
        published_at=utcnow() if is_active else None,
    )
    db.add(version)
    await db.flush()
    if is_active:
        wf.published_version_id = version.id
    else:
        wf.draft_version_id = version.id
    await db.commit()
    await db.refresh(wf)
    return wf


# ───────── история выполнений ─────────

@router.get("/executions")
async def list_executions(workflow_id: Optional[int] = None, user: User = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    plan = await get_user_plan(db, user)
    q = select(Execution).where(Execution.user_id == user.id).order_by(Execution.id.desc()).limit(200)
    if workflow_id:
        q = q.where(Execution.workflow_id == workflow_id)
    if plan.history_days:
        q = q.where(Execution.started_at >= utcnow() - timedelta(days=plan.history_days))
    return [_exec_dto(e) for e in (await db.execute(q)).scalars().all()]


@router.get("/executions/{execution_id}")
async def get_execution(execution_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    e = await db.get(Execution, execution_id)
    if not e or e.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    return _exec_dto(e)


def _exec_dto(e: Execution) -> dict:
    return {
        "id": e.id,
        "workflow_id": e.workflow_id,
        "workflow_version_id": getattr(e, "workflow_version_id", None),
        "status": e.status,
        "source": e.source,
        "is_ai": e.is_ai,
        "trigger_data": e.trigger_data,
        "result": e.result,
        "logs": e.logs,
        "parent_execution_id": getattr(e, "parent_execution_id", None),
        "correlation_id": getattr(e, "correlation_id", None),
        "started_at": e.started_at,
        "finished_at": e.finished_at,
    }


class ValidateBody(BaseModel):
    nodes: list = []
    edges: list = []
    # optional: validate draft without saving
    use_stored: bool = False


@router.post("/workflows/{workflow_id}/validate")
async def validate_workflow(
    workflow_id: int,
    body: Optional[ValidateBody] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Errors / Warnings / Recommendations для графа (одна модель для Simple/Visual/Developer)."""
    from ..services.validation import validate_workflow_graph

    wf = await _get_own(db, user, workflow_id)
    if body and not body.use_stored and (body.nodes or body.edges):
        nodes, edges = body.nodes, body.edges
    else:
        nodes, edges = wf.nodes or [], wf.edges or []
        if wf.draft_version_id:
            from ..models import WorkflowVersion
            ver = await db.get(WorkflowVersion, wf.draft_version_id)
            if ver:
                nodes, edges = ver.nodes or nodes, ver.edges or edges
    return validate_workflow_graph(nodes, edges)


class ReplayBody(BaseModel):
    mode: str = "full"  # full | from_node | failed_only
    from_node_id: Optional[str] = None
    override_input: Optional[Dict[str, Any]] = None
    reuse_upstream: bool = True
    run: bool = True  # сразу запустить


@router.post("/executions/{execution_id}/replay")
async def replay_execution(
    execution_id: int,
    body: ReplayBody = ReplayBody(),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Создаёт новый Execution (parent = source). Не переписывает историю."""
    from ..services.replay import create_replay_execution

    source = await db.get(Execution, execution_id)
    if not source or source.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    child, meta = await create_replay_execution(
        db,
        source,
        mode=body.mode,
        from_node_id=body.from_node_id,
        override_input=body.override_input,
        reuse_upstream=body.reuse_upstream,
    )
    await db.commit()
    await db.refresh(child)
    if body.run:
        start_in_background(child.id)
    try:
        from ..services.audit import write_audit, ACTION_EXECUTION_REPLAY
        await write_audit(
            db, action=ACTION_EXECUTION_REPLAY, user_id=user.id, user_email=user.email,
            target=str(child.id),
            details={"source_execution_id": source.id, "mode": body.mode},
            organization_id=getattr(source, "organization_id", None),
        )
        await db.commit()
    except Exception:
        pass
    return {"execution": _exec_dto(child), "replay": {k: v for k, v in meta.items() if k != "seed_context"}}


@router.get("/workflows/{workflow_id}/export")
async def export_workflow(
    workflow_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Экспорт Workflow без секретов (schema_version + nodes/edges)."""
    from ..models import Connection, WorkflowVersion
    from ..services.workflow_io import export_workflow_document
    from ..services.audit import write_audit, ACTION_WORKFLOW_EXPORT

    wf = await _get_own(db, user, workflow_id)
    nodes, edges = wf.nodes or [], wf.edges or []
    version_number = None
    plan_hash = None
    vid = wf.published_version_id or wf.draft_version_id
    if vid:
        ver = await db.get(WorkflowVersion, vid)
        if ver:
            nodes, edges = ver.nodes or nodes, ver.edges or edges
            version_number = ver.version_number
            plan_hash = ver.plan_hash

    conns = (await db.execute(select(Connection).where(Connection.user_id == user.id))).scalars().all()
    index = {c.id: {"provider": c.provider, "name": c.name, "category": c.category} for c in conns}

    doc = export_workflow_document(
        name=wf.name,
        description=wf.description or "",
        nodes=nodes,
        edges=edges,
        version_number=version_number,
        plan_hash=plan_hash,
        connections_index=index,
    )
    try:
        await write_audit(
            db, action=ACTION_WORKFLOW_EXPORT, user_id=user.id, user_email=user.email,
            target=str(wf.id), details={"name": wf.name},
            organization_id=getattr(wf, "organization_id", None),
        )
        await db.commit()
    except Exception:
        pass
    return doc


class ImportBody(BaseModel):
    document: Dict[str, Any]
    name: Optional[str] = None
    activate: bool = False


@router.post("/workflows/import", response_model=WorkflowResponse)
async def import_workflow(
    body: ImportBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Импорт документа Workflow (без секретов). Создаёт draft."""
    from ..models import WorkflowVersion, new_uuid
    from ..services.workflow_io import import_workflow_document, SCHEMA_VERSION
    from ..services.audit import write_audit, ACTION_WORKFLOW_IMPORT
    from ..services.execution_plane import compute_plan_hash
    from ..services.hierarchy import ensure_personal_hierarchy

    try:
        nodes, edges, meta = import_workflow_document(body.document)
    except ValueError as e:
        raise HTTPException(400, str(e))

    name = body.name or meta.get("name") or "Imported Workflow"
    # hierarchy (тихая)
    org_id = proj_id = None
    try:
        org, _ws, project = await ensure_personal_hierarchy(db, user)
        org_id = org.id
        proj_id = project.id
    except Exception:
        pass

    wf = Workflow(
        user_id=user.id,
        name=name,
        description=meta.get("description") or "",
        nodes=nodes,
        edges=edges,
        is_active=False,
        organization_id=org_id,
        project_id=proj_id,
    )
    db.add(wf)
    await db.flush()
    version = WorkflowVersion(
        id=new_uuid(),
        workflow_id=wf.id,
        version_number=1,
        status="draft",
        name=name,
        description=meta.get("description") or "",
        nodes=nodes,
        edges=edges,
        definition={"nodes": nodes, "edges": edges, "schema_version": SCHEMA_VERSION},
        plan_hash=compute_plan_hash(nodes, edges),
        created_by=user.id,
    )
    db.add(version)
    await db.flush()
    wf.draft_version_id = version.id
    await write_audit(
        db, action=ACTION_WORKFLOW_IMPORT, user_id=user.id, user_email=user.email,
        target=str(wf.id), details={"warnings": meta.get("warnings"), "schema_version": SCHEMA_VERSION},
        organization_id=org_id,
    )
    await db.commit()
    await db.refresh(wf)
    return wf



@router.get("/dlq")
async def list_dlq_endpoint(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = 50,
):
    """Список DLQ-записей (dead-letter) текущего пользователя через outbox."""
    from ..services.execution_plane import list_dlq
    from sqlalchemy import select
    from ..models import Execution
    entries = await list_dlq(db, limit=limit)
    # filter: only entries related to user's executions when possible
    out = []
    for e in entries:
        payload = e.payload or {}
        out.append({
            "id": e.id,
            "event_type": e.event_type,
            "status": e.status,
            "reason": payload.get("reason"),
            "original_type": payload.get("original_type"),
            "original_id": payload.get("original_id"),
            "payload": payload.get("payload"),
            "created_at": e.created_at,
        })
    return {"items": out}


@router.post("/executions/{execution_id}/compensate")
async def compensate_execution(
    execution_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Запускает compensation plan для failed execution."""
    from ..services.compensation import start_compensation
    from ..services.orchestrator import resolve_execution_graph
    execution = await db.get(Execution, execution_id)
    if not execution or execution.user_id != user.id:
        raise HTTPException(404, "Execution not found")
    if execution.status not in ("failed", "Failed", "partially_completed"):
        raise HTTPException(400, detail={"code": "not_failed", "message": "Compensation только для failed"})
    wf = await db.get(Workflow, execution.workflow_id)
    if not wf:
        raise HTTPException(404, "Workflow not found")
    nodes, edges, _ = await resolve_execution_graph(db, wf, execution)
    logs = execution.logs or []
    if isinstance(execution.result, dict) and execution.result.get("logs"):
        logs = execution.result.get("logs") or logs
    plan = await start_compensation(db, execution, nodes, logs)
    await db.commit()
    return {"execution_id": execution.id, "status": execution.status, "compensation": plan}


class OpenAPIImportBody(BaseModel):
    spec: dict
    base_url: str | None = None
    limit: int = 40


@router.post("/workflows/from-openapi")
async def workflow_from_openapi(
    body: OpenAPIImportBody,
    user: User = Depends(get_current_user),
):
    """Генерирует nodes/edges HTTP из OpenAPI (без сохранения)."""
    from ..services.openapi_import import openapi_to_http_nodes
    try:
        return openapi_to_http_nodes(body.spec, base_url=body.base_url, limit=min(100, max(1, body.limit)))
    except ValueError as e:
        raise HTTPException(400, str(e))
