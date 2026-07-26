"""DB-backed KeyPool.

Loads ProviderKey rows for a provider, applies per-key rpm/rpd/tpm limits,
supports weighted round-robin, and benches keys on 401/403/429.

Rate-limit counters live in the shared RateLimiter (Redis if configured),
so throughput is correct across workers. Cooldowns are process-local; worst
case another worker re-benches once.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import ProviderKey
from .ratelimit import DAY, MINUTE, RateLimiter

COOLDOWN_STATUSES = {401, 403, 429}


@dataclass
class KeyLease:
    provider_id: str
    key_id: str
    api_key: str
    label: str


def mask(secret: str) -> str:
    return f"…{secret[-4:]}" if len(secret) > 4 else "…"


class KeyPool:
    """One pool per provider. Reloads keys from DB on demand."""

    def __init__(self, provider_id: str, cooldown_seconds: float, limiter: RateLimiter):
        self.provider_id = provider_id
        self.cooldown_seconds = cooldown_seconds
        self._limiter = limiter
        self._keys: list[ProviderKey] = []
        self._cooldown_until: dict[str, float] = {}
        self._next = 0

    async def refresh(self, session: AsyncSession) -> None:
        q = (
            select(ProviderKey)
            .where(and_(
                ProviderKey.provider_id == self.provider_id,
                ProviderKey.enabled == True,  # noqa: E712
            ))
            .order_by(ProviderKey.created_at)
        )
        self._keys = list((await session.execute(q)).scalars().all())

    def _bucket(self, key_id: str, kind: str) -> str:
        return f"provider:{self.provider_id}:key:{key_id}:{kind}"

    async def acquire(self) -> KeyLease | None:
        """Weighted round-robin over live keys. Returns None if all are
        cooling down or over budget."""
        # Expand by weight so a weight-3 key gets 3× visits per rotation.
        expanded: list[ProviderKey] = []
        for k in self._keys:
            expanded.extend([k] * max(1, k.weight))
        n = len(expanded)
        if n == 0:
            return None
        start = self._next
        now = time.monotonic()
        for offset in range(n):
            i = (start + offset) % n
            k = expanded[i]
            if now < self._cooldown_until.get(k.id, 0.0):
                continue
            # Check the coarse-grained budget first — a burned day slot costs
            # more than a burned minute slot.
            if k.rpd is not None:
                if not await self._limiter.try_acquire(self._bucket(k.id, "rpd"), k.rpd, DAY):
                    continue
            if not await self._limiter.try_acquire(self._bucket(k.id, "rpm"), k.rpm, MINUTE):
                continue
            self._next = (i + 1) % n
            return KeyLease(
                provider_id=self.provider_id,
                key_id=k.id,
                api_key=k.secret,
                label=k.label or mask(k.secret),
            )
        return None

    def report_failure(self, key_id: str, status: int) -> None:
        if status in COOLDOWN_STATUSES:
            self._cooldown_until[key_id] = time.monotonic() + self.cooldown_seconds

    async def stats(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        out: list[dict[str, Any]] = []
        for k in self._keys:
            entry: dict[str, Any] = {
                "key_id": k.id,
                "label": k.label or mask(k.secret),
                "masked": mask(k.secret),
                "rpm_limit": k.rpm,
                "rpm_used": await self._limiter.usage(self._bucket(k.id, "rpm"), MINUTE),
                "cooldown_remaining": max(0.0, round(self._cooldown_until.get(k.id, 0.0) - now, 1)),
                "weight": k.weight,
            }
            if k.rpd is not None:
                entry["rpd_limit"] = k.rpd
                entry["rpd_used"] = await self._limiter.usage(self._bucket(k.id, "rpd"), DAY)
            out.append(entry)
        return out


class KeyPoolManager:
    """Caches KeyPools per provider_id, coordinates refresh."""

    def __init__(self, limiter: RateLimiter):
        self._limiter = limiter
        self._pools: dict[str, KeyPool] = {}

    async def get(self, provider_id: str, cooldown_seconds: float, session: AsyncSession) -> KeyPool:
        pool = self._pools.get(provider_id)
        if pool is None:
            pool = KeyPool(provider_id, cooldown_seconds, self._limiter)
            self._pools[provider_id] = pool
        else:
            pool.cooldown_seconds = cooldown_seconds
        # Refresh on every acquire is cheap (one indexed query) and
        # guarantees UI-added keys are picked up without a reload dance.
        await pool.refresh(session)
        return pool

    def invalidate(self, provider_id: str | None = None) -> None:
        if provider_id is None:
            self._pools.clear()
        else:
            self._pools.pop(provider_id, None)
