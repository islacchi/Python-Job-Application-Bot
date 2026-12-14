"""Structured application errors and exception classification."""

from __future__ import annotations

from typing import Optional

CATEGORIES = ("config", "auth", "quota", "network", "content", "delivery", "app")

_QUOTA_MARKERS = ("429", "resource exhausted", "quota", "rate limit", "rate-limit")
_AUTH_MARKERS = (
    "401",
    "403",
    "authentication",
    "invalid credentials",
    "unauthorized",
    "permission",
    "access denied",
    "login",
)
_NETWORK_MARKERS = (
    "timeout",
    "timed out",
    "connection",
    "network",
    "dns",
    "unreachable",
    "temporarily unavailable",
    "service unavailable",
    "503",
    "502",
    "504",
    "ssl",
)
_CONFIG_MARKERS = ("404", "not_found", "no longer available", "missing", "not configured")


class AppError(RuntimeError):
    """Base class for errors with a user-facing hint and category."""

    category = "app"

    def __init__(
        self, message: str, *, hint: Optional[str] = None, cause: Optional[BaseException] = None
    ) -> None:
        super().__init__(message)
        self.hint = hint
        self.cause = cause

    def user_message(self) -> str:
        return f"{self} {self.hint}".strip() if self.hint else str(self)


class ConfigurationError(AppError):
    category = "config"


class AuthenticationError(AppError):
    category = "auth"


class QuotaError(AppError):
    category = "quota"


class NetworkError(AppError):
    category = "network"


class ContentError(AppError):
    category = "content"


class DeliveryError(AppError):
    category = "delivery"


def classify_exception(exc: BaseException) -> str:
    """Map an exception to one of ``CATEGORIES``."""
    if isinstance(exc, AppError):
        return exc.category
    text = str(exc).lower()
    if any(marker in text for marker in _QUOTA_MARKERS):
        return "quota"
    if any(marker in text for marker in _AUTH_MARKERS):
        return "auth"
    if any(marker in text for marker in _NETWORK_MARKERS):
        return "network"
    if any(marker in text for marker in _CONFIG_MARKERS):
        return "config"
    return "app"


def describe_error(exc: BaseException) -> str:
    """Short ``[category] message`` label for logs and tables."""
    return f"[{classify_exception(exc)}] {exc}"
