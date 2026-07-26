"""AuthMiddleware — resolves ctx.client_key from the bearer token, unless
no client_keys are configured (open gateway for dev)."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select

from ..models import ClientKey
from ..routing.base import RequestContext
from .base import Middleware


class AuthMiddleware(Middleware):
    async def before(self, ctx: RequestContext) -> None:
        if not ctx.session:
            raise RuntimeError("AuthMiddleware requires ctx.session")
        token = ctx.scratch.get("bearer")
        if not token:
            raise HTTPException(401, "Missing Authorization: Bearer <token>")

        q = select(ClientKey).where(ClientKey.secret == token, ClientKey.enabled == True)  # noqa: E712
        ck = (await ctx.session.execute(q)).scalar_one_or_none()

        if ck is None:
            # If NO client keys exist at all, allow open access (dev mode).
            count = await ctx.session.execute(select(ClientKey).limit(1))
            if count.first() is None:
                ctx.client_key = None
                return
            raise HTTPException(401, "Invalid API key")

        ctx.client_key = ck
        ctx.tenant_id = ck.tenant_id
