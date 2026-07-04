"""Request dispatch: round-robin across keys, retry on upstream failure,
fall back across providers.

Order of attempts for a request resolved to provider P:
  1. every key in P's pool (rate-limited/cooling keys skipped),
  2. P's `fallback` provider, and its fallback, until the chain ends.

Upstream 429/5xx retries the next key; 429/401/403 also benches the key.
Other 4xx (bad request, context too long) are the caller's fault and are
returned immediately — retrying wouldn't change the answer.
"""

from __future__ import annotations

import json
import time
from typing import AsyncIterator

import httpx
from fastapi import HTTPException

from .keypool import KeyLease
from .metrics import Metrics
from .registry import Registry

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _headers(lease: KeyLease) -> dict:
    return {"Authorization": f"Bearer {lease.api_key}", "Content-Type": "application/json"}


async def dispatch(
    registry: Registry,
    metrics: Metrics,
    client: httpx.AsyncClient,
    provider_name: str,
    model: str,
    payload: dict,
    stream: bool,
):
    """Returns a response dict, or an async line iterator when stream=True."""
    last_error: HTTPException | None = None

    chain = registry.fallback_chain(provider_name)
    for hop, pname in enumerate(chain):
        if hop > 0:
            metrics.record_fallback(chain[hop - 1])
        pool = registry.pools[pname]
        cfg = registry.providers[pname]
        url = f"{cfg.base_url}/chat/completions"
        payload = {**payload, "model": model if hop == 0 else _map_model(registry, pname, model)}

        for _ in range(len(cfg.keys)):
            lease = await pool.acquire()
            if lease is None:
                metrics.record_rate_limited(pname)
                break  # all keys limited/cooling — try the fallback provider

            start = time.monotonic()
            try:
                if stream:
                    result = await _try_stream(client, url, lease, payload, metrics, start)
                else:
                    result = await _try_once(client, url, lease, payload, metrics, start)
            except httpx.HTTPError as e:
                metrics.record(pname, payload["model"], time.monotonic() - start, error=True)
                last_error = HTTPException(502, f"{pname}: upstream connection error: {e}")
                continue

            if isinstance(result, HTTPException):
                pool.report_failure(lease.index, result.status_code)
                if result.status_code in RETRYABLE_STATUSES:
                    last_error = result
                    continue  # next key
                raise result  # non-retryable client error — return as-is
            return result

    raise last_error or HTTPException(
        429, f"All keys exhausted for '{provider_name}' and its fallbacks — retry later"
    )


def _map_model(registry: Registry, provider: str, model: str) -> str:
    """When falling back to another provider, its first model is the substitute
    unless the requested model exists there too."""
    models = registry.providers[provider].models
    return model if model in models else (models[0] if models else model)


async def _try_once(
    client: httpx.AsyncClient,
    url: str,
    lease: KeyLease,
    payload: dict,
    metrics: Metrics,
    start: float,
) -> dict | HTTPException:
    resp = await client.post(url, json=payload, headers=_headers(lease))
    latency = time.monotonic() - start
    if resp.status_code >= 400:
        metrics.record(lease.provider, payload["model"], latency, error=True)
        ct = resp.headers.get("content-type", "")
        detail = resp.json() if "json" in ct else resp.text
        return HTTPException(resp.status_code, detail)
    data = resp.json()
    metrics.record(lease.provider, payload["model"], latency, usage=data.get("usage"))
    return data


async def _try_stream(
    client: httpx.AsyncClient,
    url: str,
    lease: KeyLease,
    payload: dict,
    metrics: Metrics,
    start: float,
) -> AsyncIterator[str] | HTTPException:
    req = client.build_request("POST", url, json=payload, headers=_headers(lease))
    resp = await client.send(req, stream=True)
    if resp.status_code >= 400:
        body = await resp.aread()
        await resp.aclose()
        metrics.record(lease.provider, payload["model"], time.monotonic() - start, error=True)
        return HTTPException(resp.status_code, body.decode(errors="replace"))

    async def _lines() -> AsyncIterator[str]:
        usage = None
        try:
            async for line in resp.aiter_lines():
                if line:
                    if '"usage"' in line and line.startswith("data:"):
                        try:
                            usage = json.loads(line[5:]).get("usage") or usage
                        except json.JSONDecodeError:
                            pass
                    yield line
        finally:
            await resp.aclose()
            metrics.record(lease.provider, payload["model"], time.monotonic() - start, usage=usage)

    return _lines()
