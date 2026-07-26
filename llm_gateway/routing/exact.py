"""ExactRouter — match_type='exact' Route rows whose pattern equals the
requested model name."""
from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import selectinload

from ..models import Provider, Route
from .base import Candidate, RequestContext, Router


class ExactRouter(Router):
    async def route(self, ctx: RequestContext) -> None:
        if not ctx.normalized_request or not ctx.session:
            return
        model = ctx.normalized_request.model
        q = (
            select(Route)
            .where(and_(
                Route.tenant_id == ctx.tenant_id,
                Route.match_type == "exact",
                Route.enabled == True,  # noqa: E712
                Route.pattern == model,
            ))
            .order_by(Route.priority.desc())
        )
        rows = (await ctx.session.execute(q)).scalars().all()
        for r in rows:
            provider = await ctx.session.get(Provider, r.target_provider_id)
            if not provider or not provider.enabled:
                continue
            ctx.candidates.append(Candidate(
                provider=provider,
                upstream_model=r.target_model or model,
                priority=r.priority,
                source="exact",
            ))
