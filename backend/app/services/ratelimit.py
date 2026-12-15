"""Rate limiter: in-memory по умолчанию; Redis при REDIS_URL (карта §4)."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from ..config import settings

log = logging.getLogger("flowmind.ratelimit")

_redis = None
_redis_failed = False


def _get_redis():
    global _redis, _redis_failed
    if _redis_failed or not (settings.redis_url or "").strip():
        return None
    if _redis is not None:
        return _redis
    try:
        import redis  # type: ignore

        _redis = redis.Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=1.5)
        _redis.ping()
        log.info("Rate limit: Redis backend enabled")
        return _redis
    except Exception as e:
        log.warning("Rate limit: Redis unavailable (%s) — in-memory fallback", e)
        _redis_failed = True
        _redis = None
        return None


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int, name: str = "default"):
        self.limit = limit
        self.window = window_seconds
        self.name = name
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        r = _get_redis()
        if r is not None:
            return self._allow_redis(r, key)
        return self._allow_memory(key)

    def _allow_memory(self, key: str) -> bool:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        if len(self._hits) > 20000:
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > self.window]:
                self._hits.pop(k, None)
        return True

    def _allow_redis(self, r, key: str) -> bool:
        full = f"rl:{self.name}:{key}"
        now = time.time()
        pipe = r.pipeline()
        pipe.zremrangebyscore(full, 0, now - self.window)
        pipe.zcard(full)
        pipe.zadd(full, {str(now): now})
        pipe.expire(full, int(self.window) + 5)
        try:
            results = pipe.execute()
            count = int(results[1] or 0)
            return count < self.limit
        except Exception as e:
            log.warning("Redis rate limit error: %s — memory fallback", e)
            return self._allow_memory(key)

    def check(self, key: str, message: str = "Слишком много запросов, попробуйте позже"):
        if not self.allow(key):
            raise HTTPException(429, detail={"code": "rate_limited", "message": message})


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


login_limiter = RateLimiter(limit=10, window_seconds=300, name="login")
register_limiter = RateLimiter(limit=10, window_seconds=3600, name="register")
email_limiter = RateLimiter(limit=5, window_seconds=3600, name="email")
ai_chat_limiter = RateLimiter(limit=20, window_seconds=60, name="ai_chat")
telegram_chat_limiter = RateLimiter(limit=20, window_seconds=60, name="tg_chat")
webhook_limiter = RateLimiter(limit=60, window_seconds=60, name="webhook")
feedback_burst_limiter = RateLimiter(limit=5, window_seconds=60, name="fb_burst")
feedback_hour_limiter = RateLimiter(limit=40, window_seconds=3600, name="fb_hour")
