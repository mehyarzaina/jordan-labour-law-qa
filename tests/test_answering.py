"""Tests for the refusal rule and citation checks with fake services (no Azure calls)."""

import json
from http.client import RemoteDisconnected
from io import BytesIO

import pytest
import requests
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from urllib3.exceptions import ProtocolError

from src.answering import (
    MAX_QUESTION_LENGTH,
    REFUSALS,
    Completion,
    QuestionError,
    answer_question,
    build_messages,
    find_cited_articles,
)
from src.retrieval import Retrieval, RetrievedChunk, detect_language, retrieve


def make_chunk(article: int) -> RetrievedChunk:
    return RetrievedChunk(
        id=f"en-article-{article}",
        articles=[article],
        references=[f"Article {article}"],
        title="Annual leave",
        pages=[24],
        effective_date="2019-05-16",
        text=f"Article {article} Annual leave\nFourteen days.",
        score=0.03,
    )


class FakeModel:
    def __init__(self, reply: str = "Fourteen days (Article 61)."):
        self.reply = reply
        self.calls: list[list[dict]] = []

    def __call__(self, messages: list[dict]) -> Completion:
        self.calls.append(messages)
        return Completion(self.reply, input_tokens=100, output_tokens=10)


def ask(question="How much leave?", similarity=0.7, model=None, chunks=None, threshold=0.62):
    chunks = [make_chunk(61)] if chunks is None else chunks
    model = model or FakeModel()
    return answer_question(question, threshold, lambda *_: Retrieval(chunks, similarity), model)


def test_answer_has_citations_and_token_counts():
    answer = ask()
    assert not answer.refused
    assert answer.cited_articles == [61]
    assert answer.unverified_articles == []
    assert (answer.input_tokens, answer.output_tokens) == (100, 10)


@pytest.mark.parametrize(
    ("question", "language"), [("What is the tax rate?", "en"), ("ما هي ضريبة الدخل؟", "ar")]
)
def test_low_score_refuses_in_the_users_language_without_calling_the_model(question, language):
    model = FakeModel()
    answer = ask(question, similarity=0.61, model=model)
    assert answer.refused
    assert answer.text == REFUSALS[language]
    assert model.calls == []


def test_score_equal_to_the_threshold_is_answered():
    assert not ask(similarity=0.62).refused


def test_empty_search_result_refuses():
    model = FakeModel()
    assert ask(similarity=0.0, chunks=[], model=model, threshold=0.0).refused
    assert model.calls == []


@pytest.mark.parametrize("reply", ["NO_ANSWER", "NO_ANSWER.", ""])
def test_model_can_refuse_and_its_tokens_still_count(reply):
    answer = ask(model=FakeModel(reply))
    assert answer.refused
    assert answer.text == REFUSALS["en"]
    assert answer.input_tokens == 100


def test_citation_of_article_that_was_not_retrieved_is_flagged():
    answer = ask(model=FakeModel("See Article 61 and Article 99."))
    assert answer.unverified_articles == [99]


def test_answer_without_citation_is_flagged():
    assert not ask(model=FakeModel("Fourteen days.")).has_citation
    assert ask(model=FakeModel("The share is half (Table 3).")).has_citation


@pytest.mark.parametrize("question", ["", "   ", "x" * (MAX_QUESTION_LENGTH + 1)])
def test_empty_and_very_long_questions_are_rejected(question):
    with pytest.raises(QuestionError):
        ask(question)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Fourteen days (Article 61). See article (62).", [61, 62]),
        ("Under Articles 28, 29 and 30, you may leave.", [28, 29, 30]),
        ("Article 61, 14 days per year", [61]),
        ("أربعة عشر يوما (المادة ٦١) وللمادة 62", [61, 62]),
        ("وفق المادتين 28 و 29", [28, 29]),
        ("Repeated (Article 61) (Article 61)", [61]),
        ("Fourteen days", []),
    ],
)
def test_find_cited_articles(text, expected):
    assert find_cited_articles(text) == expected


def test_prompt_contains_law_text_and_language():
    system, user = build_messages("كم يوم؟", "ar", [make_chunk(61), make_chunk(62)])
    assert "Answer in Arabic" in system["content"]
    assert "Article 61 Annual leave" in user["content"]
    assert "Article 62 Annual leave" in user["content"]
    assert user["content"].endswith("كم يوم؟")


@pytest.mark.parametrize(
    ("question", "language"),
    [
        ("How many days?", "en"),
        ("كم يوم؟", "ar"),
        ("شو يعني overtime بالقانون؟", "ar"),
        ("61?", "en"),
    ],
)
def test_detect_language(question, language):
    assert detect_language(question) == language


class FakeSearchClient:
    def __init__(self, hybrid: list[dict], vector: list[dict]):
        self.results = {True: hybrid, False: vector}
        self.calls: list[dict] = []

    def search(self, **options):
        self.calls.append(options)
        return self.results[options["search_text"] is not None]


def make_result(article: int, score: float) -> dict:
    return {
        "id": f"ar-article-{article}",
        "articles": [article],
        "references": [f"المادة {article}"],
        "title": "",
        "pages": [20],
        "effective_date": None,
        "text_ar": "نص",
        "@search.score": score,
    }


def search(hybrid: list[dict], vector: list[dict]) -> tuple[Retrieval, FakeSearchClient]:
    client = FakeSearchClient(hybrid, vector)
    return retrieve("سؤال", "ar", lambda texts: [[0.1]], client), client


def test_retrieve_uses_the_vector_score_and_language_field():
    result, client = search([make_result(61, 0.03)], [make_result(61, 0.71)])
    assert result.best_similarity == 0.71
    (chunk,) = result.chunks
    assert (chunk.text, chunk.label) == ("نص", "المادة 61")
    assert (chunk.score, chunk.similarity) == (0.03, 0.71)
    assert all(call["filter"] == "language eq 'ar'" for call in client.calls)


def test_best_vector_matches_are_kept_when_keyword_search_ranks_them_low():
    hybrid = [make_result(n, 0.03) for n in (1, 2, 3, 4, 5)]
    vector = [make_result(29, 0.59), make_result(2, 0.58), make_result(30, 0.57)]
    result, _ = search(hybrid, vector)
    # 1 and 3 are the best hybrid-only results; 4 and 5 make room for 29 and 30.
    assert [chunk.articles[0] for chunk in result.chunks] == [1, 2, 3, 29, 30]
    assert result.chunks[3].score is None
    assert result.chunks[3].similarity == 0.59


def test_order_is_unchanged_when_both_searches_agree():
    hybrid = [make_result(n, 0.03) for n in (1, 2, 3, 4, 5)]
    result, _ = search(hybrid, [make_result(n, 0.7) for n in (3, 1, 2)])
    assert [chunk.articles[0] for chunk in result.chunks] == [1, 2, 3, 4, 5]


def test_retrieve_with_no_results():
    result, _ = search([], [])
    assert result == Retrieval([], 0.0)


def test_search_is_sent_again_after_a_dropped_connection(monkeypatch):
    attempts = []

    def drop_first_connection(*_, **__):
        attempts.append(1)
        if len(attempts) == 1:
            dropped = RemoteDisconnected("Remote end closed connection without response")
            raise requests.ConnectionError(ProtocolError("Connection aborted.", dropped))
        reply = requests.Response()
        reply.status_code = 200
        reply.headers["Content-Type"] = "application/json"
        reply.raw = BytesIO(json.dumps({"value": [make_result(61, 0.7)]}).encode())
        return reply

    monkeypatch.setattr(requests.Session, "request", drop_first_connection)
    client = SearchClient("https://example.search.windows.net", "index", AzureKeyCredential("x"))
    result = retrieve("سؤال", "ar", lambda texts: [[0.1]], client)
    assert [chunk.articles for chunk in result.chunks] == [[61]]
    assert len(attempts) == 3  # one dropped, then the hybrid and the meaning-only search
