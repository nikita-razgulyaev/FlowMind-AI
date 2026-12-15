"""Presence API — who is viewing a workflow (collab MVP)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..deps import get_current_user
from ..models import User
from ..services import presence as presence_svc

router = APIRouter(tags=["presence"])


class HeartbeatIn(BaseModel):
    workflow_id: int
    name: Optional[str] = None


@router.post("/presence/heartbeat")
async def heartbeat(body: HeartbeatIn, user: User = Depends(get_current_user)):
    viewers = presence_svc.heartbeat(
        body.workflow_id,
        user.id,
        name=body.name or user.name or "",
        email=user.email or "",
    )
    return {"viewers": viewers, "ttl_seconds": presence_svc.TTL_SECONDS}


@router.get("/presence/workflows/{workflow_id}")
async def viewers(workflow_id: int, user: User = Depends(get_current_user)):
    return {"viewers": presence_svc.list_viewers(workflow_id)}


@router.post("/presence/leave")
async def leave(body: HeartbeatIn, user: User = Depends(get_current_user)):
    presence_svc.leave(body.workflow_id, user.id)
    return {"ok": True}
