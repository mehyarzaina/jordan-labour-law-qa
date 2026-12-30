"""Tests that the Streamlit page shows answers, refusals and errors (no Azure calls)."""

import sqlite3
from dataclasses import replace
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
    def run(result=None, error=None, config_error=None, question="How many days?"):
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
        button(app, START).click().run()
        return app.chat_input[0].set_value(question).run()

    return run


START = "Start a chat / ابدأ المحادثة"


def button(app, label: str):
    return next(b for b in app.button if b.label == label)


def page_text(app) -> str:
    return "\n".join(element.value for element in [*app.markdown, *app.warning, *app.error])


def test_answer_shows_disclaimer_cited_article_and_escaped_text(run_app):
    app = run_app(Answer("q", "en", "14 days (Article 61)", False, 0.7, [CHUNK], [61], [], True))
    assert not app.exception
    assert "This is not legal advice" in page_text(app)
    assert [expander.label for expander in app.expander] == ["Article 61 - Annual leave"]
    assert "Law &lt;b&gt;text&lt;/b&gt;" in page_text(app)


def test_uncited_text_is_grouped_after_the_cited_article(run_app):
    others = [replace(CHUNK, id=f"en-article-{n}", articles=[n]) for n in (59, 60)]
    chunks = [others[0], CHUNK, others[1]]
    app = run_app(Answer("q", "en", "14 days (Article 61)", False, 0.7, chunks, [61], [], True))
    labels = [expander.label for expander in app.expander]
    assert labels == ["Article 61 - Annual leave", "Other text found (2)"]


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
    assert "Try a shorter or clearer one" in page_text(app)
    assert "Please type a question." in page_text(app)
    app = run_app(config_error=ConfigError("Missing AZURE_SEARCH_KEY"))
    assert "Something went wrong" in page_text(app)
    assert "Missing AZURE_SEARCH_KEY" in page_text(app)


def test_error_message_is_in_the_language_of_the_question(run_app):
    app = run_app(error=QuestionError("Too long."), question="كم يوم؟")
    assert "تعذّرت الإجابة" in page_text(app)


def test_question_text_is_escaped(run_app):
    app = run_app(Answer("q", "en", "I don't know.", True, 0.5, []), question="<b>Hi</b>")
    assert "&lt;b&gt;Hi&lt;/b&gt;" in page_text(app)


def test_example_question_is_asked_when_clicked(run_app):
    app = run_app(Answer("q", "en", "I don't know.", True, 0.5, []))
    button(app, "New chat").click().run()
    button(app, "How is overtime paid?").click().run()
    assert "How is overtime paid?" in page_text(app)
    assert "I don't know." in page_text(app)


def test_welcome_page_explains_the_app_and_opens_the_chat():
    app = AppTest.from_file("../app.py", default_timeout=20).run()
    assert "Answers from the Jordanian Labour Law" in page_text(app)
    assert "إجابات من قانون العمل الأردني" in page_text(app)
    assert "not legal advice" in page_text(app)
    assert "Article 70 - Maternity leave" in page_text(app)
    assert len(app.chat_input) == 0
    button(app, START).click().run()
    assert len(app.chat_input) == 1
    assert "Ask about your rights at work" in page_text(app)


def test_about_page_keeps_the_conversation(run_app):
    app = run_app(Answer("q", "en", "14 days", False, 0.7, [CHUNK]))
    button(app, "About").click().run()
    assert "14 days" not in page_text(app)
    button(app, START).click().run()
    assert "14 days" in page_text(app)


def test_new_chat_clears_the_screen_but_not_the_log(run_app, tmp_path):
    app = run_app(Answer("How many days?", "en", "14 days", False, 0.7, [CHUNK]))
    button(app, "New chat").click().run()
    assert "How many days?" not in page_text(app)
    assert "Ask about your rights at work" in page_text(app)
    assert button(app, "New chat").disabled
    assert logged_rows(tmp_path) == [("How many days?", "14 days", None)]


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
