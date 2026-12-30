"""Save every question and its result to a local SQLite database."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from src.answering import Answer
from src.chunking import get_encoding
from src.config import Settings
from src.retrieval import RetrievedChunk, detect_language

DB_PATH = Path("data/logs.db")
LOCK_TIMEOUT_SECONDS = 10
TOKENS_PER_PRICE_UNIT = 1_000_000

# Retrieved chunks have their own table, one row each, so Power BI can count and filter by
# article without splitting text.
SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY,
    asked_at TEXT NOT NULL,
    question TEXT NOT NULL,
    language TEXT NOT NULL,
    answer TEXT,
    refused INTEGER CHECK (refused IN (0, 1)),
    refused_by TEXT CHECK (refused_by IN ('score', 'model')),
    best_similarity REAL,
    cited_articles TEXT,
    latency_ms INTEGER NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    embedding_tokens INTEGER,
    estimated_cost_usd REAL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS retrieved_chunks (
    query_id INTEGER NOT NULL REFERENCES queries (id),
    position INTEGER NOT NULL,
    chunk_id TEXT NOT NULL,
    articles TEXT NOT NULL,
    hybrid_score REAL,
    similarity REAL,
    PRIMARY KEY (query_id, position)
);
"""


@dataclass(frozen=True)
class Prices:
    """US dollars per million tokens."""

    chat_input: float
    chat_output: float
    embedding: float


def prices_from(settings: Settings) -> Prices:
    return Prices(
        settings.price_chat_input_per_1m,
        settings.price_chat_output_per_1m,
        settings.price_embedding_per_1m,
    )


def estimate_cost(
    prices: Prices, input_tokens: int, output_tokens: int, embedding_tokens: int
) -> float:
    total = (
        input_tokens * prices.chat_input
        + output_tokens * prices.chat_output
        + embedding_tokens * prices.embedding
    )
    return total / TOKENS_PER_PRICE_UNIT


def refused_by(answer: Answer) -> str | None:
    """Tell whether the score threshold or the model refused."""
    if not answer.refused:
        return None
    return "model" if answer.input_tokens else "score"


def answer_record(answer: Answer, latency_ms: int, prices: Prices) -> dict:
    # Counted here because the embedding call doesn't return its token usage.
    embedding_tokens = len(get_encoding().encode(answer.question))
    return {
        "question": answer.question,
        "language": answer.language,
        "answer": answer.text,
        "refused": int(answer.refused),
        "refused_by": refused_by(answer),
        "best_similarity": answer.best_similarity,
        "cited_articles": json.dumps(answer.cited_articles),
        "latency_ms": latency_ms,
        "input_tokens": answer.input_tokens,
        "output_tokens": answer.output_tokens,
        "embedding_tokens": embedding_tokens,
        "estimated_cost_usd": estimate_cost(
            prices, answer.input_tokens, answer.output_tokens, embedding_tokens
        ),
    }


def error_record(question: str, latency_ms: int, error: str) -> dict:
    """Describe a question that failed. Its tokens and cost are unknown, so they stay empty."""
    return {
        "question": question,
        "language": detect_language(question),
        "latency_ms": latency_ms,
        "error": error,
    }


def save_query(record: dict, chunks: list[RetrievedChunk], db_path: Path) -> int:
    """Save one question and its retrieved chunks together. Return the new row's id."""
    record = {"asked_at": datetime.now(UTC).isoformat(timespec="seconds"), **record}
    columns = ", ".join(record)
    placeholders = ", ".join(f":{name}" for name in record)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=LOCK_TIMEOUT_SECONDS)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        # The inner "with" commits both inserts, or neither if one fails.
        with connection:
            query_id = connection.execute(
                f"INSERT INTO queries ({columns}) VALUES ({placeholders})", record
            ).lastrowid
            connection.executemany(
                "INSERT INTO retrieved_chunks VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (query_id, position, c.id, json.dumps(c.articles), c.score, c.similarity)
                    for position, c in enumerate(chunks, start=1)
                ],
            )
    return query_id
