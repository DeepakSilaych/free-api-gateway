"""First-boot bootstrap: create tables, ensure a default tenant, optionally
seed providers/keys from a YAML file.

Idempotent — safe to run on every startup.
"""
from __future__ import annotations

import logging
from pathlib import Path

import yaml
from sqlalchemy import select

from .db import create_all, get_sessionmaker
from .models import ClientKey, LLMModel, Provider, ProviderKey, Route, Tenant
from .settings import get_settings

log = logging.getLogger("gateway.bootstrap")

DEFAULT_TENANT_NAME = "default"


async def ensure_schema() -> None:
    """Create any tables missing from the DB. Alembic migrations should
    supersede this once we have a real migration history."""
    await create_all()


async def get_or_create_default_tenant() -> Tenant:
    async with get_sessionmaker()() as s:
        q = await s.execute(select(Tenant).where(Tenant.name == DEFAULT_TENANT_NAME))
        t = q.scalar_one_or_none()
        if t:
            return t
        t = Tenant(name=DEFAULT_TENANT_NAME)
        s.add(t)
        await s.commit()
        await s.refresh(t)
        log.info("Created default tenant %s", t.id)
        return t


async def maybe_seed_from_yaml() -> None:
    path_str = get_settings().seed_yaml_path
    if not path_str:
        return
    path = Path(path_str)
    if not path.exists():
        log.warning("seed_yaml_path set to %s but file missing", path)
        return

    async with get_sessionmaker()() as s:
        existing = await s.execute(select(Provider).limit(1))
        if existing.scalar_one_or_none() is not None:
            log.info("Providers already exist; skipping YAML seed")
            return

    tenant = await get_or_create_default_tenant()
    raw = yaml.safe_load(path.read_text()) or {}
    providers_yml = raw.get("providers", {}) or {}
    client_keys_yml = (raw.get("gateway", {}) or {}).get("client_keys", []) or []

    async with get_sessionmaker()() as s:
        # providers + their keys + models
        name_to_id: dict[str, str] = {}
        for name, spec in providers_yml.items():
            p = Provider(
                tenant_id=tenant.id,
                name=name,
                adapter_type=_infer_adapter(name, spec.get("base_url", "")),
                base_url=spec.get("base_url", ""),
                cooldown_seconds=float(spec.get("cooldown_seconds", 60.0)),
                enabled=True,
            )
            s.add(p)
            await s.flush()
            name_to_id[name] = p.id
            limits = spec.get("limits", {}) or {}
            for k in spec.get("keys", []) or []:
                if not k or not str(k).strip():
                    continue
                s.add(ProviderKey(
                    provider_id=p.id,
                    secret=str(k).strip(),
                    rpm=int(limits.get("rpm", 30)),
                    rpd=int(limits["rpd"]) if limits.get("rpd") is not None else None,
                ))
            for m in spec.get("models", []) or []:
                s.add(LLMModel(provider_id=p.id, name=m))
                s.add(Route(
                    tenant_id=tenant.id,
                    match_type="exact",
                    pattern=m,
                    target_provider_id=p.id,
                    priority=100,
                ))
        # provider fallbacks (second pass — need ids from first pass)
        for name, spec in providers_yml.items():
            fb = spec.get("fallback")
            if fb and fb in name_to_id:
                p = await s.get(Provider, name_to_id[name])
                if p:
                    p.fallback_provider_id = name_to_id[fb]

        for ck in client_keys_yml:
            key = ck.get("key", "").strip() if isinstance(ck, dict) else ""
            if not key:
                continue
            s.add(ClientKey(
                tenant_id=tenant.id,
                name=ck.get("name", "default"),
                secret=key,
                rpm=int(ck.get("rpm", 300)),
            ))
        await s.commit()
        log.info("Seeded %d providers from %s", len(providers_yml), path)


def _infer_adapter(name: str, base_url: str) -> str:
    n = name.lower()
    u = base_url.lower()
    for candidate in ("anthropic", "gemini", "groq", "ollama", "openai"):
        if candidate in n or candidate in u:
            return candidate
    return "openai"  # sensible default — most providers are OpenAI-compat


async def bootstrap() -> None:
    await ensure_schema()
    await get_or_create_default_tenant()
    await maybe_seed_from_yaml()
