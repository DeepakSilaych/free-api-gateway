"""Provider adapter registry.

Every provider row in the DB has an `adapter_type` string ("openai",
"anthropic", ...). This module maps that string to a ProviderAdapter class.
Register a new provider by dropping a class in here and adding it to
ADAPTERS.
"""
from .base import (
    Capability,
    NormalizedRequest,
    NormalizedResponse,
    ProviderAdapter,
    Usage,
)
from .openai import OpenAIAdapter
from .anthropic import AnthropicAdapter
from .gemini import GeminiAdapter
from .groq import GroqAdapter
from .ollama import OllamaAdapter

ADAPTERS: dict[str, type[ProviderAdapter]] = {
    "openai": OpenAIAdapter,
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
    "groq": GroqAdapter,
    "ollama": OllamaAdapter,
}


def get_adapter(adapter_type: str) -> ProviderAdapter:
    """Instantiate an adapter by type. Falls back to OpenAI-compatible."""
    cls = ADAPTERS.get(adapter_type, OpenAIAdapter)
    return cls()


__all__ = [
    "ADAPTERS",
    "get_adapter",
    "Capability",
    "NormalizedRequest",
    "NormalizedResponse",
    "ProviderAdapter",
    "Usage",
]
