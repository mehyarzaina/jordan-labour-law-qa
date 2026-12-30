"""Score the assistant against questions with known answers, and save the scores to SQLite."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median

from src.answering import Answer
from src.chunking import get_encoding
from src.logging_db import LOCK_TIMEOUT_SECONDS, Prices, answer_record, refused_by

LANGUAGES = ("ar", "en")
HIT_LEVELS = (1, 3, 5)

# Rates are fractions from 0 to 1. They are empty when a run has no question of that kind.
SCHEMA = """
CREATE TABLE IF NOT EXISTS eval_runs (
    id INTEGER PRIMARY KEY,
    run_at TEXT NOT NULL,
    strategy TEXT NOT NULL,
    refusal_threshold REAL NOT NULL,
    questions INTEGER NOT NULL,
    errors INTEGER NOT NULL,
    hit_rate_at_1 REAL,
    hit_rate_at_3 REAL,
    hit_rate_at_5 REAL,
    citation_rate REAL,
    correct_refusal_rate REAL,
    wrong_refusal_rate REAL,
    avg_latency_ms REAL,
    median_latency_ms REAL,
    avg_context_tokens REAL,
    avg_cost_usd REAL,
    total_cost_usd REAL
);
CREATE TABLE IF NOT EXISTS eval_results (
    run_id INTEGER NOT NULL REFERENCES eval_runs (id),
    question_id TEXT NOT NULL,
    language TEXT NOT NULL,
    question TEXT NOT NULL,
    expected_articles TEXT NOT NULL,
    is_covered INTEGER NOT NULL,
    retrieved_articles TEXT,
    hit_rank INTEGER,
    cited_articles TEXT,
    cited_expected INTEGER,
    refused INTEGER,
    refused_by TEXT,
    best_similarity REAL,
    answer TEXT,
    latency_ms INTEGER,
    context_tokens INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimated_cost_usd REAL,
    error TEXT,
    PRIMARY KEY (run_id, question_id)
);
"""


class EvaluationError(Exception):
    """Raised when the evaluation can't give a meaningful score."""


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    language: str
    question: str
    # Empty when the law doesn't answer the question, so the assistant should refuse.
    expected_articles: list[int]


def load_questions(path: Path) -> list[EvalQuestion]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
        questions = [
            EvalQuestion(r["id"], r["language"], r["question"], r["expected_articles"])
            for r in rows
        ]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise EvaluationError(f"Can't read the questions in {path}: {exc!r}") from exc
    if not questions:
        raise EvaluationError(f"{path} has no questions.")
    if len({q.id for q in questions}) != len(questions):
        raise EvaluationError(f"{path} has repeated question ids.")
    if unknown := [q.id for q in questions if q.language not in LANGUAGES]:
        raise EvaluationError(f"Unknown language for {', '.join(unknown)}.")
    return questions


def hit_rank(expected: list[int], retrieved: list[list[int]]) -> int | None:
    """Return the position (from 1) of the first chunk that contains an expected article."""
    for position, articles in enumerate(retrieved, start=1):
        if set(expected) & set(articles):
            return position
    return None


def question_fields(question: EvalQuestion) -> dict:
    return {
        "question_id": question.id,
        "language": question.language,
        "question": question.question,
        "expected_articles": json.dumps(question.expected_articles),
        "is_covered": int(bool(question.expected_articles)),
    }


def score_answer(question: EvalQuestion, answer: Answer, latency_ms: int, prices: Prices) -> dict:
    retrieved = [chunk.articles for chunk in answer.chunks]
    expected = question.expected_articles
    log = answer_record(answer, latency_ms, prices)
    return {
        **question_fields(question),
        "retrieved_articles": json.dumps(retrieved),
        "hit_rank": hit_rank(expected, retrieved),
        "cited_articles": json.dumps(answer.cited_articles),
        "cited_expected": int(bool(set(expected) & set(answer.cited_articles))),
        "refused": int(answer.refused),
        "refused_by": refused_by(answer),
        "best_similarity": answer.best_similarity,
        "answer": answer.text,
        "latency_ms": latency_ms,
        # How much law text was retrieved. Bigger chunks make hits easier but cost more to read.
        "context_tokens": sum(len(get_encoding().encode(c.text)) for c in answer.chunks),
        "input_tokens": answer.input_tokens,
        "output_tokens": answer.output_tokens,
        "estimated_cost_usd": log["estimated_cost_usd"],
    }


def score_error(question: EvalQuestion, error: str) -> dict:
    return {**question_fields(question), "error": error}


def average(values: list[float]) -> float | None:
    return mean(values) if values else None


def summarize(results: list[dict]) -> dict:
    """Turn the results of one strategy into rates. Failed questions are counted, not scored."""
    scored = [r for r in results if not r.get("error")]
    if not scored:
        raise EvaluationError("Every question failed, so there is nothing to score.")
    covered = [r for r in scored if r["is_covered"]]
    uncovered = [r for r in scored if not r["is_covered"]]
    hit_rates = {
        f"hit_rate_at_{k}": average([int(0 < (r["hit_rank"] or 0) <= k) for r in covered])
        for k in HIT_LEVELS
    }
    return {
        "questions": len(results),
        "errors": len(results) - len(scored),
        **hit_rates,
        "citation_rate": average([r["cited_expected"] for r in covered]),
        "correct_refusal_rate": average([r["refused"] for r in uncovered]),
        "wrong_refusal_rate": average([r["refused"] for r in covered]),
        "avg_latency_ms": mean(r["latency_ms"] for r in scored),
        "median_latency_ms": median(r["latency_ms"] for r in scored),
        "avg_context_tokens": mean(r["context_tokens"] for r in scored),
        "avg_cost_usd": mean(r["estimated_cost_usd"] for r in scored),
        "total_cost_usd": sum(r["estimated_cost_usd"] for r in scored),
    }


def insert(connection: sqlite3.Connection, table: str, row: dict) -> int:
    # Table and column names come from this file, never from user input.
    placeholders = ", ".join(f":{name}" for name in row)
    sql = f"INSERT INTO {table} ({', '.join(row)}) VALUES ({placeholders})"
    return connection.execute(sql, row).lastrowid


def save_run(
    strategy: str, threshold: float, summary: dict, results: list[dict], db_path: Path
) -> int:
    """Save one strategy's summary and results together. Return the run's id."""
    run = {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "strategy": strategy,
        "refusal_threshold": threshold,
        **summary,
    }
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=LOCK_TIMEOUT_SECONDS)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        with connection:
            run_id = insert(connection, "eval_runs", run)
            for result in results:
                insert(connection, "eval_results", {"run_id": run_id, **result})
    return run_id
