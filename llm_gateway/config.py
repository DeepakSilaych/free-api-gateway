"""YAML configuration with ${ENV} interpolation.

Load order:
  1. Path in GATEWAY_CONFIG env var
  2. ./gateway.yaml
  3. Legacy env-var mode (GROQ_API_KEY etc.) — keeps old .env setups working.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator

_ENV_PATTERN = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def _interpolate(value):
    """Expand ${VAR} and ${VAR:-default} recursively in strings/dicts/lists."""
    if isinstance(value, str):
        return _ENV_PATTERN.sub(
            lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), value
        )
    if isinstance(value, dict):
        return {k: _interpolate(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_interpolate(v) for v in value]
    return value


class Limits(BaseModel):
    rpm: int = 30
    rpd: int | None = None


class ClientKey(BaseModel):
    key: str
    name: str = "default"
    rpm: int = 300


class ProviderConfig(BaseModel):
    base_url: str
    keys: list[str] = Field(default_factory=list)
    limits: Limits = Field(default_factory=Limits)
    cooldown_seconds: float = 60.0
    fallback: str | None = None
    models: list[str] = Field(default_factory=list)

    @field_validator("keys")
    @classmethod
    def _drop_empty_keys(cls, v: list[str]) -> list[str]:
        return [k for k in v if k and k.strip()]

    @property
    def enabled(self) -> bool:
        return bool(self.keys)


class GatewaySettings(BaseModel):
    client_keys: list[ClientKey] = Field(default_factory=list)
    default_provider: str = "groq"
    redis_url: str = ""
    request_timeout: float = 120.0


class Config(BaseModel):
    gateway: GatewaySettings = Field(default_factory=GatewaySettings)
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)

    @property
    def enabled_providers(self) -> dict[str, ProviderConfig]:
        return {n: p for n, p in self.providers.items() if p.enabled}

    def client_key_for(self, key: str) -> ClientKey | None:
        for ck in self.gateway.client_keys:
            if ck.key and ck.key == key:
                return ck
        return None


# Legacy env-var provider specs, used only when no gateway.yaml exists.
_LEGACY_SPECS = {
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
        "models": ["gemini-2.5-flash", "gemini-2.5-pro"],
    },
    "ollama": {
        "env_key": "OLLAMA_API_KEY",
        "base_url_env": "OLLAMA_BASE_URL",
        "base_url_default": "http://localhost:11434/v1",
        "rpm_env": "OLLAMA_RPM",
        "rpm_default": 999,
        "models": ["qwen3:8b", "llama3.1:8b"],
    },
}


def _config_path() -> Path | None:
    env_path = os.getenv("GATEWAY_CONFIG", "")
    if env_path:
        return Path(env_path)
    default = Path("gateway.yaml")
    return default if default.exists() else None


def _from_legacy_env() -> Config:
    providers = {}
    for name, spec in _LEGACY_SPECS.items():
        base_url = spec.get("base_url", "")
        if "base_url_env" in spec:
            base_url = os.getenv(spec["base_url_env"], spec["base_url_default"])
        providers[name] = ProviderConfig(
            base_url=base_url,
            keys=[os.getenv(spec["env_key"], "")],
            limits=Limits(rpm=int(os.getenv(spec["rpm_env"], spec["rpm_default"]))),
            models=spec["models"],
        )
    gateway_key = os.getenv("GATEWAY_API_KEY", "")
    return Config(
        gateway=GatewaySettings(
            client_keys=[ClientKey(key=gateway_key)] if gateway_key else [],
            default_provider=os.getenv("DEFAULT_PROVIDER", "groq"),
            redis_url=os.getenv("REDIS_URL", ""),
        ),
        providers=providers,
    )


def load_config() -> Config:
    path = _config_path()
    if path is None:
        return _from_legacy_env()
    if not path.exists():
        raise FileNotFoundError(f"GATEWAY_CONFIG points to missing file: {path}")
    raw = yaml.safe_load(path.read_text()) or {}
    return Config.model_validate(_interpolate(raw))
