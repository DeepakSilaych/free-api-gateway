"""SQLModel table definitions.

Importing this package registers all tables on SQLModel.metadata, which is
what Alembic's env.py and db.create_all() both consume.
"""
from .tenant import Tenant
from .provider import Provider
from .provider_key import ProviderKey
from .llm_model import LLMModel
from .route import Route
from .client_key import ClientKey
from .usage_event import UsageEvent
from .audit_log import AuditLog

__all__ = [
    "Tenant",
    "Provider",
    "ProviderKey",
    "LLMModel",
    "Route",
    "ClientKey",
    "UsageEvent",
    "AuditLog",
]
