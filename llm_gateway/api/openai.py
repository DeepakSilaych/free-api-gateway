"""OpenAI-compatible surface: /v1/chat/completions, /v1/models."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..adapters import get_adapter
from ..db import get_session
from ..middleware import Pipeline
from ..models import LLMModel, Provider
from ..routing.base import RequestContext
from .deps import build_ctx, get_dispatcher, get_pipeline

router = APIRouter()


@router.post("/v1/chat/completions")
async def chat_completions(
    request: Request,
    ctx: RequestContext = Depends(build_ctx),
    pipeline: Pipeline = Depends(get_pipeline),
    dispatcher = Depends(get_dispatcher),
):
    body = await request.json()
    ctx.input_format = "openai"
    ctx.normalized_request = get_adapter("openai").parse_native_input(body)

    try:
        await pipeline.run_before(ctx)
        result = await dispatcher.dispatch(ctx)
    finally:
        # If we're streaming, run_after fires when the stream completes
        # (StreamingResponse handles cleanup). For non-streaming, run now.
        pass

    if ctx.normalized_request.stream:
        return StreamingResponse(
            _wrap_after(result, ctx, pipeline),
            media_type="text/event-stream",
        )
    await pipeline.run_after(ctx)
    return JSONResponse(result)


async def _wrap_after(gen, ctx: RequestContext, pipeline: Pipeline):
    try:
        async for line in gen:
            yield line
    finally:
        await pipeline.run_after(ctx)


@router.get("/v1/models")
async def list_models(session: AsyncSession = Depends(get_session)):
    q = select(LLMModel, Provider).join(Provider, LLMModel.provider_id == Provider.id).where(
        LLMModel.enabled == True, Provider.enabled == True,  # noqa: E712
    )
    rows = (await session.execute(q)).all()
    data = [
        {
            "id": m.name,
            "object": "model",
            "owned_by": p.name,
            "context_window": m.context_window,
        }
        for m, p in rows
    ]
    return {"object": "list", "data": data}
