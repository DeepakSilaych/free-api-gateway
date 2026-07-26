"""Pipeline — runs before() in order, then dispatch (external), then after()
in reverse order."""
from __future__ import annotations

import logging

from ..routing.base import RequestContext
from .base import Middleware

log = logging.getLogger("gateway.pipeline")


class Pipeline:
    def __init__(self, middlewares: list[Middleware]):
        self.middlewares = middlewares

    async def run_before(self, ctx: RequestContext) -> None:
        for m in self.middlewares:
            await m.before(ctx)

    async def run_after(self, ctx: RequestContext) -> None:
        # Reverse order so wrapping semantics are preserved.
        for m in reversed(self.middlewares):
            try:
                await m.after(ctx)
            except Exception:
                log.exception("after() middleware %s failed", type(m).__name__)
