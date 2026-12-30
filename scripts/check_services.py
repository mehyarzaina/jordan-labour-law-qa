"""Check that the keys in .env work by calling each Azure service once.

Run from the project root:
    python -m scripts.check_services              # all checks
    python -m scripts.check_services --skip-openai  # only the free checks

Cost: the Document Intelligence and AI Search checks only read service info (free).
The Azure OpenAI checks embed one word and send one tiny chat message: a fraction of a cent.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass

from azure.ai.documentintelligence import DocumentIntelligenceAdministrationClient
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ResourceNotFoundError,
    ServiceRequestError,
    ServiceResponseError,
)
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import SearchServiceStatistics
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    AzureOpenAI,
    NotFoundError,
)

from src.config import ConfigError, Settings, load_settings

TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str


def describe_error(exc: Exception) -> str:
    """Turn an SDK exception into a hint about what to fix in .env or the portal."""
    if isinstance(exc, ClientAuthenticationError | AuthenticationError):
        return "Key rejected (401/403). Check the key matches this resource's endpoint."
    if isinstance(exc, NotFoundError):
        return "Not found (404). Check the deployment name and the API version."
    if isinstance(exc, ResourceNotFoundError):
        return "Not found (404). Check the endpoint URL."
    if isinstance(exc, APITimeoutError):
        return "Request timed out. Check your network connection and try again."
    if isinstance(exc, ServiceRequestError | APIConnectionError):
        return "Could not reach the service. Check the endpoint URL and your network."
    if isinstance(exc, ServiceResponseError):
        return "The connection was dropped before the service replied. Please try again."
    if isinstance(exc, HttpResponseError | APIStatusError):
        status = getattr(exc, "status_code", None)
        return f"Service returned an error (HTTP {status}): {exc}"
    return f"Unexpected {type(exc).__name__}: {exc}"


def run_check(name: str, check: Callable[[], str]) -> CheckResult:
    """Run one check; any exception becomes a failed result instead of a crash."""
    try:
        return CheckResult(name, True, check())
    except Exception as exc:  # noqa: BLE001 - we report every failure, never hide it
        return CheckResult(name, False, describe_error(exc))


def check_document_intelligence(settings: Settings) -> str:
    client = DocumentIntelligenceAdministrationClient(
        settings.docintel_endpoint,
        AzureKeyCredential(settings.docintel_key),
        connection_timeout=TIMEOUT_SECONDS,
    )
    details = client.get_resource_details()
    quota = details.custom_document_models
    return f"Connected. Custom model quota: {quota.count}/{quota.limit} used."


def describe_search_stats(stats: SearchServiceStatistics) -> str:
    indexes = stats.counters.index_counter
    storage = stats.counters.storage_size_counter
    return (
        f"Connected. Indexes: {indexes.usage}/{indexes.quota}, "
        f"storage: {storage.usage}/{storage.quota} bytes."
    )


def check_search(settings: Settings) -> str:
    client = SearchIndexClient(
        settings.search_endpoint,
        AzureKeyCredential(settings.search_key),
        connection_timeout=TIMEOUT_SECONDS,
    )
    return describe_search_stats(client.get_service_statistics())


def make_openai_client(settings: Settings) -> AzureOpenAI:
    return AzureOpenAI(
        azure_endpoint=settings.openai_endpoint,
        api_key=settings.openai_key,
        api_version=settings.openai_api_version,
        timeout=TIMEOUT_SECONDS,
        max_retries=1,
    )


def check_embedding(settings: Settings) -> str:
    response = make_openai_client(settings).embeddings.create(
        model=settings.embedding_deployment, input="ping"
    )
    return f"Connected. Vector length: {len(response.data[0].embedding)}."


def check_chat(settings: Settings) -> str:
    # No max_tokens: newer reasoning models reject it, and the reply is tiny anyway.
    response = make_openai_client(settings).chat.completions.create(
        model=settings.chat_deployment,
        messages=[{"role": "user", "content": "Reply with the single word OK."}],
    )
    reply = (response.choices[0].message.content or "").strip()
    usage = response.usage
    tokens = f"{usage.prompt_tokens} in / {usage.completion_tokens} out tokens"
    return f"Connected. Reply: {reply!r} ({tokens})."


def run_all_checks(settings: Settings, skip_openai: bool) -> list[CheckResult]:
    checks: list[tuple[str, Callable[[], str]]] = [
        ("Document Intelligence", lambda: check_document_intelligence(settings)),
        ("AI Search", lambda: check_search(settings)),
    ]
    if not skip_openai:
        checks += [
            ("OpenAI embedding", lambda: check_embedding(settings)),
            ("OpenAI chat", lambda: check_chat(settings)),
        ]
    return [run_check(name, check) for name, check in checks]


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Azure keys in .env.")
    parser.add_argument(
        "--skip-openai", action="store_true", help="skip the two (billable) OpenAI calls"
    )
    args = parser.parse_args()

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1

    results = run_all_checks(settings, args.skip_openai)
    for result in results:
        status = "PASS" if result.ok else "FAIL"
        print(f"[{status}] {result.name}: {result.detail}")

    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
