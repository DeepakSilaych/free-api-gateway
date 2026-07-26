"""FastAPI dependencies shared across proxy endpoints."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..middleware import Pipeline
from ..routing.base import RequestContext

security = HTTPBearer(auto_error=False)


def get_state(request: Request):
    return request.app.state.gateway


def get_pipeline(request: Request) -> Pipeline:
    return request.app.state.gateway.pipeline


def get_dispatcher(request: Request):
    return request.app.state.gateway.dispatcher


async def build_ctx(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(security),
    session: AsyncSession = Depends(get_session),
) -> RequestContext:
    ctx = RequestContext(session=session)
    ctx.scratch["bearer"] = creds.credentials if creds else ""
    ctx.scratch["path"] = request.url.path
    return ctx
