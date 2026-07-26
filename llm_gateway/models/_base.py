"""Shared column defaults and ID generator."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, text
from sqlmodel import Field


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def IdField() -> str:  # type: ignore[misc]
    return Field(default_factory=new_id, primary_key=True, index=True)


def CreatedAt() -> datetime:  # type: ignore[misc]
    return Field(
        default_factory=utcnow,
        sa_column=Column(DateTime(timezone=True), server_default=text("now()"), nullable=False),
    )


def UpdatedAt() -> datetime:  # type: ignore[misc]
    return Field(
        default_factory=utcnow,
        sa_column=Column(
            DateTime(timezone=True),
            server_default=text("now()"),
            onupdate=utcnow,
            nullable=False,
        ),
    )
