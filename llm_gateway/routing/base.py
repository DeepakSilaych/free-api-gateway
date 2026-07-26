"""Router protocol + request context."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from ..adapters import NormalizedRequest
    from ..models import ClientKey, Provider


@dataclass
class Candidate:
    """One (provider, upstream_model) pair that could serve the request."""
    provider: "Provider"
    upstream_model: str
    priority: int = 0  # higher wins
    source: str = ""  # which router added this — for observability


@dataclass
class RequestContext:
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: float = field(default_factory=time.monotonic)

    # Populated by API layer
    tenant_id: str = ""
    client_key: "ClientKey | None" = None
    input_format: str = "openai"  # "openai" | "anthropic" | "gemini"
    normalized_request: "NormalizedRequest | None" = None

    # Populated by DB session middleware (kept on ctx to avoid re-plumbing)
    session: "AsyncSession | None" = None

    # Populated by routers
    candidates: list[Candidate] = field(default_factory=list)

    # Populated by later stages
    selected_candidate: Candidate | None = None
    upstream_status: int | None = None
    error: str | None = None

    # Attribution / metrics
    provider_key_id: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0

    # Arbitrary bag for middlewares to stash data
    scratch: dict[str, Any] = field(default_factory=dict)


class Router:
    """Base class. Subclasses override route()."""

    async def route(self, ctx: RequestContext) -> None:
        raise NotImplementedError
