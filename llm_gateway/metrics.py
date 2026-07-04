"""Lightweight usage counters, kept in-process per worker.

Good enough for the dashboard; export to Prometheus if you need cross-replica
aggregation.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class ProviderMetrics:
    requests: int = 0
    errors: int = 0
    rate_limited: int = 0
    fallbacks: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_total: float = 0.0
    by_model: dict[str, int] = field(default_factory=lambda: defaultdict(int))


class Metrics:
    def __init__(self):
        self.started_at = time.time()
        self.providers: dict[str, ProviderMetrics] = defaultdict(ProviderMetrics)

    def record(
        self,
        provider: str,
        model: str,
        latency: float,
        *,
        error: bool = False,
        usage: dict | None = None,
    ):
        m = self.providers[provider]
        m.requests += 1
        m.latency_total += latency
        m.by_model[model] += 1
        if error:
            m.errors += 1
        if usage:
            m.prompt_tokens += usage.get("prompt_tokens", 0) or 0
            m.completion_tokens += usage.get("completion_tokens", 0) or 0

    def record_rate_limited(self, provider: str):
        self.providers[provider].rate_limited += 1

    def record_fallback(self, provider: str):
        self.providers[provider].fallbacks += 1

    def snapshot(self) -> dict:
        out = {"uptime_seconds": round(time.time() - self.started_at, 1), "providers": {}}
        for name, m in self.providers.items():
            avg = m.latency_total / m.requests if m.requests else 0.0
            out["providers"][name] = {
                "requests": m.requests,
                "errors": m.errors,
                "rate_limited": m.rate_limited,
                "fallbacks": m.fallbacks,
                "prompt_tokens": m.prompt_tokens,
                "completion_tokens": m.completion_tokens,
                "avg_latency_ms": round(avg * 1000),
                "by_model": dict(m.by_model),
            }
        return out
