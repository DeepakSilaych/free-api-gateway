"""Anthropic Messages API adapter.

Key differences from OpenAI:
- Endpoint is POST /v1/messages
- Authentication uses "x-api-key" header, not "Authorization: Bearer …"
- Requires "anthropic-version" header
- system prompt is a top-level field, not a message role
- max_tokens is REQUIRED
- content in responses is a list of content-blocks

Accepts both:
- OpenAI-shape input (from clients calling /v1/chat/completions)
- Anthropic-shape input (from clients calling /v1/messages)
"""
from __future__ import annotations

import json
import time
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

ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 4096


class AnthropicAdapter(ProviderAdapter):
    name = "anthropic"
    capabilities = {Capability.CHAT, Capability.STREAMING, Capability.TOOLS, Capability.VISION}
    accepts_input_formats = ("openai", "anthropic")

    def translate_request(
        self,
        req: NormalizedRequest,
        base_url: str,
        api_key: str,
        upstream_model: str,
    ) -> HttpKwargs:
        system = req.system_prompt()
        payload: dict[str, Any] = {
            "model": upstream_model,
            "max_tokens": req.max_tokens or DEFAULT_MAX_TOKENS,
            "messages": [
                {"role": m.role if m.role in ("user", "assistant") else "user",
                 "content": _oai_content_to_anthropic(m.content)}
                for m in req.non_system_messages()
            ],
        }
        if system:
            payload["system"] = system
        if req.stream:
            payload["stream"] = True
        if req.temperature is not None:
            payload["temperature"] = req.temperature
        if req.top_p is not None:
            payload["top_p"] = req.top_p
        if req.stop is not None:
            payload["stop_sequences"] = [req.stop] if isinstance(req.stop, str) else req.stop
        if req.tools:
            payload["tools"] = _oai_tools_to_anthropic(req.tools)
        return HttpKwargs(
            method="POST",
            url=f"{base_url.rstrip('/')}/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json=payload,
        )

    def parse_response(self, raw: dict[str, Any]) -> NormalizedResponse:
        blocks = raw.get("content") or []
        text_parts, tool_calls = [], []
        for b in blocks:
            if b.get("type") == "text":
                text_parts.append(b.get("text", ""))
            elif b.get("type") == "tool_use":
                tool_calls.append({
                    "id": b.get("id"),
                    "type": "function",
                    "function": {"name": b.get("name"), "arguments": json.dumps(b.get("input") or {})},
                })
        usage_raw = raw.get("usage") or {}
        return NormalizedResponse(
            id=raw.get("id", ""),
            model=raw.get("model", ""),
            content="".join(text_parts),
            tool_calls=tool_calls or None,
            finish_reason=_map_stop_reason(raw.get("stop_reason")),
            usage=Usage(
                prompt_tokens=usage_raw.get("input_tokens", 0),
                completion_tokens=usage_raw.get("output_tokens", 0),
                total_tokens=usage_raw.get("input_tokens", 0) + usage_raw.get("output_tokens", 0),
            ),
            raw=raw,
        )

    async def stream_chunks(
        self, raw_lines: AsyncIterator[str], model: str
    ) -> AsyncIterator[NormalizedChunk]:
        current_id = ""
        prompt_tokens = 0
        completion_tokens = 0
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
            t = obj.get("type")
            if t == "message_start":
                msg = obj.get("message") or {}
                current_id = msg.get("id", current_id)
                usage_raw = msg.get("usage") or {}
                prompt_tokens = usage_raw.get("input_tokens", 0)
                yield NormalizedChunk(id=current_id, model=msg.get("model", model))
            elif t == "content_block_delta":
                delta = obj.get("delta") or {}
                if delta.get("type") == "text_delta":
                    yield NormalizedChunk(
                        id=current_id, model=model, delta_content=delta.get("text", ""), raw=obj
                    )
            elif t == "message_delta":
                delta = obj.get("delta") or {}
                usage_raw = obj.get("usage") or {}
                completion_tokens = usage_raw.get("output_tokens", completion_tokens)
                yield NormalizedChunk(
                    id=current_id,
                    model=model,
                    finish_reason=_map_stop_reason(delta.get("stop_reason")),
                    usage=Usage(
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        total_tokens=prompt_tokens + completion_tokens,
                    ) if usage_raw else None,
                    raw=obj,
                )

    # ---- native input format ----

    def parse_native_input(self, body: dict[str, Any]) -> NormalizedRequest:
        """Parse an Anthropic /v1/messages request body → NormalizedRequest."""
        if "messages" not in body:
            return super().parse_native_input(body)
        # Detect: Anthropic has top-level "system" as string; OpenAI puts
        # system into the messages array.
        if "system" not in body and body.get("messages", [{}])[0].get("role") == "system":
            # Looks like OpenAI shape
            return super().parse_native_input(body)

        msgs: list[Message] = []
        system = body.get("system")
        if isinstance(system, str) and system:
            msgs.append(Message(role="system", content=system))
        elif isinstance(system, list):
            # Anthropic supports list-of-blocks for system too
            text = "".join(b.get("text", "") for b in system if b.get("type") == "text")
            if text:
                msgs.append(Message(role="system", content=text))
        for m in body.get("messages", []):
            content = m.get("content", "")
            # Content may be a plain string or a list of content-blocks
            if isinstance(content, list):
                text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
                content = text if text else content
            msgs.append(Message(role=m["role"], content=content))
        return NormalizedRequest(
            model=body.get("model", ""),
            messages=msgs,
            stream=bool(body.get("stream", False)),
            temperature=body.get("temperature"),
            max_tokens=body.get("max_tokens"),
            top_p=body.get("top_p"),
            stop=body.get("stop_sequences"),
            tools=body.get("tools"),
            extra={},
        )

    def serialize_native_response(self, resp: NormalizedResponse) -> dict[str, Any]:
        """Render as an Anthropic /v1/messages response."""
        if resp.raw and "content" in resp.raw and isinstance(resp.raw.get("content"), list):
            return resp.raw  # already anthropic-shaped
        return {
            "id": resp.id or f"msg_{uuid.uuid4().hex[:24]}",
            "type": "message",
            "role": "assistant",
            "model": resp.model,
            "content": [{"type": "text", "text": resp.content}],
            "stop_reason": _map_finish_reason_back(resp.finish_reason),
            "stop_sequence": None,
            "usage": {
                "input_tokens": resp.usage.prompt_tokens,
                "output_tokens": resp.usage.completion_tokens,
            },
        }


def _oai_content_to_anthropic(content):
    """OpenAI content can be string or content-blocks. Anthropic accepts
    either str or a list of {type, text} / {type, image, ...} blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for block in content:
            if block.get("type") == "text":
                out.append({"type": "text", "text": block.get("text", "")})
            elif block.get("type") == "image_url":
                # OpenAI image URL → Anthropic image block (data URL only)
                url = (block.get("image_url") or {}).get("url", "")
                if url.startswith("data:"):
                    header, b64 = url.split(",", 1)
                    media_type = header.split(";")[0].removeprefix("data:")
                    out.append({
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": b64},
                    })
        return out or content
    return content


def _oai_tools_to_anthropic(tools: list[dict]) -> list[dict]:
    out = []
    for t in tools:
        fn = t.get("function") or {}
        out.append({
            "name": fn.get("name"),
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return out


def _map_stop_reason(reason: str | None) -> str | None:
    return {
        "end_turn": "stop",
        "max_tokens": "length",
        "stop_sequence": "stop",
        "tool_use": "tool_calls",
    }.get(reason or "", reason)


def _map_finish_reason_back(reason: str | None) -> str | None:
    return {
        "stop": "end_turn",
        "length": "max_tokens",
        "tool_calls": "tool_use",
    }.get(reason or "", reason)


# Keep imports light — used only inside helpers above.
_ = (time, uuid)
