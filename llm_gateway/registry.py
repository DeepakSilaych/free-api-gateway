import os
from dataclasses import dataclass, field


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    rpm: int
    models: list[str] = field(default_factory=list)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)


PROVIDER_SPECS: dict[str, dict] = {
    "groq": {
        "env_key": "GROQ_API_KEY",
        "base_url": "https://api.groq.com/openai/v1",
        "rpm_env": "GROQ_RPM",
        "rpm_default": 30,
        "models": [
            "llama-3.3-70b-versatile",
            "llama-3.1-8b-instant",
            "qwen/qwen-3-32b",
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "meta-llama/llama-4-maverick-17b-128e-instruct",
            "openai/gpt-oss-20b",
        ],
    },
    "gemini": {
        "env_key": "GEMINI_API_KEY",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "rpm_env": "GEMINI_RPM",
        "rpm_default": 15,
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-pro",
        ],
    },
    "ollama": {
        "env_key": "OLLAMA_API_KEY",
        "base_url_env": "OLLAMA_BASE_URL",
        "base_url_default": "http://localhost:11434/v1",
        "rpm_env": "OLLAMA_RPM",
        "rpm_default": 999,
        "models": [
            "qwen3:8b",
            "llama3.1:8b",
        ],
    },
}


class Registry:
    def __init__(self):
        self._providers: dict[str, Provider] = {}
        self._model_map: dict[str, str] = {}

    def load(self):
        for name, spec in PROVIDER_SPECS.items():
            api_key = os.getenv(spec["env_key"], "")

            base_url = spec.get("base_url", "")
            if "base_url_env" in spec:
                base_url = os.getenv(spec["base_url_env"], spec.get("base_url_default", ""))

            rpm = int(os.getenv(spec.get("rpm_env", ""), spec["rpm_default"]))

            provider = Provider(
                name=name, base_url=base_url,
                api_key=api_key, rpm=rpm, models=list(spec["models"]),
            )

            if provider.enabled:
                self._providers[name] = provider
                for model in provider.models:
                    self._model_map[model] = name

    @property
    def providers(self) -> dict[str, Provider]:
        return self._providers

    def resolve(self, model: str, default_provider: str) -> tuple[Provider, str]:
        if "/" in model:
            pname, mname = model.split("/", 1)
            if pname in self._providers:
                return self._providers[pname], mname
            full_id = model
            pname = self._model_map.get(full_id)
            if pname and pname in self._providers:
                return self._providers[pname], full_id

        pname = self._model_map.get(model)
        if pname and pname in self._providers:
            return self._providers[pname], model

        provider = self._providers.get(default_provider)
        if not provider:
            raise KeyError(f"No active provider for model '{model}'")
        return provider, model

    def list_models(self) -> list[dict]:
        out = []
        for pname, provider in self._providers.items():
            for model in provider.models:
                out.append({
                    "id": f"{pname}/{model}",
                    "object": "model",
                    "owned_by": pname,
                })
        return out


registry = Registry()
