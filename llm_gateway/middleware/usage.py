"""UsageRecorder — writes an append-only UsageEvent for every request."""
from __future__ import annotations

import time
from decimal import Decimal

from ..db import get_sessionmaker
from ..models import UsageEvent
from ..routing.base import RequestContext
from .base import Middleware


class UsageRecorder(Middleware):
    async def after(self, ctx: RequestContext) -> None:
        # We open a fresh session because ctx.session may already be closed
        # if we're firing this after streaming completes.
        async with get_sessionmaker()() as s:
            latency_ms = int((time.monotonic() - ctx.started_at) * 1000)
            provider_id = ctx.selected_candidate.provider.id if ctx.selected_candidate else None
            upstream_model = ctx.selected_candidate.upstream_model if ctx.selected_candidate else ""
            requested_model = ctx.normalized_request.model if ctx.normalized_request else ""
            evt = UsageEvent(
                tenant_id=ctx.tenant_id or "",
                client_key_id=ctx.client_key.id if ctx.client_key else None,
                provider_id=provider_id,
                provider_key_id=ctx.provider_key_id,
                requested_model=requested_model,
                upstream_model=upstream_model,
                tokens_in=ctx.tokens_in,
                tokens_out=ctx.tokens_out,
                cost_usd=Decimal(str(ctx.cost_usd)),
                latency_ms=latency_ms,
                status_code=ctx.upstream_status or 0,
                error=ctx.error,
                stream=bool(ctx.normalized_request and ctx.normalized_request.stream),
            )
            s.add(evt)
            await s.commit()
