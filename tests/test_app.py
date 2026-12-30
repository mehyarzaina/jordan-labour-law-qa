"""Tests that the Streamlit page shows answers, refusals and errors (no Azure calls)."""

import sqlite3
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

import src.answering
import src.config
from src.answering import Answer, QuestionError
from src.config import ConfigError
from src.retrieval import RetrievedChunk

CHUNK = RetrievedChunk(
    "en-article-61",
    [61],
    ["Article 61"],
    "Annual leave",
    [24],
    "2019-05-16",
    "Law <b>text</b>",
    0.03,
)


@pytest.fixture
def run_app(monkeypatch, tmp_path):
    def run(result=None, error=None, config_error=None):
        def fake_answer(*_):
            if error:
                raise error
            return result

        def fake_settings():
            if config_error:
                raise config_error
            return SimpleNamespace(
                refusal_score_threshold=0.55,
                price_chat_input_per_1m=0.4,
                price_chat_output_per_1m=1.6,
                price_embedding_per_1m=0.1,
            )

        st.cache_resource.clear()
        monkeypatch.setattr("src.logging_db.DB_PATH", tmp_path / "logs.db")
        monkeypatch.setattr("scripts.create_views.CSV_DIR", tmp_path / "power_bi")
        monkeypatch.setattr(src.config, "load_settings", fake_settings)
        monkeypatch.setattr(src.answering, "answer_question", fake_answer)
        monkeypatch.setattr(src.answering, "make_generator", lambda _: None)
        monkeypatch.setattr("src.indexing.make_embedder", lambda _: None)
        monkeypatch.setattr("src.retrieval.make_search_client", lambda _: None)
        app = AppTest.from_file("../app.py", default_timeout=20).run()
        return app.chat_input[0].set_value("How many days?").run()

    return run


def page_text(app) -> str:
    return "\n".join(element.value for element in [*app.markdown, *app.warning, *app.error])


def test_answer_shows_disclaimer_sources_and_escaped_article(run_app):
    app = run_app(Answer("q", "en", "14 days (Article 61)", False, 0.7, [CHUNK], [61], [], True))
    assert not app.exception
    assert "This is not legal advice" in page_text(app)
    assert "Sources: Article 61" in page_text(app)
    assert app.expander[0].label == "Article 61 - Annual leave"
    assert "Law &lt;b&gt;text&lt;/b&gt;" in page_text(app)


def test_refusal_shows_no_sources(run_app):
    app = run_app(Answer("q", "en", "I don't know.", True, 0.5, [CHUNK]))
    assert "know." in page_text(app)
    assert len(app.expander) == 0


def test_unverified_and_missing_citations_are_flagged(run_app):
    app = run_app(Answer("q", "en", "Article 99", False, 0.7, [CHUNK], [99], [99], True))
    assert "weren't retrieved: 99" in page_text(app)
    app = run_app(Answer("q", "en", "14 days", False, 0.7, [CHUNK]))
    assert "doesn't cite an article" in page_text(app)


def test_errors_are_shown_instead_of_crashing(run_app):
    app = run_app(error=QuestionError("Please type a question."))
    assert app.error[0].value == "Please type a question."
    app = run_app(config_error=ConfigError("Missing AZURE_SEARCH_KEY"))
    assert "Missing AZURE_SEARCH_KEY" in app.error[0].value


def test_input_unlocks_and_history_is_kept_after_each_answer(run_app):
    app = run_app(Answer("q", "en", "14 days (Article 61)", False, 0.7, [CHUNK], [61], [], True))
    assert not app.chat_input[0].disabled
    app = app.chat_input[0].set_value("Second question").run()
    assert "How many days?" in page_text(app)
    assert "Second question" in page_text(app)
    assert len(app.expander) == 2


def logged_rows(tmp_path) -> list[tuple]:
    connection = sqlite3.connect(tmp_path / "logs.db")
    rows = connection.execute("SELECT question, answer, error FROM queries").fetchall()
    connection.close()
    return rows


def test_answers_and_errors_are_logged_once(run_app, tmp_path):
    run_app(Answer("How many days?", "en", "14 days", False, 0.7, [CHUNK]))
    run_app(error=QuestionError("Too long."))
    assert logged_rows(tmp_path) == [
        ("How many days?", "14 days", None),
        ("How many days?", None, "Too long."),
    ]


def test_logging_failure_warns_but_still_shows_the_answer(run_app, monkeypatch):
    def broken_save(*_):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("src.logging_db.save_query", broken_save)
    app = run_app(Answer("q", "en", "14 days (Article 61)", False, 0.7, [CHUNK], [61], [], True))
    assert "14 days" in page_text(app)
    assert "could not be logged: database is locked" in page_text(app)


def test_power_bi_files_are_updated_after_each_question(run_app, tmp_path):
    run_app(Answer("How many days?", "en", "14 days", False, 0.7, [CHUNK]))
    text = (tmp_path / "power_bi" / "v_questions.csv").read_text(encoding="utf-8-sig")
    assert "How many days?" in text


def test_locked_power_bi_file_warns_but_keeps_the_answer_and_log(run_app, monkeypatch, tmp_path):
    def locked():
        raise PermissionError("v_questions.csv is in use")

    monkeypatch.setattr("scripts.create_views.update_power_bi_data", locked)
    app = run_app(Answer("How many days?", "en", "14 days", False, 0.7, [CHUNK]))
    assert "14 days" in page_text(app)
    assert "Power BI files could not be updated" in page_text(app)
    assert logged_rows(tmp_path) == [("How many days?", "14 days", None)]
