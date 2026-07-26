from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField, UpdatedAt


class Tenant(SQLModel, table=True):
    __tablename__ = "tenants"

    id: str = IdField()
    name: str = Field(unique=True, index=True)
    is_active: bool = Field(default=True)
    created_at: datetime = CreatedAt()
    updated_at: datetime = UpdatedAt()
