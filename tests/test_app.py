"""Tests that the Streamlit page shows answers, refusals and errors (no Azure calls)."""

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
def run_app(monkeypatch):
    def run(result=None, error=None, config_error=None):
        def fake_answer(*_):
            if error:
                raise error
            return result

        def fake_settings():
            if config_error:
                raise config_error
            return type("Settings", (), {"refusal_score_threshold": 0.62})()

        st.cache_resource.clear()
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
