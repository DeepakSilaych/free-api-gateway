import os

GATEWAY_API_KEY = os.getenv("GATEWAY_API_KEY", "")
DEFAULT_PROVIDER = os.getenv("DEFAULT_PROVIDER", "xai")

PROVIDERS: dict[str, dict] = {
    "xai": {
        "api_key": os.getenv("XAI_API_KEY", ""),
        "base_url": "https://api.x.ai/v1",
        "rpm": int(os.getenv("XAI_RPM", "60")),
        "default_model": "grok-3-mini",
    },
    "groq": {
        "api_key": os.getenv("GROQ_API_KEY", ""),
        "base_url": "https://api.groq.com/openai/v1",
        "rpm": int(os.getenv("GROQ_RPM", "30")),
        "default_model": "llama-3.1-70b-versatile",
    },
    "gemini": {
        "api_key": os.getenv("GEMINI_API_KEY", ""),
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "rpm": int(os.getenv("GEMINI_RPM", "15")),
        "default_model": "gemini-2.5-flash",
    },
    "ollama": {
        "api_key": "ollama",
        "base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        "rpm": 999,
        "default_model": "qwen3:8b",
    },
}

MODEL_TO_PROVIDER: dict[str, str] = {}


def get_provider_for_model(model: str) -> str | None:
    if model in MODEL_TO_PROVIDER:
        return MODEL_TO_PROVIDER[model]
    for name, cfg in PROVIDERS.items():
        if model == cfg["default_model"]:
            return name
    return None
