"""Read-only usage endpoints — daily rollups, per-client totals, per-model
breakdowns. UI uses these to render charts + tables."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import ClientKey, LLMModel, Provider, UsageEvent
from .deps import default_tenant_id, require_admin

router = APIRouter(prefix="/usage", dependencies=[Depends(require_admin)])


@router.get("/recent")
async def recent(
    limit: int = Query(50, le=500),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    q = (
        select(UsageEvent)
        .where(UsageEvent.tenant_id == tenant_id)
        .order_by(UsageEvent.created_at.desc())
        .limit(limit)
    )
    return list((await session.execute(q)).scalars().all())


@router.get("/daily")
async def daily(
    days: int = Query(30, le=90),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    day = func.date_trunc("day", UsageEvent.created_at)
    q = (
        select(
            day.label("day"),
            func.count().label("requests"),
            func.coalesce(func.sum(UsageEvent.tokens_in), 0).label("tokens_in"),
            func.coalesce(func.sum(UsageEvent.tokens_out), 0).label("tokens_out"),
            func.coalesce(func.sum(UsageEvent.cost_usd), 0).label("cost_usd"),
        )
        .where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= since)
        .group_by(day)
        .order_by(day)
    )
    rows = (await session.execute(q)).mappings().all()
    return [dict(r) for r in rows]


@router.get("/by_client")
async def by_client(
    days: int = Query(30, le=365),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = (
        select(
            ClientKey.id,
            ClientKey.name,
            func.count(UsageEvent.id).label("requests"),
            func.coalesce(func.sum(UsageEvent.tokens_in + UsageEvent.tokens_out), 0).label("tokens"),
            func.coalesce(func.sum(UsageEvent.cost_usd), 0).label("cost_usd"),
        )
        .join(UsageEvent, UsageEvent.client_key_id == ClientKey.id, isouter=True)
        .where(ClientKey.tenant_id == tenant_id)
        .group_by(ClientKey.id, ClientKey.name)
        .order_by(func.count(UsageEvent.id).desc())
    )
    return [dict(r) for r in (await session.execute(q)).mappings().all()]


@router.get("/by_model")
async def by_model(
    days: int = Query(30, le=365),
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    q = (
        select(
            UsageEvent.upstream_model.label("model"),
            Provider.name.label("provider"),
            func.count().label("requests"),
            func.coalesce(func.sum(UsageEvent.tokens_in + UsageEvent.tokens_out), 0).label("tokens"),
            func.coalesce(func.sum(UsageEvent.cost_usd), 0).label("cost_usd"),
        )
        .join(Provider, Provider.id == UsageEvent.provider_id, isouter=True)
        .where(UsageEvent.tenant_id == tenant_id, UsageEvent.created_at >= since)
        .group_by(UsageEvent.upstream_model, Provider.name)
        .order_by(func.count().desc())
    )
    return [dict(r) for r in (await session.execute(q)).mappings().all()]
