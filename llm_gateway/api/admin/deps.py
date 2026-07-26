"""Admin auth: Bearer token from settings.GATEWAY_ADMIN_TOKEN."""
from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...bootstrap import DEFAULT_TENANT_NAME
from ...db import get_session
from ...models import Tenant
from ...settings import get_settings

security = HTTPBearer(auto_error=False)


def require_admin(creds: HTTPAuthorizationCredentials | None = Depends(security)) -> None:
    token = creds.credentials if creds else ""
    if token != get_settings().admin_token or get_settings().admin_token in ("", "change-me"):
        # Refuse when the default token is unchanged — better than a lax dev
        # default that ships to prod by accident.
        if get_settings().admin_token == "change-me":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "GATEWAY_ADMIN_TOKEN not configured on server")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid admin token")


async def default_tenant_id(session: AsyncSession = Depends(get_session)) -> str:
    q = select(Tenant).where(Tenant.name == DEFAULT_TENANT_NAME)
    t = (await session.execute(q)).scalar_one_or_none()
    if t is None:
        raise HTTPException(500, "default tenant missing — bootstrap not run")
    return t.id
