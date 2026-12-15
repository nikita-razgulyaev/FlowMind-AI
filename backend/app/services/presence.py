"""In-memory presence for collab MVP (Stage 6+).

Не замена CRDT/OT: только «кто сейчас смотрит workflow».
В multi-worker / multi-instance нужна Redis/DB — здесь процесс-локальный store.
"""
from __future__ import annotations

import threading
import time
from typing import Any

_lock = threading.Lock()
# workflow_id -> user_id -> {name, email, ts}
_STORE: dict[str, dict[int, dict[str, Any]]] = {}
TTL_SECONDS = 45


def heartbeat(
    workflow_id: int | str,
    user_id: int,
    *,
    name: str = "",
    email: str = "",
) -> list[dict[str, Any]]:
    wid = str(workflow_id)
    now = time.time()
    with _lock:
        bucket = _STORE.setdefault(wid, {})
        bucket[user_id] = {"user_id": user_id, "name": name or email or str(user_id), "email": email, "ts": now}
        return _alive(bucket, now)


def list_viewers(workflow_id: int | str) -> list[dict[str, Any]]:
    wid = str(workflow_id)
    now = time.time()
    with _lock:
        bucket = _STORE.get(wid) or {}
        return _alive(bucket, now)


def leave(workflow_id: int | str, user_id: int) -> None:
    wid = str(workflow_id)
    with _lock:
        bucket = _STORE.get(wid)
        if bucket and user_id in bucket:
            del bucket[user_id]
            if not bucket:
                _STORE.pop(wid, None)


def _alive(bucket: dict[int, dict[str, Any]], now: float) -> list[dict[str, Any]]:
    dead = [uid for uid, meta in bucket.items() if now - float(meta.get("ts") or 0) > TTL_SECONDS]
    for uid in dead:
        del bucket[uid]
    return [
        {"user_id": m["user_id"], "name": m.get("name") or "", "email": m.get("email") or ""}
        for m in sorted(bucket.values(), key=lambda x: str(x.get("name") or x.get("user_id")))
    ]
