"""FallbackRouter — walks Provider.fallback_provider_id for each existing
candidate and appends the chain at descending priorities."""
from __future__ import annotations

from ..models import Provider
from .base import Candidate, RequestContext, Router


class FallbackRouter(Router):
    async def route(self, ctx: RequestContext) -> None:
        if not ctx.session or not ctx.candidates:
            return
        seen_provider_ids = {c.provider.id for c in ctx.candidates}
        new_candidates: list[Candidate] = []
        for c in list(ctx.candidates):
            current = c.provider
            hop = 1
            while current.fallback_provider_id and current.fallback_provider_id not in seen_provider_ids:
                fb = await ctx.session.get(Provider, current.fallback_provider_id)
                if not fb or not fb.enabled:
                    break
                seen_provider_ids.add(fb.id)
                # Fallback provider serves its own default model — the client's
                # model name likely doesn't exist there. Reuse the requested
                # model name; the fallback's own routes/models table decides
                # what upstream_model to send. If unknown at upstream, that's
                # a legitimate 400 from the fallback.
                upstream = c.upstream_model
                new_candidates.append(Candidate(
                    provider=fb,
                    upstream_model=upstream,
                    priority=max(0, c.priority - 100 * hop),
                    source=f"fallback:{c.source}",
                ))
                current = fb
                hop += 1
        ctx.candidates.extend(new_candidates)
