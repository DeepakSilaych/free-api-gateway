from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Column, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class Route(SQLModel, table=True):
    """Model name pattern → target provider.

    match_type = "exact" | "regex" — the pattern is matched against the
    incoming model id. Higher priority routes win. A single fallback provider
    is captured inline; deeper chains are read from Provider.fallback_provider_id.
    """
    __tablename__ = "routes"

    id: str = IdField()
    tenant_id: str = Field(
        sa_column=Column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    match_type: str = Field(default="exact")  # "exact" | "regex" | "prefix"
    pattern: str
    target_provider_id: str = Field(
        sa_column=Column(ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    target_model: str | None = None  # if set, rewrite the model name on the way out
    priority: int = Field(default=100)  # higher wins
    enabled: bool = Field(default=True)
    conditions: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSONB, nullable=False, server_default="{}"))
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
