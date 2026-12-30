"""Worker settings, read from ``TRACEPROOF_*`` environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRACEPROOF_", env_file=".env", extra="ignore")

    database_url: SecretStr
    redis_url: SecretStr
    job_concurrency: int = Field(default=8, ge=1, le=64)
    job_max_attempts: int = Field(default=4, ge=1)
    default_provider_concurrency: int = Field(default=4, ge=1)
    log_level: str = "INFO"


@lru_cache
def get_settings() -> WorkerSettings:
    return WorkerSettings()
