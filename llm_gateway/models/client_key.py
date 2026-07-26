from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class ClientKey(SQLModel, table=True):
    """API key issued to a downstream client. Rate limits + monthly $ budget."""
    __tablename__ = "client_keys"

    id: str = IdField()
    tenant_id: str = Field(
        sa_column=Column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    name: str
    secret: str = Field(unique=True, index=True)
    rpm: int = Field(default=300)
    monthly_budget_usd: Decimal | None = Field(default=None, decimal_places=4, max_digits=12)
    enabled: bool = Field(default=True)
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
