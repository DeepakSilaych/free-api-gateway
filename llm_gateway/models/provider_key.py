from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class ProviderKey(SQLModel, table=True):
    """One API key for one provider. A provider with N keys gets N× throughput."""
    __tablename__ = "provider_keys"

    id: str = IdField()
    provider_id: str = Field(
        sa_column=Column(ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    label: str = Field(default="")  # human hint, e.g. "personal", "burner-2"
    secret: str  # the actual API key — stored plaintext in DB for now
    rpm: int = Field(default=30)
    rpd: int | None = None
    tpm: int | None = None  # tokens per minute (optional; adapter-dependent)
    weight: int = Field(default=1)  # for weighted round-robin
    enabled: bool = Field(default=True)
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
