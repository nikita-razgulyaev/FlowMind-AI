"""WebSocket для живого совместного редактирования. Протокол и правила: services/collab.py."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import async_session
from ..deps import get_local_user
from ..models import User
from ..security import decode_access_token
from ..services import access
from ..services.collab import CLOSE_ELSEWHERE, CLOSE_FORBIDDEN, MAX_MESSAGE_BYTES, hub

router = APIRouter()
log = logging.getLogger("flowmind.collab")


async def _authenticate(db: AsyncSession, token: Optional[str]) -> Optional[User]:
    """Токен приходит первым сообщением, а не в адресе: адреса попадают в логи прокси."""
    if not settings.auth_required:
        return await get_local_user(db)
    user_id = decode_access_token(token or "")
    user = await db.get(User, user_id) if user_id else None
    return user if user is not None and user.is_active else None


async def _deny(ws: WebSocket, code: int, reason: str) -> None:
    try:
        await ws.send_text(json.dumps({"type": "error", "code": reason, "message": "Нет доступа к совместному редактированию"}))
        await ws.close(code=code)
    except Exception:
        pass


@router.websocket("/ws/workflows/{workflow_id}")
async def workflow_socket(ws: WebSocket, workflow_id: int):
    await ws.accept()
    if not settings.collab_enabled:
        return await _deny(ws, CLOSE_FORBIDDEN, "disabled")
    try:
        first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
        if not isinstance(first, dict) or first.get("type") != "auth":
            raise ValueError("первым должно быть сообщение auth")
    except Exception:
        return await _deny(ws, CLOSE_FORBIDDEN, "bad_auth")

    async with async_session() as db:
        user = await _authenticate(db, first.get("token"))
        if user is None:
            return await _deny(ws, CLOSE_FORBIDDEN, "not_authenticated")
        try:
            await access.load_for_edit(db, user, workflow_id)      # владелец или редактор; зрителям и чужим сценарий «не существует»
        except HTTPException:
            return await _deny(ws, CLOSE_FORBIDDEN, "forbidden")

    joined = await hub.join(ws, workflow_id, user)
    if joined is None:
        return await _deny(ws, CLOSE_ELSEWHERE, "room_elsewhere")
    room, peer = joined
    try:
        while True:
            text = await ws.receive_text()
            if len(text) > MAX_MESSAGE_BYTES:
                await ws.close(code=1009)
                break
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if not await hub.handle(room, peer, msg):
                break
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("Сбой соединения совместного редактирования")
    finally:
        await hub.leave(room, peer)
