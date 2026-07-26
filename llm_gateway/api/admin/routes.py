"""CRUD for Route rows."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import Route
from .deps import default_tenant_id, require_admin

router = APIRouter(prefix="/routes", dependencies=[Depends(require_admin)])


class RouteIn(BaseModel):
    match_type: str = Field(default="exact", pattern="^(exact|prefix|regex)$")
    pattern: str = Field(..., min_length=1)
    target_provider_id: str
    target_model: str | None = None
    priority: int = 100
    enabled: bool = True
    conditions: dict[str, Any] = Field(default_factory=dict)


class RoutePatch(BaseModel):
    match_type: str | None = None
    pattern: str | None = None
    target_provider_id: str | None = None
    target_model: str | None = None
    priority: int | None = None
    enabled: bool | None = None
    conditions: dict[str, Any] | None = None


@router.get("")
async def list_routes(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    q = select(Route).where(Route.tenant_id == tenant_id).order_by(Route.priority.desc())
    return list((await session.execute(q)).scalars().all())


@router.post("", status_code=201)
async def create_route(
    body: RouteIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    r = Route(tenant_id=tenant_id, **body.model_dump())
    session.add(r)
    await session.commit()
    await session.refresh(r)
    return r


@router.patch("/{route_id}")
async def update_route(route_id: str, body: RoutePatch, session: AsyncSession = Depends(get_session)):
    r = await session.get(Route, route_id)
    if r is None:
        raise HTTPException(404, "Not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(r, k, v)
    await session.commit()
    await session.refresh(r)
    return r


@router.delete("/{route_id}", status_code=204)
async def delete_route(route_id: str, session: AsyncSession = Depends(get_session)):
    r = await session.get(Route, route_id)
    if r is None:
        return
    await session.delete(r)
    await session.commit()
