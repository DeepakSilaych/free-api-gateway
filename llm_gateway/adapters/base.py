"""ProviderAdapter — everything a provider's API dialect needs.

The gateway keeps requests in a NormalizedRequest (OpenAI Chat Completions
shape) and translates in/out at the adapter boundary. This lets the routing,
rate-limiting, and key-selection layers be provider-agnostic.

Adapters implement TWO axes:

  Upstream translation:
      translate_request(normalized, key) -> HttpKwargs
      parse_response(raw) -> NormalizedResponse
      stream_chunks(async_iter) -> AsyncIterator[NormalizedChunk]

  Downstream (client) format:
      Adapters also declare which native input dialects they accept, so
      clients can POST /v1/chat/completions (openai), /v1/messages
      (anthropic), or /v1beta/models/{m}:generateContent (gemini) and reach
      any provider. The gateway's API layer picks the right InputFormat
      based on the endpoint and normalises before routing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, AsyncIterator, Optional


class Capability(str, Enum):
    CHAT = "chat"
    STREAMING = "streaming"
    TOOLS = "tools"
    VISION = "vision"
    EMBEDDINGS = "embeddings"


@dataclass
class Message:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str | list[dict[str, Any]]  # str, or content-blocks for vision/tool calls
    name: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None


@dataclass
class NormalizedRequest:
    """OpenAI Chat Completions-shaped internal representation."""
    model: str
    messages: list[Message]
    stream: bool = False
    temperature: float | None = None
    max_tokens: int | None = None
    top_p: float | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict | None = None
    response_format: dict | None = None
    stop: str | list[str] | None = None
    n: int | None = None
    user: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)  # provider-specific passthrough

    def system_prompt(self) -> str | None:
        """First system message concatenated (if any) — some providers hoist
        it out of the messages array."""
        parts = [m.content for m in self.messages if m.role == "system" and isinstance(m.content, str)]
        return "\n\n".join(parts) if parts else None

    def non_system_messages(self) -> list[Message]:
        return [m for m in self.messages if m.role != "system"]


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class NormalizedResponse:
    """OpenAI Chat Completions-shaped response."""
    id: str
    model: str
    content: str = ""
    tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str | None = None
    usage: Usage = field(default_factory=Usage)
    raw: dict[str, Any] = field(default_factory=dict)  # full provider payload


@dataclass
class NormalizedChunk:
    """One streaming delta."""
    id: str
    model: str
    delta_content: str = ""
    delta_tool_calls: list[dict[str, Any]] | None = None
    finish_reason: str | None = None
    usage: Optional[Usage] = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class HttpKwargs:
    """What proxy layer needs to fire off an HTTP call."""
    method: str
    url: str
    headers: dict[str, str]
    json: dict[str, Any] | None = None


class ProviderAdapter:
    """Base class. Subclasses override for non-OpenAI dialects."""
    name: str = "base"
    capabilities: set[Capability] = {Capability.CHAT, Capability.STREAMING}

    def translate_request(
        self,
        req: NormalizedRequest,
        base_url: str,
        api_key: str,
        upstream_model: str,
    ) -> HttpKwargs:
        """Turn a NormalizedRequest into an outbound HTTP call."""
        raise NotImplementedError

    def parse_response(self, raw: dict[str, Any]) -> NormalizedResponse:
        raise NotImplementedError

    async def stream_chunks(
        self, raw_lines: AsyncIterator[str], model: str
    ) -> AsyncIterator[NormalizedChunk]:
        """Consume the upstream SSE stream, yield NormalizedChunk."""
        raise NotImplementedError
        yield  # pragma: no cover — makes this an async generator

    def price(self, usage: Usage, cost_in_per_1k: Decimal, cost_out_per_1k: Decimal) -> Decimal:
        """Default: linear pricing on prompt+completion tokens."""
        return (Decimal(usage.prompt_tokens) * cost_in_per_1k
                + Decimal(usage.completion_tokens) * cost_out_per_1k) / Decimal("1000")

    # --- optional: native input-format acceptance ---
    # If the client POSTs to /v1/messages (anthropic dialect), the API layer
    # will pick an adapter that accepts native anthropic input to parse it.

    accepts_input_formats: tuple[str, ...] = ("openai",)

    def parse_native_input(self, body: dict[str, Any]) -> NormalizedRequest:
        """Parse the adapter's native input dialect into a NormalizedRequest.
        Default: assume OpenAI Chat Completions shape (safe for openai/groq/
        ollama)."""
        return _parse_openai_input(body)

    def serialize_native_response(self, resp: NormalizedResponse) -> dict[str, Any]:
        """Render NormalizedResponse in this adapter's native output shape.
        Default: OpenAI Chat Completions."""
        return _serialize_openai_response(resp)


# ─── OpenAI Chat Completions parsers used as the default ──────────────

def _parse_openai_input(body: dict[str, Any]) -> NormalizedRequest:
    msgs = []
    for m in body.get("messages", []):
        msgs.append(Message(
            role=m["role"],
            content=m.get("content", ""),
            name=m.get("name"),
            tool_calls=m.get("tool_calls"),
            tool_call_id=m.get("tool_call_id"),
        ))
    return NormalizedRequest(
        model=body.get("model", ""),
        messages=msgs,
        stream=bool(body.get("stream", False)),
        temperature=body.get("temperature"),
        max_tokens=body.get("max_tokens") or body.get("max_completion_tokens"),
        top_p=body.get("top_p"),
        tools=body.get("tools"),
        tool_choice=body.get("tool_choice"),
        response_format=body.get("response_format"),
        stop=body.get("stop"),
        n=body.get("n"),
        user=body.get("user"),
        extra={k: v for k, v in body.items() if k not in {
            "model", "messages", "stream", "temperature", "max_tokens",
            "max_completion_tokens", "top_p", "tools", "tool_choice",
            "response_format", "stop", "n", "user",
        }},
    )


def _serialize_openai_response(resp: NormalizedResponse) -> dict[str, Any]:
    if resp.raw:
        return resp.raw
    # Reconstruct minimal OpenAI shape if we normalised from another dialect.
    message: dict[str, Any] = {"role": "assistant", "content": resp.content}
    if resp.tool_calls:
        message["tool_calls"] = resp.tool_calls
    return {
        "id": resp.id,
        "object": "chat.completion",
        "model": resp.model,
        "choices": [{
            "index": 0,
            "message": message,
            "finish_reason": resp.finish_reason,
        }],
        "usage": {
            "prompt_tokens": resp.usage.prompt_tokens,
            "completion_tokens": resp.usage.completion_tokens,
            "total_tokens": resp.usage.total_tokens or (
                resp.usage.prompt_tokens + resp.usage.completion_tokens
            ),
        },
    }
