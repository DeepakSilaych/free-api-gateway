"""Middleware base class."""
from __future__ import annotations

from ..routing.base import RequestContext


class Middleware:
    """Override before() and/or after()."""

    async def before(self, ctx: RequestContext) -> None:
        """Runs before dispatch. Raise HTTPException to short-circuit."""
        return None

    async def after(self, ctx: RequestContext) -> None:
        """Runs after dispatch (success or failure). Best-effort — exceptions
        are logged and swallowed by the pipeline."""
        return None
