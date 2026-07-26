"""RouterChain — runs routers in order, then sorts candidates by priority
and deduplicates by provider_id (keeping highest-priority entry)."""
from __future__ import annotations

from .base import Candidate, RequestContext, Router


class RouterChain:
    def __init__(self, routers: list[Router]):
        self.routers = routers

    async def run(self, ctx: RequestContext) -> list[Candidate]:
        for r in self.routers:
            await r.route(ctx)
        # Sort by priority desc, dedupe by (provider_id, upstream_model).
        seen: set[tuple[str, str]] = set()
        deduped: list[Candidate] = []
        for c in sorted(ctx.candidates, key=lambda x: x.priority, reverse=True):
            k = (c.provider.id, c.upstream_model)
            if k in seen:
                continue
            seen.add(k)
            deduped.append(c)
        ctx.candidates = deduped
        return deduped
