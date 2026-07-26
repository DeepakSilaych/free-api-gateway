"""CRUD for ProviderKey rows."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...key_pool import mask
from ...models import Provider, ProviderKey
from .deps import require_admin

router = APIRouter(prefix="/providers/{provider_id}/keys", dependencies=[Depends(require_admin)])


class KeyIn(BaseModel):
    secret: str = Field(..., min_length=1)
    label: str = ""
    rpm: int = 30
    rpd: int | None = None
    tpm: int | None = None
    weight: int = 1
    enabled: bool = True


class KeyPatch(BaseModel):
    secret: str | None = None
    label: str | None = None
    rpm: int | None = None
    rpd: int | None = None
    tpm: int | None = None
    weight: int | None = None
    enabled: bool | None = None


def _redact(k: ProviderKey) -> dict:
    d = k.model_dump()
    d["secret_masked"] = mask(k.secret)
    d["secret"] = None  # never return the raw secret in lists
    return d


@router.get("")
async def list_keys(provider_id: str, session: AsyncSession = Depends(get_session)):
    q = select(ProviderKey).where(ProviderKey.provider_id == provider_id).order_by(ProviderKey.created_at)
    return [_redact(k) for k in (await session.execute(q)).scalars().all()]


@router.post("", status_code=201)
async def create_key(provider_id: str, body: KeyIn, session: AsyncSession = Depends(get_session)):
    p = await session.get(Provider, provider_id)
    if p is None:
        raise HTTPException(404, "Provider not found")
    k = ProviderKey(provider_id=provider_id, **body.model_dump())
    session.add(k)
    await session.commit()
    await session.refresh(k)
    # Return the secret ONCE on creation so the UI can display it.
    return k


@router.patch("/{key_id}")
async def update_key(
    provider_id: str,
    key_id: str,
    body: KeyPatch,
    session: AsyncSession = Depends(get_session),
):
    k = await session.get(ProviderKey, key_id)
    if k is None or k.provider_id != provider_id:
        raise HTTPException(404, "Not found")
    for kk, v in body.model_dump(exclude_unset=True).items():
        setattr(k, kk, v)
    await session.commit()
    await session.refresh(k)
    return _redact(k)


@router.delete("/{key_id}", status_code=204)
async def delete_key(provider_id: str, key_id: str, session: AsyncSession = Depends(get_session)):
    k = await session.get(ProviderKey, key_id)
    if k is None or k.provider_id != provider_id:
        return
    await session.delete(k)
    await session.commit()
