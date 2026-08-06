"""Google Gemini generateContent adapter.

Two flavours are common:
  1. Native REST:  POST /v1beta/models/{model}:generateContent?key=API_KEY
     — used when base_url = https://generativelanguage.googleapis.com
  2. OpenAI-compat: POST /chat/completions
     — used when base_url ends with /v1beta/openai (Google's compat shim)

We detect by base_url and pick the right shape.

Accepts both:
  - OpenAI-shape input
  - Native generateContent input (contents/[{role, parts}])
"""
from __future__ import annotations

import json
import uuid
from typing import Any, AsyncIterator

from .base import (
    Capability,
    HttpKwargs,
    Message,
    NormalizedChunk,
    NormalizedRequest,
    NormalizedResponse,
    ProviderAdapter,
    Usage,
)
from .openai import OpenAIAdapter


class GeminiAdapter(ProviderAdapter):
    name = "gemini"
    capabilities = {Capability.CHAT, Capability.STREAMING, Capability.TOOLS, Capability.VISION}
    accepts_input_formats = ("openai", "gemini")

    def translate_request(
        self,
        req: NormalizedRequest,
        base_url: str,
        api_key: str,
        upstream_model: str,
    ) -> HttpKwargs:
        if _is_openai_compat(base_url):
            # Delegate to the OpenAI adapter for the wire format.
            return OpenAIAdapter().translate_request(req, base_url, api_key, upstream_model)

        # Native generateContent
        contents = []
        for m in req.non_system_messages():
            role = "user" if m.role in ("user", "system", "tool") else "model"
            contents.append({"role": role, "parts": _oai_content_to_gemini_parts(m.content)})
        payload: dict[str, Any] = {"contents": contents}
        system = req.system_prompt()
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        gen_config: dict[str, Any] = {}
        if req.temperature is not None:
            gen_config["temperature"] = req.temperature
        if req.max_tokens is not None:
            gen_config["maxOutputTokens"] = req.max_tokens
        if req.top_p is not None:
            gen_config["topP"] = req.top_p
        if req.stop is not None:
            gen_config["stopSequences"] = [req.stop] if isinstance(req.stop, str) else req.stop
        # 2.5+/3.x "thinking" models burn max_tokens on internal reasoning by
        # default, often leaving zero budget for the actual answer
        # (finishReason=MAX_TOKENS with empty text). Disable thinking unless
        # the caller explicitly asked for a reasoning budget via extra.
        # thinkingConfig only exists on 2.5+ models — sending it to 1.x/2.0
        # would be a no-op at best, so scope the default to models that
        # support it.
        supports_thinking_field = any(v in upstream_model for v in ("2.5", "3.", "flash-latest", "pro-latest"))
        thinking_budget = req.extra.get("thinking_budget") if req.extra else None
        if thinking_budget is not None:
            gen_config["thinkingConfig"] = {"thinkingBudget": thinking_budget}
        elif supports_thinking_field:
            gen_config["thinkingConfig"] = {"thinkingBudget": 0}
        if gen_config:
            payload["generationConfig"] = gen_config

        action = "streamGenerateContent" if req.stream else "generateContent"
        url = f"{base_url.rstrip('/')}/models/{upstream_model}:{action}"
        # Auth via query key (Google's default). API key header also works but
        # is less compatible with older Gemini endpoints.
        if req.stream:
            url += "?alt=sse&key=" + api_key
        else:
            url += "?key=" + api_key
        return HttpKwargs(
            method="POST",
            url=url,
            headers={"Content-Type": "application/json"},
            json=payload,
        )

    def parse_response(self, raw: dict[str, Any]) -> NormalizedResponse:
        if "choices" in raw:  # OpenAI-compat response — reuse OpenAIAdapter
            return OpenAIAdapter().parse_response(raw)
        candidate = (raw.get("candidates") or [{}])[0]
        parts = ((candidate.get("content") or {}).get("parts")) or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        usage_raw = raw.get("usageMetadata") or {}
        return NormalizedResponse(
            id=raw.get("responseId") or f"gemini_{uuid.uuid4().hex[:16]}",
            model=raw.get("modelVersion") or raw.get("model", ""),
            content=text,
            finish_reason=_map_finish_reason(candidate.get("finishReason")),
            usage=Usage(
                prompt_tokens=usage_raw.get("promptTokenCount", 0),
                completion_tokens=usage_raw.get("candidatesTokenCount", 0),
                total_tokens=usage_raw.get("totalTokenCount", 0),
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
            if not data:
                continue
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if "choices" in obj:  # openai-compat stream
                async for c in OpenAIAdapter().stream_chunks(_singleton(line), model):
                    yield c
                continue
            candidate = (obj.get("candidates") or [{}])[0]
            parts = ((candidate.get("content") or {}).get("parts")) or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            usage_raw = obj.get("usageMetadata") or {}
            yield NormalizedChunk(
                id=obj.get("responseId") or "",
                model=obj.get("modelVersion") or model,
                delta_content=text,
                finish_reason=_map_finish_reason(candidate.get("finishReason")),
                usage=Usage(
                    prompt_tokens=usage_raw.get("promptTokenCount", 0),
                    completion_tokens=usage_raw.get("candidatesTokenCount", 0),
                    total_tokens=usage_raw.get("totalTokenCount", 0),
                ) if usage_raw else None,
                raw=obj,
            )

    def parse_native_input(self, body: dict[str, Any]) -> NormalizedRequest:
        if "messages" in body:  # openai shape
            return super().parse_native_input(body)
        # Native gemini shape
        msgs: list[Message] = []
        sys_ins = body.get("systemInstruction") or {}
        sys_text = "".join(p.get("text", "") for p in sys_ins.get("parts", []) if isinstance(p, dict))
        if sys_text:
            msgs.append(Message(role="system", content=sys_text))
        for c in body.get("contents", []):
            role = c.get("role") or "user"
            role = "assistant" if role == "model" else role
            text = "".join(p.get("text", "") for p in c.get("parts", []) if isinstance(p, dict))
            msgs.append(Message(role=role, content=text))
        gc = body.get("generationConfig") or {}
        return NormalizedRequest(
            model=body.get("model", ""),
            messages=msgs,
            stream=bool(body.get("stream", False)),
            temperature=gc.get("temperature"),
            max_tokens=gc.get("maxOutputTokens"),
            top_p=gc.get("topP"),
            stop=gc.get("stopSequences"),
        )

    def serialize_native_response(self, resp: NormalizedResponse) -> dict[str, Any]:
        if resp.raw and "candidates" in resp.raw:
            return resp.raw
        return {
            "responseId": resp.id,
            "modelVersion": resp.model,
            "candidates": [{
                "content": {"role": "model", "parts": [{"text": resp.content}]},
                "finishReason": _map_finish_reason_back(resp.finish_reason),
                "index": 0,
            }],
            "usageMetadata": {
                "promptTokenCount": resp.usage.prompt_tokens,
                "candidatesTokenCount": resp.usage.completion_tokens,
                "totalTokenCount": resp.usage.total_tokens or (
                    resp.usage.prompt_tokens + resp.usage.completion_tokens
                ),
            },
        }


def _is_openai_compat(base_url: str) -> bool:
    return "/openai" in base_url.rstrip("/")


def _oai_content_to_gemini_parts(content):
    if isinstance(content, str):
        return [{"text": content}]
    if isinstance(content, list):
        parts = []
        for block in content:
            if block.get("type") == "text":
                parts.append({"text": block.get("text", "")})
            elif block.get("type") == "image_url":
                url = (block.get("image_url") or {}).get("url", "")
                if url.startswith("data:"):
                    header, b64 = url.split(",", 1)
                    media_type = header.split(";")[0].removeprefix("data:")
                    parts.append({"inlineData": {"mimeType": media_type, "data": b64}})
        return parts or [{"text": ""}]
    return [{"text": str(content)}]


def _map_finish_reason(reason: str | None) -> str | None:
    return {
        "STOP": "stop",
        "MAX_TOKENS": "length",
        "SAFETY": "content_filter",
        "RECITATION": "content_filter",
    }.get(reason or "", reason.lower() if reason else None)


def _map_finish_reason_back(reason: str | None) -> str | None:
    return {
        "stop": "STOP",
        "length": "MAX_TOKENS",
        "content_filter": "SAFETY",
    }.get(reason or "", (reason or "").upper() or None)


async def _singleton(line: str):
    yield line
