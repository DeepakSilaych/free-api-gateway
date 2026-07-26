from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from ._base import CreatedAt, IdField


class AuditLog(SQLModel, table=True):
    """Append-only trail of admin changes."""
    __tablename__ = "audit_log"

    id: str = IdField()
    tenant_id: str | None = Field(default=None, index=True)
    actor: str = Field(default="system")  # admin_token, client_key label, or "system"
    action: str  # "create" | "update" | "delete" | "reload" | ...
    target_type: str  # "provider" | "provider_key" | "route" | ...
    target_id: str | None = None
    before: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB, nullable=True))
    after: dict[str, Any] | None = Field(default=None, sa_column=Column(JSONB, nullable=True))
    created_at: datetime = CreatedAt()
