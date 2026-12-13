"""Environment-based application configuration for development, test, and production."""

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_EPHEMERAL_DEV_SECRET: str | None = None


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs to use psycopg v3 driver when no driver is specified."""
    stripped = url.strip()
    if stripped.startswith("postgres://"):
        return "postgresql+psycopg://" + stripped[len("postgres://") :]
    if stripped.startswith("postgresql://"):
        return "postgresql+psycopg://" + stripped[len("postgresql://") :]
    return stripped


class Settings(BaseSettings):
    """QueueMind runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_prefix="QUEUEMIND_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "demo", "production"] = "development"
    database_url: str = Field(
        default="sqlite:///./queuemind.db",
        validation_alias=AliasChoices("QUEUEMIND_DATABASE_URL", "DATABASE_URL"),
    )
    sql_echo: bool = False

    # PostgreSQL pooling and query timeout settings
    db_pool_size: int = Field(default=10, ge=1, le=200)
    db_max_overflow: int = Field(default=20, ge=0, le=200)
    db_pool_timeout: int = Field(default=30, ge=1, le=300)
    db_pool_recycle: int = Field(default=1800, ge=60, le=86400)
    db_statement_timeout_ms: int = Field(default=5000, ge=100, le=120000)

    # Security, authentication, CORS, and rate limiting
    auth_secret: str | None = None
    token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    max_request_bytes: int = Field(default=262_144, ge=1024, le=10_485_760)
    rate_limit_requests: int = Field(default=120, ge=1, le=100_000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    auth_rate_limit_requests: int = Field(default=20, ge=1, le=10_000)
    allow_sqlite_in_production: bool = False
    auth_require_issuer_audience: bool = False
    enable_demo_users: bool = False

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, value: object) -> object:
        if isinstance(value, str):
            return normalize_database_url(value)
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> object:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return []
            if raw.startswith("["):
                import json

                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return value

    def resolved_auth_secret(self) -> str:
        """Return configured auth secret or an ephemeral dev/test secret (never in prod/demo)."""
        global _EPHEMERAL_DEV_SECRET
        if self.auth_secret and len(self.auth_secret.strip()) >= 32:
            return self.auth_secret.strip()
        if self.env in {"production", "demo"}:
            raise ValueError(
                f"QUEUEMIND_AUTH_SECRET must be set to at least 32 characters in {self.env}."
            )
        if self.auth_secret and self.auth_secret.strip():
            return self.auth_secret.strip()
        if _EPHEMERAL_DEV_SECRET is None:
            _EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)
        return _EPHEMERAL_DEV_SECRET

    def validate_production_settings(self) -> None:
        """Fail fast if production or public demo deployment settings are insecure."""
        if self.env not in {"production", "demo"}:
            return
        self.resolved_auth_secret()
        if "*" in self.cors_origins:
            raise ValueError(f"Wildcard '*' CORS origin is not allowed in {self.env} mode.")
        if self.env != "production":
            return
        if self.enable_demo_users:
            raise ValueError("QUEUEMIND_ENABLE_DEMO_USERS=true is forbidden in production mode.")
        if not self.allow_sqlite_in_production and self.database_url.startswith("sqlite"):
            raise ValueError(
                "SQLite is not permitted in production mode. Set DATABASE_URL to PostgreSQL."
            )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
