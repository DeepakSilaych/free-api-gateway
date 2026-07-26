"""Client rate-limit + monthly budget enforcement."""
from __future__ import annotations

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select

from ..models import UsageEvent
from ..ratelimit import MINUTE, RateLimiter
from ..routing.base import RequestContext
from .base import Middleware


class RateLimitMiddleware(Middleware):
    def __init__(self, limiter: RateLimiter):
        self._limiter = limiter

    async def before(self, ctx: RequestContext) -> None:
        ck = ctx.client_key
        if ck is None:
            return  # open gateway (no keys configured)

        # rpm
        bucket = f"client:{ck.id}:rpm"
        if not await self._limiter.try_acquire(bucket, ck.rpm, MINUTE):
            raise HTTPException(429, f"Client rate limit ({ck.rpm} rpm) exceeded")

        # monthly $ budget
        if ck.monthly_budget_usd is not None and ctx.session is not None:
            spent = await _month_spend(ctx, ck.id)
            if spent >= ck.monthly_budget_usd:
                raise HTTPException(402, f"Monthly budget exhausted ({spent:.2f} / {ck.monthly_budget_usd:.2f} USD)")


async def _month_spend(ctx: RequestContext, client_key_id: str) -> Decimal:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(UsageEvent.cost_usd), 0)).where(
        UsageEvent.client_key_id == client_key_id,
        UsageEvent.created_at >= start_of_month,
    )
    return Decimal(str((await ctx.session.execute(q)).scalar_one() or 0))
