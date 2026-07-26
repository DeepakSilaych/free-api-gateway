"""Dispatch: for each candidate (highest priority first), try every key,
retry on 429/5xx, fall through on 401/403/429 (key benched). Non-retryable
4xx short-circuits with the upstream error surfaced to the client.
"""
from __future__ import annotations

import json
import logging
import time
from decimal import Decimal
from typing import Any, AsyncIterator

import httpx
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from .adapters import ProviderAdapter, get_adapter
from .key_pool import KeyPoolManager
from .models import LLMModel
from .routing.base import RequestContext
from sqlalchemy import and_, select

log = logging.getLogger("gateway.dispatch")
RETRYABLE = {429, 500, 502, 503, 504}


class Dispatcher:
    def __init__(self, client: httpx.AsyncClient, pool_manager: KeyPoolManager):
        self._client = client
        self._pools = pool_manager

    async def dispatch(self, ctx: RequestContext) -> dict | AsyncIterator[str]:
        assert ctx.normalized_request is not None
        assert ctx.session is not None

        last_error: HTTPException | None = None
        req = ctx.normalized_request

        for cand in ctx.candidates:
            adapter = get_adapter(cand.provider.adapter_type)
            pool = await self._pools.get(cand.provider.id, cand.provider.cooldown_seconds, ctx.session)
            # Try every key in this provider's pool before giving up on it.
            key_attempts = max(1, len(pool._keys))  # pool._keys is private-ish; fine for internal use
            for _ in range(key_attempts):
                lease = await pool.acquire()
                if lease is None:
                    break  # all keys cooling — try next candidate
                kwargs = adapter.translate_request(req, cand.provider.base_url, lease.api_key, cand.upstream_model)

                start = time.monotonic()
                try:
                    if req.stream:
                        result = await _do_stream(self._client, kwargs, adapter, cand.upstream_model)
                    else:
                        result = await _do_once(self._client, kwargs)
                except httpx.HTTPError as e:
                    log.warning("upstream connection error for provider=%s: %s", cand.provider.name, e)
                    ctx.error = f"{cand.provider.name}: {e}"
                    last_error = HTTPException(502, str(ctx.error))
                    continue

                if isinstance(result, HTTPException):
                    pool.report_failure(lease.key_id, result.status_code)
                    ctx.upstream_status = result.status_code
                    if result.status_code in RETRYABLE:
                        last_error = result
                        continue  # retry with next key
                    # Non-retryable client error — bubble immediately.
                    ctx.selected_candidate = cand
                    ctx.provider_key_id = lease.key_id
                    ctx.error = str(result.detail)
                    raise result

                # Success — record attribution + usage
                ctx.selected_candidate = cand
                ctx.provider_key_id = lease.key_id
                latency_ms = int((time.monotonic() - start) * 1000)
                if not req.stream:
                    parsed = adapter.parse_response(result)
                    ctx.tokens_in = parsed.usage.prompt_tokens
                    ctx.tokens_out = parsed.usage.completion_tokens
                    ctx.upstream_status = 200
                    ctx.cost_usd = float(await _price(ctx.session, cand.provider.id, cand.upstream_model, parsed.usage.prompt_tokens, parsed.usage.completion_tokens))
                    ctx.scratch["latency_ms"] = latency_ms
                    return adapter.serialize_native_response(parsed) if ctx.input_format != "openai" else adapter.serialize_native_response(parsed) if adapter.name != "openai" else result
                else:
                    ctx.upstream_status = 200
                    ctx.scratch["latency_ms_first_byte"] = latency_ms
                    # For streams, we can't compute cost until the stream drains.
                    return _wrap_stream(result, adapter, ctx, cand)

        raise last_error or HTTPException(
            503, "All configured providers and keys are exhausted or cooling — retry shortly"
        )


async def _do_once(client: httpx.AsyncClient, kwargs) -> dict | HTTPException:
    resp = await client.request(kwargs.method, kwargs.url, headers=kwargs.headers, json=kwargs.json)
    if resp.status_code >= 400:
        ct = resp.headers.get("content-type", "")
        detail: Any
        try:
            detail = resp.json() if "json" in ct else resp.text
        except Exception:
            detail = resp.text
        return HTTPException(resp.status_code, detail)
    return resp.json()


async def _do_stream(client: httpx.AsyncClient, kwargs, adapter: ProviderAdapter, model: str):
    """Returns either an HTTPException or an async iterator of raw SSE lines."""
    req = client.build_request(kwargs.method, kwargs.url, headers=kwargs.headers, json=kwargs.json)
    resp = await client.send(req, stream=True)
    if resp.status_code >= 400:
        body = await resp.aread()
        await resp.aclose()
        return HTTPException(resp.status_code, body.decode(errors="replace"))

    async def _lines() -> AsyncIterator[str]:
        try:
            async for line in resp.aiter_lines():
                if line:
                    yield line
        finally:
            await resp.aclose()

    return _lines()


def _wrap_stream(raw_lines_iter, adapter: ProviderAdapter, ctx: RequestContext, cand):
    """Yields OpenAI-style SSE lines to the client. Records usage in ctx as
    chunks arrive so UsageRecorder.after() has real numbers."""
    async def _out() -> AsyncIterator[str]:
        prompt_tokens = 0
        completion_tokens = 0
        try:
            async for chunk in adapter.stream_chunks(raw_lines_iter, cand.upstream_model):
                if chunk.usage:
                    prompt_tokens = chunk.usage.prompt_tokens or prompt_tokens
                    completion_tokens = chunk.usage.completion_tokens or completion_tokens
                # Re-serialise as OpenAI SSE (clients that started with our
                # native /v1/chat/completions expect this shape). If the
                # request came in via /v1/messages we should ideally
                # re-serialise as Anthropic SSE — noted as TODO.
                data = {
                    "id": chunk.id,
                    "object": "chat.completion.chunk",
                    "model": chunk.model or cand.upstream_model,
                    "choices": [{
                        "index": 0,
                        "delta": {"content": chunk.delta_content} if chunk.delta_content else {},
                        "finish_reason": chunk.finish_reason,
                    }],
                }
                yield f"data: {json.dumps(data)}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            ctx.tokens_in = prompt_tokens
            ctx.tokens_out = completion_tokens
            if ctx.session:
                ctx.cost_usd = float(await _price(ctx.session, cand.provider.id, cand.upstream_model, prompt_tokens, completion_tokens))

    return _out()


async def _price(session: AsyncSession, provider_id: str, upstream_model: str, tokens_in: int, tokens_out: int) -> Decimal:
    q = select(LLMModel).where(and_(LLMModel.provider_id == provider_id, LLMModel.name == upstream_model))
    m = (await session.execute(q)).scalar_one_or_none()
    if m is None:
        return Decimal("0")
    return (Decimal(tokens_in) * m.cost_input_per_1k + Decimal(tokens_out) * m.cost_output_per_1k) / Decimal("1000")
