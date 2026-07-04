"""Sliding-window rate limiting with pluggable backends.

InMemoryRateLimiter — single-process, zero dependencies.
RedisRateLimiter   — shared state across workers/replicas (sorted sets).

Buckets are opaque strings; callers compose them, e.g. "provider:groq:key:0:rpm"
or "client:default:rpm". `try_acquire` is non-blocking — waiting/queueing
policy belongs to the caller.
"""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from collections import defaultdict

MINUTE = 60.0
DAY = 86400.0


class RateLimiter(ABC):
    @abstractmethod
    async def try_acquire(self, bucket: str, limit: int, window: float) -> bool:
        """Record one event in `bucket` if under `limit` for the trailing `window` seconds."""

    @abstractmethod
    async def usage(self, bucket: str, window: float) -> int:
        """Events recorded in `bucket` within the trailing `window` seconds."""

    async def close(self) -> None:
        pass


class InMemoryRateLimiter(RateLimiter):
    def __init__(self):
        self._events: dict[str, list[float]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def try_acquire(self, bucket: str, limit: int, window: float) -> bool:
        async with self._lock:
            now = time.monotonic()
            events = [t for t in self._events[bucket] if now - t < window]
            if len(events) >= limit:
                self._events[bucket] = events
                return False
            events.append(now)
            self._events[bucket] = events
            return True

    async def usage(self, bucket: str, window: float) -> int:
        now = time.monotonic()
        return sum(1 for t in self._events.get(bucket, []) if now - t < window)


class RedisRateLimiter(RateLimiter):
    """Sorted-set sliding window, atomic via Lua so concurrent replicas can't
    overshoot the limit."""

    _SCRIPT = """
    local bucket = KEYS[1]
    local now = tonumber(ARGV[1])
    local window = tonumber(ARGV[2])
    local limit = tonumber(ARGV[3])
    redis.call('ZREMRANGEBYSCORE', bucket, '-inf', now - window)
    if redis.call('ZCARD', bucket) >= limit then return 0 end
    redis.call('ZADD', bucket, now, now .. '-' .. redis.call('INCR', bucket .. ':seq'))
    redis.call('EXPIRE', bucket, math.ceil(window) + 1)
    redis.call('EXPIRE', bucket .. ':seq', math.ceil(window) + 1)
    return 1
    """

    def __init__(self, url: str):
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(url, decode_responses=True)
        self._script = self._redis.register_script(self._SCRIPT)

    async def try_acquire(self, bucket: str, limit: int, window: float) -> bool:
        result = await self._script(keys=[f"rl:{bucket}"], args=[time.time(), window, limit])
        return bool(result)

    async def usage(self, bucket: str, window: float) -> int:
        now = time.time()
        key = f"rl:{bucket}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, "-inf", now - window)
            pipe.zcard(key)
            _, count = await pipe.execute()
        return int(count)

    async def close(self) -> None:
        await self._redis.aclose()


def create_limiter(redis_url: str) -> RateLimiter:
    if redis_url:
        return RedisRateLimiter(redis_url)
    return InMemoryRateLimiter()
