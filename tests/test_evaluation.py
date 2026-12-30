"""Tests for the evaluation, without calling Azure."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from eval.run_eval import evaluate, pause_seconds, print_report
from src.answering import Answer, QuestionError
from src.evaluation import (
    EvalQuestion,
    EvaluationError,
    hit_rank,
    load_questions,
    save_run,
    score_answer,
    score_error,
    summarize,
)
from src.logging_db import Prices
from src.retrieval import RetrievedChunk, detect_language

PRICES = Prices(chat_input=0.40, chat_output=1.60, embedding=0.143)
COVERED = EvalQuestion("en-01", "en", "How many days?", [61])
UNCOVERED = EvalQuestion("en-02", "en", "Tax rate?", [])


def make_answer(retrieved: list[list[int]], cited=(), refused=False) -> Answer:
    chunks = [
        RetrievedChunk(str(i), articles, [], "", [1], None, "law text", 0.03, 0.7)
        for i, articles in enumerate(retrieved)
    ]
    return Answer("q", "en", "text", refused, 0.7, chunks, list(cited), [], True, 1000, 100)


def score(question=COVERED, latency=100, **answer) -> dict:
    return score_answer(question, make_answer(**answer), latency, PRICES)


@pytest.mark.parametrize(
    ("expected", "retrieved", "rank"),
    [
        ([61], [[61], [62]], 1),
        ([61], [[5], [], [60, 61]], 3),
        ([61, 7], [[5], [7]], 2),
        ([61], [[5]], None),
        ([], [[5]], None),
        ([61], [], None),
    ],
)
def test_hit_rank(expected, retrieved, rank):
    assert hit_rank(expected, retrieved) == rank


def test_summary_rates():
    summary = summarize(
        [
            score(retrieved=[[61]], cited=[61], latency=100),
            score(retrieved=[[1], [61]], cited=[1], latency=200),
            score(retrieved=[[1], [2], [3], [61]], refused=True, latency=600),
            score(retrieved=[[1]], cited=[1], latency=100),
            score(UNCOVERED, retrieved=[[1]], refused=True, latency=100),
            score(UNCOVERED, retrieved=[[1]], cited=[1], latency=100),
        ]
    )
    assert summary["hit_rate_at_1"] == 0.25
    assert summary["hit_rate_at_3"] == 0.5
    assert summary["hit_rate_at_5"] == 0.75
    assert summary["citation_rate"] == 0.25
    assert summary["wrong_refusal_rate"] == 0.25
    assert summary["correct_refusal_rate"] == 0.5
    assert summary["avg_latency_ms"] == 200
    assert summary["median_latency_ms"] == 100
    assert summary["total_cost_usd"] == pytest.approx(6 * summary["avg_cost_usd"])


def test_failed_questions_are_counted_but_not_scored():
    summary = summarize([score(retrieved=[[61]], cited=[61]), score_error(COVERED, "timeout")])
    assert (summary["questions"], summary["errors"]) == (2, 1)
    assert summary["hit_rate_at_1"] == 1
    assert summary["correct_refusal_rate"] is None


def test_summary_needs_at_least_one_scored_question():
    with pytest.raises(EvaluationError, match="Every question failed"):
        summarize([score_error(COVERED, "timeout")])


def test_run_is_saved_with_its_results(tmp_path):
    db_path = tmp_path / "logs.db"
    results = [score(retrieved=[[61]], cited=[61]), score_error(UNCOVERED, "timeout")]
    run_id = save_run("by_article", 0.55, summarize(results), results, db_path)
    with closing(sqlite3.connect(db_path)) as connection:
        run = connection.execute("SELECT strategy, hit_rate_at_1, errors FROM eval_runs").fetchall()
        rows = connection.execute(
            "SELECT run_id, question_id, hit_rank, error FROM eval_results ORDER BY question_id"
        ).fetchall()
    assert run == [("by_article", 1.0, 1)]
    assert rows == [(run_id, "en-01", 1, None), (run_id, "en-02", None, "timeout")]


def test_evaluate_continues_after_a_failed_question(monkeypatch):
    def ask(question):
        if question == COVERED.question:
            raise QuestionError("blocked")
        return make_answer([[1]], refused=True)

    class FakeSettings:
        price_chat_input_per_1m = price_chat_output_per_1m = price_embedding_per_1m = 1.0

    monkeypatch.setattr("eval.run_eval.make_ask", lambda *_: ask)
    monkeypatch.setattr("eval.run_eval.time.sleep", lambda _: None)
    results = evaluate(FakeSettings(), "by_article", [COVERED, UNCOVERED])
    assert results[0]["error"] == "blocked"
    assert results[1]["refused"] == 1


def test_pause_keeps_under_the_token_limit():
    assert pause_seconds(2000, 0) == pytest.approx(6.0)
    assert pause_seconds(2000, 4) == pytest.approx(2.0)
    assert pause_seconds(2000, 60) == 0
    assert pause_seconds(0, 0) == 0


def test_report_shows_missing_rates(capsys):
    print_report({"by_article": summarize([score(retrieved=[[61]], cited=[61])])})
    assert "n/a" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json", "Can't read"),
        ("[]", "no questions"),
        ('[{"id": "a"}]', "Can't read"),
        (json.dumps([dict(id="a", language="fr", question="q", expected_articles=[])]), "language"),
        (
            json.dumps([dict(id="a", language="en", question="q", expected_articles=[])] * 2),
            "repeated",
        ),
    ],
)
def test_bad_question_files_are_reported(tmp_path, content, message):
    path = tmp_path / "questions.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(EvaluationError, match=message):
        load_questions(path)


def test_real_questions_are_balanced_and_valid():
    questions = load_questions(Path("eval/questions.json"))
    for language in ("ar", "en"):
        group = [q for q in questions if q.language == language]
        assert len(group) == 20
        assert sum(not q.expected_articles for q in group) == 3
    assert all(detect_language(q.question) == q.language for q in questions)
    assert all(1 <= a <= 142 for q in questions for a in q.expected_articles)
