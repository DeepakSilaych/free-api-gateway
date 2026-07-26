from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Column, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class Provider(SQLModel, table=True):
    """An upstream LLM provider (openai, groq, gemini, ...).

    adapter_type selects the ProviderAdapter implementation that translates
    requests/responses for this provider's API dialect.
    """
    __tablename__ = "providers"

    id: str = IdField()
    tenant_id: str = Field(
        sa_column=Column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    name: str = Field(index=True)  # unique per tenant, enforced in migration
    adapter_type: str  # "openai" | "anthropic" | "gemini" | "groq" | "ollama"
    base_url: str
    fallback_provider_id: str | None = Field(
        default=None,
        sa_column=Column(ForeignKey("providers.id", ondelete="SET NULL"), nullable=True),
    )
    cooldown_seconds: float = Field(default=60.0)
    enabled: bool = Field(default=True)
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False, server_default="{}"))
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
