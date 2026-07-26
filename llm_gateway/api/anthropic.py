"""Anthropic-compatible surface: /v1/messages.

Accepts native Anthropic input; dispatch may route to any provider.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..adapters import get_adapter
from ..middleware import Pipeline
from ..routing.base import RequestContext
from .deps import build_ctx, get_dispatcher, get_pipeline
from .openai import _wrap_after

router = APIRouter()


@router.post("/v1/messages")
async def messages(
    request: Request,
    ctx: RequestContext = Depends(build_ctx),
    pipeline: Pipeline = Depends(get_pipeline),
    dispatcher = Depends(get_dispatcher),
):
    body = await request.json()
    ctx.input_format = "anthropic"
    ctx.normalized_request = get_adapter("anthropic").parse_native_input(body)

    await pipeline.run_before(ctx)
    result = await dispatcher.dispatch(ctx)

    if ctx.normalized_request.stream:
        return StreamingResponse(_wrap_after(result, ctx, pipeline), media_type="text/event-stream")

    await pipeline.run_after(ctx)
    return JSONResponse(result)
