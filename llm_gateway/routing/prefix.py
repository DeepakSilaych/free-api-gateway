"""PrefixRouter — recognises "provider/model" input like "groq/llama-3.3-70b"
without needing an explicit Route row. Also handles match_type='prefix'
routes if defined."""
from __future__ import annotations

from sqlalchemy import and_, select

from ..models import Provider, Route
from .base import Candidate, RequestContext, Router


class PrefixRouter(Router):
    async def route(self, ctx: RequestContext) -> None:
        if not ctx.normalized_request or not ctx.session:
            return
        model = ctx.normalized_request.model

        # 1. explicit "provider/model" prefix
        if "/" in model:
            pname, mname = model.split("/", 1)
            q = select(Provider).where(and_(
                Provider.tenant_id == ctx.tenant_id,
                Provider.name == pname,
                Provider.enabled == True,  # noqa: E712
            ))
            p = (await ctx.session.execute(q)).scalar_one_or_none()
            if p:
                ctx.candidates.append(Candidate(
                    provider=p, upstream_model=mname, priority=200, source="prefix",
                ))

        # 2. DB-configured prefix routes
        q = (
            select(Route)
            .where(and_(
                Route.tenant_id == ctx.tenant_id,
                Route.match_type == "prefix",
                Route.enabled == True,  # noqa: E712
            ))
            .order_by(Route.priority.desc())
        )
        for r in (await ctx.session.execute(q)).scalars().all():
            if not model.startswith(r.pattern):
                continue
            provider = await ctx.session.get(Provider, r.target_provider_id)
            if not provider or not provider.enabled:
                continue
            ctx.candidates.append(Candidate(
                provider=provider,
                upstream_model=r.target_model or model,
                priority=r.priority,
                source="prefix",
            ))
