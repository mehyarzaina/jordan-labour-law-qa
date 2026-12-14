"""Tests for the error handling in the service check script (no network calls)."""

from azure.core.exceptions import ClientAuthenticationError, ServiceRequestError
from openai import NotFoundError

from scripts.check_services import CheckResult, describe_error, run_check


def test_run_check_success_returns_pass():
    result = run_check("demo", lambda: "all good")
    assert result == CheckResult("demo", True, "all good")


def test_run_check_turns_exception_into_fail():
    def boom() -> str:
        raise ServiceRequestError("dns failure")

    result = run_check("demo", boom)
    assert result.ok is False
    assert "endpoint" in result.detail


def test_auth_error_mentions_key():
    assert "Key rejected" in describe_error(ClientAuthenticationError("401"))


def test_openai_not_found_mentions_deployment():
    # Skip __init__: it needs a full HTTP response, and only the type matters here.
    exc = NotFoundError.__new__(NotFoundError)
    assert "deployment name" in describe_error(exc)


def test_unknown_error_is_still_reported():
    assert "ValueError" in describe_error(ValueError("weird"))
