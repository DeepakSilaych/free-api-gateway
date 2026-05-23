import httpx
from typing import AsyncIterator

from fastapi import HTTPException
from .config import PROVIDERS


async def forward_request(
    provider: str, payload: dict, stream: bool = False
) -> dict | AsyncIterator[str]:
    cfg = PROVIDERS[provider]
    url = f"{cfg['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }

    if stream:
        return _stream(url, headers, payload)

    async with httpx.AsyncClient(timeout=120.0) as client:
        resp = await client.post(url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=resp.status_code,
                detail=resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
            )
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
