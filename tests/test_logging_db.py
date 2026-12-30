"""Tests for the query log, using temporary databases."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from src.answering import Answer
from src.logging_db import (
    Prices,
    answer_record,
    error_record,
    estimate_cost,
    refused_by,
    save_query,
)
from src.retrieval import RetrievedChunk

PRICES = Prices(chat_input=0.40, chat_output=1.60, embedding=0.143)


def make_chunk(article: int, score: float | None = 0.03) -> RetrievedChunk:
    return RetrievedChunk(
        f"ar-article-{article}", [article], [f"المادة {article}"], "", [20], None, "نص", score, 0.7
    )


def make_answer(**changes) -> Answer:
    values = {
        "question": "كم يوم إجازة؟",
        "language": "ar",
        "text": "أربعة عشر يوماً (المادة 61)",
        "refused": False,
        "best_similarity": 0.66,
        "chunks": [make_chunk(61), make_chunk(29, score=None)],
        "cited_articles": [61],
        "input_tokens": 1000,
        "output_tokens": 100,
    }
    return Answer(**values | changes)


def read_rows(db_path, query: str) -> list[dict]:
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute(query)]


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "new_folder" / "logs.db"


def test_answer_is_saved_with_every_field(db_path):
    answer = make_answer()
    save_query(answer_record(answer, 1234, PRICES), answer.chunks, db_path)
    (row,) = read_rows(db_path, "SELECT * FROM queries")
    assert row["question"] == "كم يوم إجازة؟"
    assert row["answer"] == "أربعة عشر يوماً (المادة 61)"
    assert (row["language"], row["refused"], row["refused_by"]) == ("ar", 0, None)
    assert (row["latency_ms"], row["input_tokens"], row["output_tokens"]) == (1234, 1000, 100)
    assert json.loads(row["cited_articles"]) == [61]
    assert row["embedding_tokens"] > 0
    assert row["estimated_cost_usd"] == pytest.approx(0.00056, rel=0.01)
    assert row["error"] is None
    assert datetime.fromisoformat(row["asked_at"]).utcoffset().total_seconds() == 0


def test_retrieved_chunks_are_saved_in_order_and_linked(db_path):
    answer = make_answer()
    save_query(answer_record(answer, 1, PRICES), answer.chunks, db_path)
    second_id = save_query(answer_record(answer, 1, PRICES), answer.chunks, db_path)
    rows = read_rows(db_path, f"SELECT * FROM retrieved_chunks WHERE query_id = {second_id}")
    assert [(r["position"], r["chunk_id"], r["articles"]) for r in rows] == [
        (1, "ar-article-61", "[61]"),
        (2, "ar-article-29", "[29]"),
    ]
    assert [r["hybrid_score"] for r in rows] == [0.03, None]


def test_failed_question_is_saved_without_a_cost(db_path):
    save_query(error_record("How many days?", 50, "Azure problem"), [], db_path)
    (row,) = read_rows(db_path, "SELECT * FROM queries")
    assert (row["language"], row["error"]) == ("en", "Azure problem")
    assert row["refused"] is None
    assert row["estimated_cost_usd"] is None


def test_refused_by():
    assert refused_by(make_answer()) is None
    assert refused_by(make_answer(refused=True, input_tokens=0)) == "score"
    assert refused_by(make_answer(refused=True, input_tokens=900)) == "model"


def test_estimate_cost():
    assert estimate_cost(PRICES, 1_000_000, 0, 0) == pytest.approx(0.40)
    assert estimate_cost(PRICES, 0, 1_000_000, 0) == pytest.approx(1.60)
    assert estimate_cost(PRICES, 0, 0, 1_000_000) == pytest.approx(0.143)


def test_nothing_is_saved_if_the_chunks_fail(db_path):
    answer = make_answer()
    broken = [RetrievedChunk(None, [1], [], "", [], None, "", 0.1)]
    with pytest.raises(sqlite3.IntegrityError):
        save_query(answer_record(answer, 1, PRICES), broken, db_path)
    assert read_rows(db_path, "SELECT * FROM queries") == []


def test_question_text_cannot_change_the_database(db_path):
    question = "'); DROP TABLE queries; --"
    save_query(error_record(question, 1, "x"), [], db_path)
    assert read_rows(db_path, "SELECT question FROM queries") == [{"question": question}]
