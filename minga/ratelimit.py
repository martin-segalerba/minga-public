"""Rate limiting for the API (issue #10).

The pilot runs one process, so the default is in memory. `RedisLimiter` is
the same sliding window shared by several processes; it is tested with a
fake client and turns on with MINGA_REDIS_URL (needs the `redis` package).
Keys are hashes of the token, never the token itself.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
import uuid
from collections import defaultdict, deque
from typing import Callable, Protocol

WINDOW_SECONDS = 60
log = logging.getLogger("minga")


def limiter_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:32]


class Limiter(Protocol):
    per_minute: int

    def hit(self, key: str) -> bool: ...


class MemoryLimiter:
    """Sliding window per key, for one process."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic):
        self.per_minute = per_minute
        self.clock = clock
        self.hits: dict[str, deque] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        now = self.clock()
        q = self.hits[key]
        while q and now - q[0] > WINDOW_SECONDS:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


class RedisLimiter:
    """Sliding window in a Redis sorted set, shared by every process.

    Each hit is added and counted in one MULTI/EXEC, so two processes can't
    both slip past the limit. A rejected hit also counts, which only makes a
    client that keeps hammering wait longer. If Redis is down the request is
    let through and logged: the limiter protects capacity, it is not what
    keeps data safe (tokens and roles do that)."""

    def __init__(self, client, per_minute: int, prefix: str = "minga:rl:", clock: Callable[[], float] = time.time):
        self.client = client
        self.per_minute = per_minute
        self.prefix = prefix
        self.clock = clock

    def hit(self, key: str) -> bool:
        now = self.clock()
        k = self.prefix + key
        try:
            pipe = self.client.pipeline(transaction=True)
            pipe.zremrangebyscore(k, 0, now - WINDOW_SECONDS)
            pipe.zadd(k, {f"{now:.6f}-{uuid.uuid4().hex[:8]}": now})
            pipe.zcard(k)
            pipe.expire(k, WINDOW_SECONDS + 1)
            count = pipe.execute()[2]
        except Exception:  # noqa: BLE001 - any client error: fail open, but say so
            log.warning("rate limiter: Redis unavailable, letting the request through", exc_info=True)
            return True
        return count <= self.per_minute


def limiter_from_env(per_minute: int) -> Limiter:
    url = os.environ.get("MINGA_REDIS_URL", "").strip()
    if not url:
        return MemoryLimiter(per_minute)
    try:
        import redis  # optional dependency, only when several processes share the limit
    except ImportError as exc:
        raise RuntimeError("MINGA_REDIS_URL is set but the 'redis' package is not installed "
                           "(pip install 'minga[redis]')") from exc
    return RedisLimiter(redis.Redis.from_url(url), per_minute)
