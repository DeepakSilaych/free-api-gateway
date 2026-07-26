from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import Column, ForeignKey
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class LLMModel(SQLModel, table=True):
    """A specific model exposed by a provider — with pricing so we can track cost."""
    __tablename__ = "models"

    id: str = IdField()
    provider_id: str = Field(
        sa_column=Column(ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True)
    )
    name: str = Field(index=True)  # e.g. "llama-3.3-70b-versatile"
    display_name: str = Field(default="")
    context_window: int | None = None
    cost_input_per_1k: Decimal = Field(default=Decimal("0"), decimal_places=6, max_digits=12)
    cost_output_per_1k: Decimal = Field(default=Decimal("0"), decimal_places=6, max_digits=12)
    supports_streaming: bool = Field(default=True)
    supports_tools: bool = Field(default=False)
    supports_vision: bool = Field(default=False)
    enabled: bool = Field(default=True)
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
