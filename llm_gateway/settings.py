"""Runtime settings loaded from environment.

Everything is env-driven: DATABASE_URL points at Postgres, REDIS_URL is used
by the rate limiter for shared state, and ADMIN_TOKEN gates the admin API.
"""
from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GATEWAY_",
        env_file=".env",
        extra="ignore",
    )

    # Database (SQLAlchemy async URL, e.g. postgresql+asyncpg://...)
    database_url: str = Field(
        default="postgresql+asyncpg://shared:shared@localhost:5432/llmgateway"
    )
    # Same DB, sync driver — used by Alembic
    database_url_sync: str | None = None

    redis_url: str = ""
    admin_token: str = "change-me"
    request_timeout: float = 120.0

    # Optional: if set on first boot and DB is empty, import this YAML.
    seed_yaml_path: str = ""

    @property
    def sync_dsn(self) -> str:
        """Postgres URL for Alembic (psycopg2 driver)."""
        if self.database_url_sync:
            return self.database_url_sync
        return self.database_url.replace("+asyncpg", "").replace(
            "postgresql://", "postgresql+psycopg2://"
        )


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
