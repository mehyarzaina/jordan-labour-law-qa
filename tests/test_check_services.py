"""Tests for the error handling in the service check script (no network calls)."""

from azure.core.exceptions import (
    ClientAuthenticationError,
    ServiceRequestError,
    ServiceResponseError,
)
from azure.search.documents.indexes.models import SearchServiceStatistics
from openai import NotFoundError

from scripts.check_services import CheckResult, describe_error, describe_search_stats, run_check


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


def test_dropped_connection_says_try_again():
    assert "try again" in describe_error(ServiceResponseError("Connection aborted."))


def test_openai_not_found_mentions_deployment():
    # Skip __init__: it needs a full HTTP response, and only the type matters here.
    exc = NotFoundError.__new__(NotFoundError)
    assert "deployment name" in describe_error(exc)


def test_search_stats_are_read_from_service_reply():
    # Same field names as the real service reply, which differ from the SDK attributes.
    stats = SearchServiceStatistics(
        {
            "counters": {
                "indexesCount": {"usage": 1, "quota": 3},
                "storageSize": {"usage": 10, "quota": 52428800},
            }
        }
    )
    assert describe_search_stats(stats) == ("Connected. Indexes: 1/3, storage: 10/52428800 bytes.")


def test_unknown_error_is_still_reported():
    assert "ValueError" in describe_error(ValueError("weird"))
