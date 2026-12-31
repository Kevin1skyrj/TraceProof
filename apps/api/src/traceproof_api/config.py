"""Settings, read from ``TRACEPROOF_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRACEPROOF_", env_file=".env", extra="ignore")

    database_url: SecretStr
    # Required, with no default: a built-in secret would let anyone forge tokens.
    jwt_secret: SecretStr = Field(min_length=32)
    redis_url: SecretStr | None = None
    access_token_minutes: int = Field(default=15, gt=0)
    refresh_token_days: int = Field(default=14, gt=0)
    max_body_bytes: int = Field(default=10_000_000, gt=0)
    rate_limit_per_minute: int = Field(default=600, gt=0)
    auth_rate_limit_per_minute: int = Field(default=20, gt=0)
    # When false, nobody can create an account. Existing users are not affected.
    allow_registration: bool = True
    log_level: str = "INFO"
    db_pool_size: int = Field(default=10, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
