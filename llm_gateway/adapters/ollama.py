"""Ollama exposes an OpenAI-compatible /v1/chat/completions endpoint at
${OLLAMA_BASE_URL}/v1. Auth is optional (empty API key)."""
from .openai import OpenAIAdapter


class OllamaAdapter(OpenAIAdapter):
    name = "ollama"

    def translate_request(self, req, base_url, api_key, upstream_model):
        kwargs = super().translate_request(req, base_url, api_key, upstream_model)
        if not api_key or api_key == "ollama":
            # Drop the placeholder Authorization header — Ollama ignores it
            # but some setups (e.g. behind Traefik) 401 on empty bearers.
            kwargs.headers.pop("Authorization", None)
        return kwargs
