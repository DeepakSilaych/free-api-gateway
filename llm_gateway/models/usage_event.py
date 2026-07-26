from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Column, ForeignKey, Index
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField


class UsageEvent(SQLModel, table=True):
    """Append-only per-request record. Everything billable/analytical rolls up
    from here."""
    __tablename__ = "usage_events"
    __table_args__ = (
        Index("ix_usage_client_time", "client_key_id", "created_at"),
        Index("ix_usage_provider_time", "provider_id", "created_at"),
    )

    id: str = IdField()
    tenant_id: str = Field(
        sa_column=Column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    client_key_id: str | None = Field(
        default=None,
        sa_column=Column(ForeignKey("client_keys.id", ondelete="SET NULL"), nullable=True),
    )
    provider_id: str | None = Field(
        default=None,
        sa_column=Column(ForeignKey("providers.id", ondelete="SET NULL"), nullable=True),
    )
    provider_key_id: str | None = Field(
        default=None,
        sa_column=Column(ForeignKey("provider_keys.id", ondelete="SET NULL"), nullable=True),
    )
    requested_model: str
    upstream_model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal = Field(default=Decimal("0"), decimal_places=6, max_digits=14)
    latency_ms: int = 0
    status_code: int = 0
    error: str | None = None
    stream: bool = False
    created_at: datetime = CreatedAt()
