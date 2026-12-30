"""Tests for the Power BI views and CSV export, using temporary databases."""

import csv
import sqlite3
from contextlib import closing

import pytest

from scripts import create_views as script
from src import evaluation, logging_db
from src.answering import Answer
from src.retrieval import RetrievedChunk

PRICES = logging_db.Prices(0.40, 1.60, 0.143)
CHUNK = RetrievedChunk("ar-article-61", [61], [], "", [24], None, "نص", 0.03, 0.7)


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "logs.db"
    monkeypatch.setattr(logging_db, "DB_PATH", path)
    monkeypatch.setattr(script, "CSV_DIR", tmp_path / "power_bi")
    return path


def make_answer(refused=False, cited=(), tokens=1000, language="ar") -> Answer:
    return Answer("سؤال", language, "نص", refused, 0.7, [CHUNK], list(cited), [], True, tokens, 50)


def log(db_path, result: Answer, **changes) -> None:
    record = logging_db.answer_record(result, 1500, PRICES) | changes
    logging_db.save_query(record, result.chunks, db_path)


def save_eval(db_path, strategy: str, *scored: tuple[list[int], Answer]) -> None:
    results = [
        evaluation.score_answer(
            evaluation.EvalQuestion(f"q{i}", "ar", "سؤال", expected), answer, 1000, PRICES
        )
        for i, (expected, answer) in enumerate(scored)
    ]
    evaluation.save_run(strategy, 0.55, evaluation.summarize(results), results, db_path)


def read_view(db_path, view: str) -> list[dict]:
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        script.create_views(connection)
        return [dict(row) for row in connection.execute(f"SELECT * FROM {view}")]


def test_questions_have_readable_outcomes(db_path):
    log(db_path, make_answer(cited=[61, 29]))
    log(db_path, make_answer(refused=True, tokens=0))
    log(db_path, make_answer(refused=True, language="en"))
    logging_db.save_query(logging_db.error_record("q", 10, "timeout"), [], db_path)
    rows = read_view(db_path, "v_questions")
    assert [row["outcome"] for row in rows] == [
        "Answered",
        "Refused by score",
        "Refused by model",
        "Failed",
    ]
    assert [row["is_refused"] for row in rows] == [0, 1, 1, None]
    assert [row["cited_articles"] for row in rows] == ["61, 29", None, None, None]
    assert [row["language"] for row in rows] == ["Arabic", "Arabic", "English", "English"]
    assert rows[0]["response_seconds"] == 1.5


def test_dates_are_in_jordan_time(db_path):
    log(db_path, make_answer(), asked_at="2026-12-30T22:30:00+00:00")
    (row,) = read_view(db_path, "v_questions")
    assert (row["asked_at"], row["asked_date"]) == ("2026-12-31 01:30:00", "2026-12-31")


def test_cited_articles_have_one_row_each(db_path):
    log(db_path, make_answer(cited=[61, 29]))
    log(db_path, make_answer(refused=True))
    logging_db.save_query(logging_db.error_record("q", 10, "timeout"), [], db_path)
    rows = read_view(db_path, "v_cited_articles")
    assert [(r["question_id"], r["article"]) for r in rows] == [
        (1, "Article 61"),
        (1, "Article 29"),
    ]


def test_eval_verdicts_and_latest_run_only(db_path):
    save_eval(db_path, "by_article", ([61], make_answer(refused=True)))
    save_eval(
        db_path,
        "by_article",
        ([61], make_answer(cited=[61])),
        ([61], make_answer(cited=[5])),
        ([61], make_answer(refused=True)),
        ([], make_answer(refused=True)),
        ([], make_answer(cited=[61])),
    )
    rows = read_view(db_path, "v_eval_results")
    assert [row["verdict"] for row in rows] == [
        "Correct",
        "Wrong or missing citation",
        "Wrongly refused",
        "Correct",
        "Should have refused",
    ]
    assert [row["correctly_refused"] for row in rows] == [None, None, None, 1, 0]
    assert [row["cites_right_article"] for row in rows] == [1, 0, 0, None, None]


def test_eval_hits_count_misses_and_skip_uncovered_questions(db_path):
    save_eval(
        db_path,
        "by_tokens",
        ([61], make_answer()),
        ([99], make_answer()),
        ([], make_answer(refused=True)),
    )
    rows = read_view(db_path, "v_eval_hits")
    assert [(r["question_id"], r["top_k_label"], r["is_hit"]) for r in rows] == [
        ("q0", "Top 1", 1),
        ("q0", "Top 3", 1),
        ("q0", "Top 5", 1),
        ("q1", "Top 1", 0),
        ("q1", "Top 3", 0),
        ("q1", "Top 5", 0),
    ]


def test_script_exports_arabic_csv_and_can_run_twice(db_path, capsys):
    log(db_path, make_answer(cited=[61]))
    assert script.main() == 0
    assert script.main() == 0
    path = script.CSV_DIR / "v_questions.csv"
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as file:
        (row,) = csv.DictReader(file)
    assert row["question"] == "سؤال"
    assert "v_questions: 1 rows" in capsys.readouterr().out


def test_script_explains_missing_data(db_path, capsys):
    assert script.main() == 1
    assert "not found" in capsys.readouterr().out
    save_eval(db_path, "by_article", ([61], make_answer()))
    assert script.main() == 0
    assert "No questions logged yet" in capsys.readouterr().out


def test_line_breaks_do_not_split_csv_rows(db_path):
    log(db_path, make_answer(cited=[61]), answer='First, "a"\n\nSecond\r\nThird')
    assert script.main() == 0
    text = (script.CSV_DIR / "v_questions.csv").read_text(encoding="utf-8-sig")
    assert len(text.splitlines()) == 2
    assert 'First, ""a"" Second Third' in text
