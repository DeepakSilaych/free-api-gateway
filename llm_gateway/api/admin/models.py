"""CRUD for LLMModel rows (per-provider model definitions + pricing)."""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db import get_session
from ...models import LLMModel, Provider
from .deps import require_admin

router = APIRouter(prefix="/providers/{provider_id}/models", dependencies=[Depends(require_admin)])


class ModelIn(BaseModel):
    name: str = Field(..., min_length=1)
    display_name: str = ""
    context_window: int | None = None
    cost_input_per_1k: Decimal = Decimal("0")
    cost_output_per_1k: Decimal = Decimal("0")
    supports_streaming: bool = True
    supports_tools: bool = False
    supports_vision: bool = False
    enabled: bool = True


class ModelPatch(BaseModel):
    name: str | None = None
    display_name: str | None = None
    context_window: int | None = None
    cost_input_per_1k: Decimal | None = None
    cost_output_per_1k: Decimal | None = None
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    supports_vision: bool | None = None
    enabled: bool | None = None


@router.get("")
async def list_models(provider_id: str, session: AsyncSession = Depends(get_session)):
    q = select(LLMModel).where(LLMModel.provider_id == provider_id).order_by(LLMModel.name)
    return list((await session.execute(q)).scalars().all())


@router.post("", status_code=201)
async def create_model(provider_id: str, body: ModelIn, session: AsyncSession = Depends(get_session)):
    if await session.get(Provider, provider_id) is None:
        raise HTTPException(404, "Provider not found")
    m = LLMModel(provider_id=provider_id, **body.model_dump())
    session.add(m)
    await session.commit()
    await session.refresh(m)
    return m


@router.patch("/{model_id}")
async def update_model(provider_id: str, model_id: str, body: ModelPatch, session: AsyncSession = Depends(get_session)):
    m = await session.get(LLMModel, model_id)
    if m is None or m.provider_id != provider_id:
        raise HTTPException(404, "Not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    await session.commit()
    await session.refresh(m)
    return m


@router.delete("/{model_id}", status_code=204)
async def delete_model(provider_id: str, model_id: str, session: AsyncSession = Depends(get_session)):
    m = await session.get(LLMModel, model_id)
    if m is None or m.provider_id != provider_id:
        return
    await session.delete(m)
    await session.commit()
