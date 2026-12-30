"""Find the chunks of the law that best match a question."""

from __future__ import annotations

import re
from dataclasses import dataclass

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery

from src.config import Settings
from src.indexing import EmbedTexts, index_name

TOP_K = 5
# The best meaning-only matches are always kept among the top k.
VECTOR_KEPT = 3
# How many vector matches Azure considers before merging them with the keyword matches.
VECTOR_CANDIDATES = 50
RETURNED_FIELDS = ["id", "articles", "references", "title", "pages", "effective_date"]


@dataclass(frozen=True)
class RetrievedChunk:
    id: str
    articles: list[int]
    references: list[str]
    title: str
    pages: list[int]
    effective_date: str | None
    text: str
    # Hybrid score, or None if only the meaning-only search found this chunk.
    score: float | None
    # Meaning-only score, or None if this chunk isn't one of the best meaning-only matches.
    similarity: float | None = None

    @property
    def label(self) -> str:
        return " - ".join(filter(None, [", ".join(self.references), self.title]))


@dataclass(frozen=True)
class Retrieval:
    chunks: list[RetrievedChunk]
    # Best meaning-only score. The hybrid score only reflects rank, so it is just as high for
    # questions the law doesn't cover and can't be used to refuse them.
    best_similarity: float


def detect_language(question: str) -> str:
    """Return "ar" or "en", whichever script has more letters."""
    arabic = len(re.findall(r"[\u0600-\u06ff]", question))
    latin = len(re.findall(r"[A-Za-z]", question))
    return "ar" if arabic > latin else "en"


def make_search_client(settings: Settings, strategy: str = "by_article") -> SearchClient:
    return SearchClient(
        settings.search_endpoint,
        index_name(settings, strategy),
        AzureKeyCredential(settings.search_key),
    )


def to_chunk(
    result: dict, text_field: str, score: float | None, similarity: float | None
) -> RetrievedChunk:
    return RetrievedChunk(
        **{name: result[name] for name in RETURNED_FIELDS},
        text=result[text_field],
        score=score,
        similarity=similarity,
    )


def merge_results(
    hybrid: list[dict], vector: list[dict], text_field: str, top_k: int
) -> list[RetrievedChunk]:
    """Take the best hybrid results, but always keep every result in `vector`.

    Keyword search can push the right article out when the question uses other words than the
    law, such as "boss" for "employer".
    """
    scores = {result["id"]: result["@search.score"] for result in hybrid}
    similarities = {result["id"]: result["@search.score"] for result in vector}
    free_places = top_k - len(similarities)
    kept = []
    for result in hybrid:
        if result["id"] not in similarities:
            if free_places <= 0:
                continue
            free_places -= 1
        kept.append(result)
    kept += [result for result in vector if result["id"] not in scores]
    return [to_chunk(r, text_field, scores.get(r["id"]), similarities.get(r["id"])) for r in kept]


def retrieve(
    question: str, language: str, embed: EmbedTexts, client: SearchClient, top_k: int = TOP_K
) -> Retrieval:
    """Search in the question's language, by keyword and meaning together and by meaning alone."""
    text_field = f"text_{language}"
    shared_options = {
        "vector_queries": [
            VectorizedQuery(
                vector=embed([question])[0],
                k_nearest_neighbors=VECTOR_CANDIDATES,
                fields="embedding",
            )
        ],
        "filter": f"language eq '{language}'",
        "select": [*RETURNED_FIELDS, text_field],
        # The SDK doesn't resend POST requests after a dropped connection. A search only reads, so
        # it is safe to resend.
        "retry_on_methods": ["POST"],
    }
    hybrid = list(
        client.search(search_text=question, search_fields=[text_field], top=top_k, **shared_options)
    )
    vector = list(client.search(search_text=None, top=min(VECTOR_KEPT, top_k), **shared_options))
    best_similarity = max((result["@search.score"] for result in vector), default=0.0)
    return Retrieval(merge_results(hybrid, vector, text_field, top_k), best_similarity)
