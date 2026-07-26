"""RoutingMiddleware — runs the RouterChain and short-circuits with 400 if
no candidate provider can serve the requested model."""
from __future__ import annotations

from fastapi import HTTPException

from ..routing import RouterChain
from ..routing.base import RequestContext
from .base import Middleware


class RoutingMiddleware(Middleware):
    def __init__(self, chain: RouterChain):
        self._chain = chain

    async def before(self, ctx: RequestContext) -> None:
        await self._chain.run(ctx)
        if not ctx.candidates:
            model = ctx.normalized_request.model if ctx.normalized_request else "<unknown>"
            raise HTTPException(400, f"No provider configured for model '{model}'")
