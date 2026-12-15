"""API Testing Engine: CRUD test cases + run."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import User, Workflow, WorkflowTestCase, utcnow
from ..deps import get_current_user
from ..services.testing_engine import create_test_case, run_test_case

router = APIRouter(tags=["testing"])


class TestCaseCreate(BaseModel):
    name: str = "Test case"
    description: str = ""
    trigger_data: dict = Field(default_factory=lambda: {"input": ""})
    mocks: list = Field(default_factory=list)
    assertions: list = Field(default_factory=list)


class TestCaseUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    trigger_data: Optional[dict] = None
    mocks: Optional[list] = None
    assertions: Optional[list] = None


def _case_dict(c: WorkflowTestCase) -> dict:
    return {
        "id": c.id,
        "workflow_id": c.workflow_id,
        "name": c.name,
        "description": c.description or "",
        "trigger_data": c.trigger_data or {},
        "mocks": c.mocks or [],
        "assertions": c.assertions or [],
        "last_result": c.last_result,
        "last_run_at": c.last_run_at,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


async def _own_workflow(db: AsyncSession, user: User, workflow_id: int) -> Workflow:
    wf = await db.get(Workflow, workflow_id)
    if not wf or wf.user_id != user.id:
        raise HTTPException(404, "Workflow not found")
    return wf


@router.get("/workflows/{workflow_id}/test-cases")
async def list_test_cases(
    workflow_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _own_workflow(db, user, workflow_id)
    rows = (
        await db.execute(
            select(WorkflowTestCase)
            .where(WorkflowTestCase.workflow_id == workflow_id)
            .order_by(WorkflowTestCase.created_at.desc())
        )
    ).scalars().all()
    return {"items": [_case_dict(c) for c in rows]}


@router.post("/workflows/{workflow_id}/test-cases")
async def create_case(
    workflow_id: int,
    data: TestCaseCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _own_workflow(db, user, workflow_id)
    case = await create_test_case(
        db, workflow_id,
        name=data.name,
        description=data.description,
        trigger_data=data.trigger_data,
        mocks=data.mocks,
        assertions=data.assertions,
        created_by=user.id,
    )
    await db.commit()
    await db.refresh(case)
    return _case_dict(case)


@router.put("/workflows/{workflow_id}/test-cases/{case_id}")
async def update_case(
    workflow_id: int,
    case_id: str,
    data: TestCaseUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _own_workflow(db, user, workflow_id)
    case = await db.get(WorkflowTestCase, case_id)
    if not case or case.workflow_id != workflow_id:
        raise HTTPException(404, "Test case not found")
    if data.name is not None:
        case.name = data.name
    if data.description is not None:
        case.description = data.description
    if data.trigger_data is not None:
        case.trigger_data = data.trigger_data
    if data.mocks is not None:
        case.mocks = data.mocks
    if data.assertions is not None:
        case.assertions = data.assertions
    case.updated_at = utcnow()
    await db.commit()
    await db.refresh(case)
    return _case_dict(case)


@router.delete("/workflows/{workflow_id}/test-cases/{case_id}")
async def delete_case(
    workflow_id: int,
    case_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _own_workflow(db, user, workflow_id)
    case = await db.get(WorkflowTestCase, case_id)
    if not case or case.workflow_id != workflow_id:
        raise HTTPException(404, "Test case not found")
    await db.delete(case)
    await db.commit()
    return {"ok": True}


@router.post("/workflows/{workflow_id}/test-cases/{case_id}/run")
async def run_case(
    workflow_id: int,
    case_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _own_workflow(db, user, workflow_id)
    case = await db.get(WorkflowTestCase, case_id)
    if not case or case.workflow_id != workflow_id:
        raise HTTPException(404, "Test case not found")
    result = await run_test_case(db, wf, case, user_id=user.id)
    await db.commit()
    return {"test_case_id": case.id, **result}


@router.post("/workflows/{workflow_id}/test-cases/run-all")
async def run_all_cases(
    workflow_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    wf = await _own_workflow(db, user, workflow_id)
    rows = (
        await db.execute(
            select(WorkflowTestCase).where(WorkflowTestCase.workflow_id == workflow_id)
        )
    ).scalars().all()
    results = []
    for case in rows:
        r = await run_test_case(db, wf, case, user_id=user.id)
        results.append({"test_case_id": case.id, "name": case.name, **r})
    await db.commit()
    passed = sum(1 for r in results if r.get("passed"))
    return {"total": len(results), "passed": passed, "failed": len(results) - passed, "results": results}
