"""OpenAI Chat Completions adapter — the normalized shape IS OpenAI's shape,
so upstream translation is essentially a pass-through."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

from .base import (
    Capability,
    HttpKwargs,
    NormalizedChunk,
    NormalizedRequest,
    NormalizedResponse,
    ProviderAdapter,
    Usage,
)


class OpenAIAdapter(ProviderAdapter):
    name = "openai"
    capabilities = {Capability.CHAT, Capability.STREAMING, Capability.TOOLS, Capability.VISION}
    accepts_input_formats = ("openai",)

    def translate_request(
        self,
        req: NormalizedRequest,
        base_url: str,
        api_key: str,
        upstream_model: str,
    ) -> HttpKwargs:
        payload: dict[str, Any] = {
            "model": upstream_model,
            "messages": [
                {k: v for k, v in {
                    "role": m.role,
                    "content": m.content,
                    "name": m.name,
                    "tool_calls": m.tool_calls,
                    "tool_call_id": m.tool_call_id,
                }.items() if v is not None}
                for m in req.messages
            ],
        }
        for field in ("stream", "temperature", "max_tokens", "top_p",
                      "tools", "tool_choice", "response_format", "stop",
                      "n", "user"):
            v = getattr(req, field)
            if v is not None and v is not False:
                payload[field] = v
        # passthrough of unknown fields (e.g. seed, logit_bias, etc)
        for k, v in req.extra.items():
            payload.setdefault(k, v)
        return HttpKwargs(
            method="POST",
            url=f"{base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )

    def parse_response(self, raw: dict[str, Any]) -> NormalizedResponse:
        choice = (raw.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        usage_raw = raw.get("usage") or {}
        return NormalizedResponse(
            id=raw.get("id", ""),
            model=raw.get("model", ""),
            content=message.get("content") or "",
            tool_calls=message.get("tool_calls"),
            finish_reason=choice.get("finish_reason"),
            usage=Usage(
                prompt_tokens=usage_raw.get("prompt_tokens", 0),
                completion_tokens=usage_raw.get("completion_tokens", 0),
                total_tokens=usage_raw.get("total_tokens", 0),
            ),
            raw=raw,
        )

    async def stream_chunks(
        self, raw_lines: AsyncIterator[str], model: str
    ) -> AsyncIterator[NormalizedChunk]:
        async for line in raw_lines:
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            choice = (obj.get("choices") or [{}])[0]
            delta = choice.get("delta") or {}
            usage_raw = obj.get("usage") or {}
            yield NormalizedChunk(
                id=obj.get("id", ""),
                model=obj.get("model", model),
                delta_content=delta.get("content") or "",
                delta_tool_calls=delta.get("tool_calls"),
                finish_reason=choice.get("finish_reason"),
                usage=Usage(
                    prompt_tokens=usage_raw.get("prompt_tokens", 0),
                    completion_tokens=usage_raw.get("completion_tokens", 0),
                    total_tokens=usage_raw.get("total_tokens", 0),
                ) if usage_raw else None,
                raw=obj,
            )
