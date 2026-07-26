"""RegexRouter — Route rows with match_type='regex'. Compiled with caching."""
from __future__ import annotations

import re
from functools import lru_cache

from sqlalchemy import and_, select

from ..models import Provider, Route
from .base import Candidate, RequestContext, Router


@lru_cache(maxsize=256)
def _compile(pattern: str) -> re.Pattern[str] | None:
    try:
        return re.compile(pattern)
    except re.error:
        return None


class RegexRouter(Router):
    async def route(self, ctx: RequestContext) -> None:
        if not ctx.normalized_request or not ctx.session:
            return
        model = ctx.normalized_request.model
        q = (
            select(Route)
            .where(and_(
                Route.tenant_id == ctx.tenant_id,
                Route.match_type == "regex",
                Route.enabled == True,  # noqa: E712
            ))
            .order_by(Route.priority.desc())
        )
        for r in (await ctx.session.execute(q)).scalars().all():
            rx = _compile(r.pattern)
            if not rx or not rx.search(model):
                continue
            provider = await ctx.session.get(Provider, r.target_provider_id)
            if not provider or not provider.enabled:
                continue
            ctx.candidates.append(Candidate(
                provider=provider,
                upstream_model=r.target_model or model,
                priority=r.priority,
                source="regex",
            ))
