"""Gemini-compatible surface: /v1beta/models/{model}:generateContent."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..adapters import get_adapter
from ..middleware import Pipeline
from ..routing.base import RequestContext
from .deps import build_ctx, get_dispatcher, get_pipeline
from .openai import _wrap_after

router = APIRouter()


@router.post("/v1beta/models/{model_action}")
async def generate_content(
    model_action: str,
    request: Request,
    ctx: RequestContext = Depends(build_ctx),
    pipeline: Pipeline = Depends(get_pipeline),
    dispatcher = Depends(get_dispatcher),
):
    # model_action looks like "gemini-2.5-flash:generateContent"
    if ":" in model_action:
        model, _action = model_action.split(":", 1)
    else:
        model, _action = model_action, "generateContent"
    body = await request.json()
    body.setdefault("model", model)
    body.setdefault("stream", _action.startswith("streamGenerateContent"))
    ctx.input_format = "gemini"
    ctx.normalized_request = get_adapter("gemini").parse_native_input(body)

    await pipeline.run_before(ctx)
    result = await dispatcher.dispatch(ctx)

    if ctx.normalized_request.stream:
        return StreamingResponse(_wrap_after(result, ctx, pipeline), media_type="text/event-stream")

    await pipeline.run_after(ctx)
    return JSONResponse(result)
