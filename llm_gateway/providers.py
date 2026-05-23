import httpx
from typing import AsyncIterator

from fastapi import HTTPException
from .registry import Provider


async def forward_request(
    provider: Provider, payload: dict, stream: bool = False
) -> dict | AsyncIterator[str]:
    url = f"{provider.base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {provider.api_key}",
        "Content-Type": "application/json",
    }

    if stream:
        return _stream(url, headers, payload)

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code >= 400:
            ct = resp.headers.get("content-type", "")
            detail = resp.json() if "json" in ct else resp.text
            raise HTTPException(status_code=resp.status_code, detail=detail)
        return resp.json()


async def _stream(
    url: str, headers: dict, payload: dict
) -> AsyncIterator[str]:
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", url, json=payload, headers=headers) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                raise HTTPException(status_code=resp.status_code, detail=body.decode())
            async for line in resp.aiter_lines():
                if line:
                    yield line
