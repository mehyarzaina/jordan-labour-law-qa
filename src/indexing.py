"""Embed chunks with Azure OpenAI and upload them to Azure AI Search."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path

from azure.search.documents import SearchClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from openai import AzureOpenAI

from src.config import Settings

# Index name suffix for each chunk file.
INDEX_SUFFIXES = {"by_article": "articles", "by_tokens": "tokens"}
MAX_INPUT_TOKENS = 8191
# Small batches keep each request well below the deployment's 30K tokens-per-minute limit.
MAX_BATCH_TOKENS = 8000
UPLOAD_BATCH_SIZE = 100
MAX_LISTED_DOCUMENTS = 1000
REQUEST_TIMEOUT_SECONDS = 60
# The SDK waits as long as the service asks after a rate-limit error, then retries.
MAX_RETRIES = 10

EmbedTexts = Callable[[list[str]], list[list[float]]]


class IndexingError(Exception):
    """Raised when chunks can't be embedded or uploaded completely."""


def index_name(settings: Settings, strategy: str) -> str:
    return f"{settings.search_index_name}-{INDEX_SUFFIXES[strategy]}"


def build_index(name: str, dimensions: int) -> SearchIndex:
    """Describe an index that supports keyword, vector and filtered search."""
    text = SearchFieldDataType.String
    number = SearchFieldDataType.Int32
    numbers = SearchFieldDataType.Collection(number)
    texts = SearchFieldDataType.Collection(text)
    fields = [
        SimpleField(name="id", type=text, key=True, filterable=True),
        SimpleField(name="language", type=text, filterable=True, facetable=True),
        SimpleField(name="articles", type=numbers, filterable=True),
        SimpleField(name="tables", type=numbers, filterable=True),
        SimpleField(name="chapters", type=numbers, filterable=True, facetable=True),
        SimpleField(name="chapter_titles", type=texts),
        SimpleField(name="references", type=texts),
        SimpleField(name="title", type=text),
        SimpleField(name="effective_date", type=text, filterable=True, sortable=True),
        SimpleField(name="source_file", type=text, filterable=True),
        SimpleField(name="pages", type=numbers, filterable=True),
        SimpleField(name="token_count", type=number),
        # One text field per language: each analyzer knows its language's word forms, so
        # "leaves" finds "leave". A field can only have one analyzer.
        SearchableField(name="text_ar", type=text, analyzer_name="ar.microsoft"),
        SearchableField(name="text_en", type=text, analyzer_name="en.microsoft"),
        SearchField(
            name="embedding",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            hidden=True,
            stored=False,
            vector_search_dimensions=dimensions,
            vector_search_profile_name="default-profile",
        ),
    ]
    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="default-hnsw")],
        profiles=[
            VectorSearchProfile(name="default-profile", algorithm_configuration_name="default-hnsw")
        ],
    )
    return SearchIndex(name=name, fields=fields, vector_search=vector_search)


def make_embedder(settings: Settings) -> EmbedTexts:
    client = AzureOpenAI(
        azure_endpoint=settings.openai_endpoint,
        api_key=settings.openai_key,
        api_version=settings.openai_api_version,
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )

    def embed(texts: list[str]) -> list[list[float]]:
        response = client.embeddings.create(
            model=settings.embedding_deployment,
            input=texts,
            dimensions=settings.embedding_dimensions,
        )
        return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]

    return embed


def cache_key(text: str, model: str, dimensions: int) -> str:
    return hashlib.sha256(f"{model}|{dimensions}|{text}".encode()).hexdigest()


def load_cache(path: Path) -> dict[str, list[float]]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise IndexingError(f"{path} is not valid JSON. Delete it and retry.") from exc


def save_cache(path: Path, cache: dict[str, list[float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(cache), encoding="utf-8")
    temporary_path.replace(path)


def batch_by_tokens(chunks: list[dict], max_tokens: int) -> Iterator[list[dict]]:
    batch: list[dict] = []
    total = 0
    for chunk in chunks:
        if batch and total + chunk["token_count"] > max_tokens:
            yield batch
            batch, total = [], 0
        batch.append(chunk)
        total += chunk["token_count"]
    if batch:
        yield batch


def embed_chunks(
    chunks: list[dict],
    embed: EmbedTexts,
    model: str,
    dimensions: int,
    cache_path: Path,
    report: Callable[[str], None] = print,
) -> list[list[float]]:
    """Return one embedding per chunk, paying only for text that isn't cached yet."""
    too_long = [c["id"] for c in chunks if c["token_count"] > MAX_INPUT_TOKENS]
    if too_long:
        raise IndexingError(f"Too long to embed (over {MAX_INPUT_TOKENS} tokens): {too_long}")

    cache = load_cache(cache_path)
    keys = [cache_key(c["text"], model, dimensions) for c in chunks]
    new_chunks = [c for c, key in zip(chunks, keys, strict=True) if key not in cache]
    report(
        f"{len(chunks) - len(new_chunks)} embeddings cached, {len(new_chunks)} to create "
        f"({sum(c['token_count'] for c in new_chunks):,} tokens)"
    )
    done = 0
    for batch in batch_by_tokens(new_chunks, MAX_BATCH_TOKENS):
        vectors = embed([c["text"] for c in batch])
        if len(vectors) != len(batch) or any(len(v) != dimensions for v in vectors):
            raise IndexingError(
                "The embedding service returned the wrong number or size of vectors."
            )
        for chunk, vector in zip(batch, vectors, strict=True):
            cache[cache_key(chunk["text"], model, dimensions)] = vector
        # Save after every batch, so an interrupted run never pays twice.
        save_cache(cache_path, cache)
        done += len(batch)
        report(f"  embedded {done}/{len(new_chunks)}")
    return [cache[key] for key in keys]


def to_search_document(chunk: dict, embedding: list[float]) -> dict:
    document = {key: value for key, value in chunk.items() if key != "text"}
    return document | {f"text_{chunk['language']}": chunk["text"], "embedding": embedding}


def require_success(results: list, action: str) -> None:
    failed = [f"{r.key} ({r.error_message})" for r in results if not r.succeeded]
    if failed:
        raise IndexingError(f"Could not {action} {len(failed)} documents: {', '.join(failed[:5])}")


def sync_documents(client: SearchClient, documents: list[dict]) -> int:
    """Upload the documents and remove old ones that no longer exist. Return how many."""
    if not documents:
        raise IndexingError("There are no chunks to upload.")
    for start in range(0, len(documents), UPLOAD_BATCH_SIZE):
        batch = documents[start : start + UPLOAD_BATCH_SIZE]
        require_success(client.upload_documents(documents=batch), "upload")

    current_ids = {document["id"] for document in documents}
    indexed = client.search(search_text="*", select=["id"], top=MAX_LISTED_DOCUMENTS)
    stale = [{"id": result["id"]} for result in indexed if result["id"] not in current_ids]
    if stale:
        require_success(client.delete_documents(documents=stale), "remove")
    return len(stale)
