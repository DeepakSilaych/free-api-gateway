"""CRUD for Provider rows."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import Provider
from .deps import default_tenant_id, require_admin

router = APIRouter(prefix="/providers", dependencies=[Depends(require_admin)])


class ProviderIn(BaseModel):
    name: str = Field(..., min_length=1)
    adapter_type: str = Field(..., pattern="^(openai|anthropic|gemini|groq|ollama)$")
    base_url: str
    cooldown_seconds: float = 60.0
    fallback_provider_id: str | None = None
    enabled: bool = True
    config: dict[str, Any] = Field(default_factory=dict)


class ProviderPatch(BaseModel):
    name: str | None = None
    adapter_type: str | None = None
    base_url: str | None = None
    cooldown_seconds: float | None = None
    fallback_provider_id: str | None = None
    enabled: bool | None = None
    config: dict[str, Any] | None = None


@router.get("")
async def list_providers(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    q = select(Provider).where(Provider.tenant_id == tenant_id).order_by(Provider.name)
    return list((await session.execute(q)).scalars().all())


@router.post("", status_code=201)
async def create_provider(
    body: ProviderIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    exists = await session.execute(
        select(Provider).where(and_(Provider.tenant_id == tenant_id, Provider.name == body.name))
    )
    if exists.scalar_one_or_none() is not None:
        raise HTTPException(409, f"Provider '{body.name}' already exists")
    p = Provider(tenant_id=tenant_id, **body.model_dump())
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return p


@router.get("/{provider_id}")
async def get_provider(provider_id: str, session: AsyncSession = Depends(get_session)):
    p = await session.get(Provider, provider_id)
    if p is None:
        raise HTTPException(404, "Not found")
    return p


@router.patch("/{provider_id}")
async def update_provider(
    provider_id: str,
    body: ProviderPatch,
    session: AsyncSession = Depends(get_session),
):
    p = await session.get(Provider, provider_id)
    if p is None:
        raise HTTPException(404, "Not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    await session.commit()
    await session.refresh(p)
    return p


@router.delete("/{provider_id}", status_code=204)
async def delete_provider(provider_id: str, session: AsyncSession = Depends(get_session)):
    p = await session.get(Provider, provider_id)
    if p is None:
        return
    await session.delete(p)
    await session.commit()
