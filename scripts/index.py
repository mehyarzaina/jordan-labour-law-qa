"""Embed the chunks and upload them to Azure AI Search.

Run from the project root, after scripts.chunk:
    python -m scripts.index

Creates or updates two indexes: <name>-articles and <name>-tokens.
Cost: about $0.03 for the first run with text-embedding-3-large. Embeddings are cached in
data/processed/embeddings, so reruns only pay for changed text. AI Search is free (Free tier).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import AzureError
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from openai import OpenAIError

from scripts.check_services import describe_error
from src.config import ConfigError, Settings, load_settings
from src.indexing import (
    INDEX_SUFFIXES,
    IndexingError,
    build_index,
    embed_chunks,
    index_name,
    make_embedder,
    sync_documents,
    to_search_document,
)

PROCESSED_DIR = Path("data/processed")
COUNT_ATTEMPTS = 10
COUNT_WAIT_SECONDS = 2


def load_chunks(strategy: str) -> list[dict]:
    path = PROCESSED_DIR / "chunks" / f"{strategy}.json"
    if not path.exists():
        raise IndexingError(f"{path} not found. Run python -m scripts.chunk first.")
    return json.loads(path.read_text(encoding="utf-8"))


def wait_for_count(client: SearchClient, expected: int) -> None:
    # New documents take a moment to show up in the count.
    for _ in range(COUNT_ATTEMPTS):
        count = client.get_document_count()
        if count == expected:
            return
        time.sleep(COUNT_WAIT_SECONDS)
    raise IndexingError(f"Expected {expected} documents in the index, but it reports {count}.")


def index_strategy(settings: Settings, strategy: str) -> None:
    name = index_name(settings, strategy)
    print(f"{name}:")
    chunks = load_chunks(strategy)
    embeddings = embed_chunks(
        chunks,
        make_embedder(settings),
        settings.embedding_deployment,
        settings.embedding_dimensions,
        PROCESSED_DIR / "embeddings" / f"{strategy}.json",
    )
    documents = [to_search_document(c, e) for c, e in zip(chunks, embeddings, strict=True)]

    credential = AzureKeyCredential(settings.search_key)
    index_client = SearchIndexClient(settings.search_endpoint, credential)
    index_client.create_or_update_index(build_index(name, settings.embedding_dimensions))
    search_client = SearchClient(settings.search_endpoint, name, credential)
    removed = sync_documents(search_client, documents)
    wait_for_count(search_client, len(documents))
    print(f"  {len(documents)} documents in the index, {removed} old ones removed")


def main() -> int:
    try:
        settings = load_settings()
        for strategy in INDEX_SUFFIXES:
            index_strategy(settings, strategy)
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1
    except (AzureError, OpenAIError) as exc:
        print(f"AZURE ERROR: {describe_error(exc)}")
        return 1
    except (IndexingError, OSError, json.JSONDecodeError) as exc:
        print(f"INDEXING ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
