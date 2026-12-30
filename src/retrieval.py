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
    score: float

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


def retrieve(
    question: str, language: str, embed: EmbedTexts, client: SearchClient, top_k: int = TOP_K
) -> Retrieval:
    """Run a hybrid search in the question's language."""
    vector_query = VectorizedQuery(
        vector=embed([question])[0], k_nearest_neighbors=VECTOR_CANDIDATES, fields="embedding"
    )
    text_field = f"text_{language}"
    language_filter = f"language eq '{language}'"
    hybrid_results = client.search(
        search_text=question,
        search_fields=[text_field],
        vector_queries=[vector_query],
        filter=language_filter,
        select=[*RETURNED_FIELDS, text_field],
        top=top_k,
    )
    chunks = [
        RetrievedChunk(
            **{name: result[name] for name in RETURNED_FIELDS},
            text=result[text_field],
            score=result["@search.score"],
        )
        for result in hybrid_results
    ]
    best_match = client.search(
        search_text=None,
        vector_queries=[vector_query],
        filter=language_filter,
        select=["id"],
        top=1,
    )
    similarities = [result["@search.score"] for result in best_match]
    return Retrieval(chunks, max(similarities, default=0.0))
