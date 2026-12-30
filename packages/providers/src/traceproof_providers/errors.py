"""Failures, classified by what the caller can do about them."""

from __future__ import annotations


class ProviderError(Exception):
    retryable = False


class AuthenticationFailed(ProviderError):
    """The credential is missing, wrong or not allowed to use this model."""


class InvalidRequest(ProviderError):
    """Sending the same request again cannot succeed."""


class UnsupportedFeature(InvalidRequest):
    """The adapter knows that the provider will refuse this request."""


class InvalidResponse(ProviderError):
    """The provider answered with something that does not follow its own contract."""

    retryable = True


class ProviderUnavailable(ProviderError):
    retryable = True


class ProviderTimeout(ProviderUnavailable):
    pass


class RateLimited(ProviderUnavailable):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after
