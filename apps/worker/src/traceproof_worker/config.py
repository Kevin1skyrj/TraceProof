"""Worker settings, read from ``TRACEPROOF_*`` environment variables."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class LocalSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRACEPROOF_", env_file=".env", extra="ignore")

    database_url: SecretStr
    job_concurrency: int = Field(default=8, ge=1, le=64)
    job_max_attempts: int = Field(default=4, ge=1)
    default_provider_concurrency: int = Field(default=4, ge=1)
    # No workspace can go beyond this, whatever its admins choose.
    max_provider_concurrency: int = Field(default=32, ge=1)
    # Workspace ids, separated by commas, that may spend the operator's provider keys.
    provider_workspaces: str = "*"
    log_level: str = "INFO"
    retry_seconds: float = Field(default=5, ge=0, description="Used by the local worker only")

    @property
    def allowed_workspaces(self) -> frozenset[uuid.UUID] | None:
        """None means every workspace."""
        if self.provider_workspaces.strip() == "*":
            return None
        return frozenset(uuid.UUID(v.strip()) for v in self.provider_workspaces.split(",") if v)

    @model_validator(mode="after")
    def _valid(self) -> Self:
        _ = self.allowed_workspaces  # a typo stops the worker instead of a job
        return self


class WorkerSettings(LocalSettings):
    redis_url: SecretStr
    # Serves /metrics on this port. Needs --pool threads: other pools count in child processes.
    metrics_port: int | None = Field(default=None, ge=1, le=65_535)


@lru_cache
def get_settings() -> WorkerSettings:
    return WorkerSettings()
