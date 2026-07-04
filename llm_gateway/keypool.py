"""Round-robin API key pools.

Each provider gets a KeyPool over its configured keys. Every key carries the
full per-key budget (rpm/rpd), so adding keys multiplies throughput. Keys that
hit an upstream 429/401 are benched for `cooldown_seconds`.

Rate-limit counters live in the shared RateLimiter backend (Redis when
configured), so rotation stays correct across workers. Cooldowns are
process-local: worst case another worker retries a benched key once and
re-benches it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .config import ProviderConfig
from .ratelimit import DAY, MINUTE, RateLimiter

COOLDOWN_STATUSES = {401, 403, 429}


@dataclass
class KeyLease:
    provider: str
    index: int
    api_key: str


def mask(key: str) -> str:
    return f"…{key[-4:]}" if len(key) > 4 else "…"


class KeyPool:
    def __init__(self, provider: str, cfg: ProviderConfig, limiter: RateLimiter):
        self._provider = provider
        self._keys = cfg.keys
        self._limits = cfg.limits
        self._cooldown_seconds = cfg.cooldown_seconds
        self._limiter = limiter
        self._cooldown_until: list[float] = [0.0] * len(cfg.keys)
        self._next = 0

    def _bucket(self, index: int, kind: str) -> str:
        return f"provider:{self._provider}:key{index}:{kind}"

    async def acquire(self) -> KeyLease | None:
        """Next key with available budget, round-robin. None if all are
        cooling down or rate-limited."""
        n = len(self._keys)
        if n == 0:
            return None
        start = self._next
        for offset in range(n):
            i = (start + offset) % n
            if time.monotonic() < self._cooldown_until[i]:
                continue
            # Check the day budget before the minute budget: a burned slot in
            # the large window costs less than one in the small window.
            if self._limits.rpd is not None:
                if not await self._limiter.try_acquire(self._bucket(i, "rpd"), self._limits.rpd, DAY):
                    continue
            if not await self._limiter.try_acquire(self._bucket(i, "rpm"), self._limits.rpm, MINUTE):
                continue
            self._next = (i + 1) % n
            return KeyLease(provider=self._provider, index=i, api_key=self._keys[i])
        return None

    def report_failure(self, index: int, status: int) -> None:
        if status in COOLDOWN_STATUSES:
            self._cooldown_until[index] = time.monotonic() + self._cooldown_seconds

    async def stats(self) -> list[dict]:
        now = time.monotonic()
        out = []
        for i, key in enumerate(self._keys):
            entry = {
                "key": mask(key),
                "rpm_used": await self._limiter.usage(self._bucket(i, "rpm"), MINUTE),
                "rpm_limit": self._limits.rpm,
                "cooldown_remaining": max(0.0, round(self._cooldown_until[i] - now, 1)),
            }
            if self._limits.rpd is not None:
                entry["rpd_used"] = await self._limiter.usage(self._bucket(i, "rpd"), DAY)
                entry["rpd_limit"] = self._limits.rpd
            out.append(entry)
        return out
