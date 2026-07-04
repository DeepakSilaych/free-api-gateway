"""Provider registry: model routing + key pools, built from Config."""

from __future__ import annotations

from .config import Config, ProviderConfig
from .keypool import KeyPool
from .ratelimit import RateLimiter


class Registry:
    def __init__(self, config: Config, limiter: RateLimiter):
        self.config = config
        self.providers: dict[str, ProviderConfig] = config.enabled_providers
        self.pools: dict[str, KeyPool] = {
            name: KeyPool(name, cfg, limiter) for name, cfg in self.providers.items()
        }
        self._model_map: dict[str, str] = {}
        for name, cfg in self.providers.items():
            for model in cfg.models:
                self._model_map.setdefault(model, name)

    def resolve(self, model: str) -> tuple[str, str]:
        """Map a requested model id to (provider_name, upstream_model).

        "groq/llama-3.3-70b" → explicit provider prefix
        "llama-3.3-70b"      → auto-resolved from the model map
        anything else        → default provider, model passed through
        """
        if "/" in model:
            pname, mname = model.split("/", 1)
            if pname in self.providers:
                return pname, mname
            mapped = self._model_map.get(model)
            if mapped:
                return mapped, model

        mapped = self._model_map.get(model)
        if mapped:
            return mapped, model

        default = self.config.gateway.default_provider
        if default not in self.providers:
            raise KeyError(f"No active provider for model '{model}'")
        return default, model

    def fallback_chain(self, provider: str) -> list[str]:
        """Provider followed by its fallback links, cycles cut."""
        chain, seen = [], set()
        current: str | None = provider
        while current and current in self.providers and current not in seen:
            chain.append(current)
            seen.add(current)
            current = self.providers[current].fallback
        return chain

    def list_models(self) -> list[dict]:
        return [
            {"id": f"{pname}/{model}", "object": "model", "owned_by": pname}
            for pname, cfg in self.providers.items()
            for model in cfg.models
        ]
