"""Live per-key stats — pool state, cooldowns, current rpm/rpd usage."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import Provider
from .deps import default_tenant_id, require_admin

router = APIRouter(prefix="/live", dependencies=[Depends(require_admin)])


@router.get("/pools")
async def pool_stats(
    request: Request,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    pool_mgr = request.app.state.gateway.pool_manager
    out = []
    providers = (await session.execute(
        select(Provider).where(Provider.tenant_id == tenant_id).order_by(Provider.name)
    )).scalars().all()
    for p in providers:
        pool = await pool_mgr.get(p.id, p.cooldown_seconds, session)
        out.append({
            "provider_id": p.id,
            "provider_name": p.name,
            "adapter_type": p.adapter_type,
            "enabled": p.enabled,
            "keys": await pool.stats(),
        })
    return out
