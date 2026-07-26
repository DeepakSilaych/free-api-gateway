"""CRUD for ClientKey rows."""
from __future__ import annotations

import secrets as py_secrets
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...key_pool import mask
from ...models import ClientKey
from .deps import default_tenant_id, require_admin

router = APIRouter(prefix="/clients", dependencies=[Depends(require_admin)])


class ClientIn(BaseModel):
    name: str = Field(..., min_length=1)
    secret: str | None = None  # generated if omitted
    rpm: int = 300
    monthly_budget_usd: Decimal | None = None
    enabled: bool = True


class ClientPatch(BaseModel):
    name: str | None = None
    rpm: int | None = None
    monthly_budget_usd: Decimal | None = None
    enabled: bool | None = None


def _redact(c: ClientKey) -> dict:
    d = c.model_dump()
    d["secret_masked"] = mask(c.secret)
    d["secret"] = None
    return d


@router.get("")
async def list_clients(
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    q = select(ClientKey).where(ClientKey.tenant_id == tenant_id).order_by(ClientKey.name)
    return [_redact(c) for c in (await session.execute(q)).scalars().all()]


@router.post("", status_code=201)
async def create_client(
    body: ClientIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: str = Depends(default_tenant_id),
):
    secret = body.secret or f"gw_{py_secrets.token_urlsafe(32)}"
    c = ClientKey(
        tenant_id=tenant_id,
        name=body.name,
        secret=secret,
        rpm=body.rpm,
        monthly_budget_usd=body.monthly_budget_usd,
        enabled=body.enabled,
    )
    session.add(c)
    await session.commit()
    await session.refresh(c)
    return c  # includes the raw secret exactly once


@router.patch("/{client_id}")
async def update_client(client_id: str, body: ClientPatch, session: AsyncSession = Depends(get_session)):
    c = await session.get(ClientKey, client_id)
    if c is None:
        raise HTTPException(404, "Not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, v)
    await session.commit()
    await session.refresh(c)
    return _redact(c)


@router.delete("/{client_id}", status_code=204)
async def delete_client(client_id: str, session: AsyncSession = Depends(get_session)):
    c = await session.get(ClientKey, client_id)
    if c is None:
        return
    await session.delete(c)
    await session.commit()
