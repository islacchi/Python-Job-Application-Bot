"""Tests for the error taxonomy."""

from __future__ import annotations

import pytest

from src.errors import (
    AppError,
    AuthenticationError,
    ConfigurationError,
    NetworkError,
    QuotaError,
    classify_exception,
    describe_error,
)


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (RuntimeError("429 RESOURCE_EXHAUSTED"), "quota"),
        (RuntimeError("rate limit exceeded"), "quota"),
        (RuntimeError("401 Unauthorized"), "auth"),
        (RuntimeError("invalid credentials"), "auth"),
        (TimeoutError("timed out"), "network"),
        (ConnectionError("connection reset"), "network"),
        (RuntimeError("404 model no longer available"), "config"),
        (ValueError("something odd"), "app"),
    ],
)
def test_classify_by_message(exc, expected):
    assert classify_exception(exc) == expected


def test_app_error_subclasses_have_categories():
    assert classify_exception(QuotaError("x")) == "quota"
    assert classify_exception(AuthenticationError("x")) == "auth"
    assert classify_exception(NetworkError("x")) == "network"
    assert classify_exception(ConfigurationError("x")) == "config"
    assert classify_exception(AppError("x")) == "app"


def test_existing_errors_use_taxonomy():
    from src.gmail_api import GmailAPIError
    from src.mailer import MailError

    assert issubclass(MailError, AppError)
    assert classify_exception(MailError("boom")) == "delivery"
    assert issubclass(GmailAPIError, AppError)
    assert classify_exception(GmailAPIError("denied")) == "auth"


def test_describe_error():
    assert describe_error(QuotaError("slow down")) == "[quota] slow down"


def test_app_error_hint():
    error = ConfigurationError("missing key", hint="Open Settings.")
    assert error.user_message() == "missing key Open Settings."
