"""Local chat app. Run from the project root: python -m streamlit run app.py"""

from __future__ import annotations

import html
import sqlite3
import time

import streamlit as st
from azure.core.exceptions import AzureError
from openai import OpenAIError

from scripts.check_services import describe_error
from scripts.create_views import update_power_bi_data
from src.answering import Answer, QuestionError, answer_question, make_generator
from src.config import ConfigError, load_settings
from src.indexing import make_embedder
from src.logging_db import DB_PATH, answer_record, error_record, prices_from, save_query
from src.retrieval import RetrievedChunk, make_search_client, retrieve

LABELS = {
    "ar": {
        "sources": "المواد المستند إليها",
        "retrieved": "النصوص التي تم العثور عليها",
        "pages": "الصفحات",
        "effective": "تاريخ السريان",
        "unverified": "تنبيه: الإجابة تذكر مواد لم يتم استرجاع نصها، تحقق منها في القانون",
        "uncited": "تنبيه: هذه الإجابة لا تذكر رقم المادة. تحقق منها في النصوص أدناه.",
        "article": "المادة",
    },
    "en": {
        "sources": "Sources",
        "retrieved": "Retrieved law text",
        "pages": "Pages",
        "effective": "In force since",
        "unverified": "Check these in the law: the answer cites articles that weren't retrieved",
        "uncited": "This answer doesn't cite an article. Check it against the text below.",
        "article": "Article",
    },
}


@st.cache_resource
def load_services():
    """Create the Azure clients once instead of on every interaction."""
    settings = load_settings()
    return settings, make_embedder(settings), make_search_client(settings), make_generator(settings)


def ask(question: str) -> Answer:
    settings, embed, search_client, generate = load_services()
    return answer_question(
        question,
        settings.refusal_score_threshold,
        lambda text, language: retrieve(text, language, embed, search_client),
        generate,
    )


def show_text(text: str, language: str) -> None:
    """Show plain text, right to left for Arabic."""
    direction = "rtl" if language == "ar" else "ltr"
    # Escaped because the text comes from a model and a PDF.
    body = html.escape(text).replace("\n", "<br>")
    st.markdown(
        f'<div dir="{direction}" style="text-align: start">{body}</div>', unsafe_allow_html=True
    )


def show_chunk(chunk: RetrievedChunk, language: str) -> None:
    labels = LABELS[language]
    with st.expander(chunk.label):
        details = f"{labels['pages']}: {', '.join(map(str, chunk.pages))}"
        if chunk.effective_date:
            details += f" | {labels['effective']}: {chunk.effective_date}"
        show_text(details, language)
        st.divider()
        show_text(chunk.text, language)


def show_answer(answer: Answer) -> None:
    labels = LABELS[answer.language]
    show_text(answer.text, answer.language)
    if answer.refused:
        return
    if answer.cited_articles:
        cited = ", ".join(f"{labels['article']} {n}" for n in answer.cited_articles)
        show_text(f"{labels['sources']}: {cited}", answer.language)
    if answer.unverified_articles:
        st.warning(f"{labels['unverified']}: {', '.join(map(str, answer.unverified_articles))}")
    if not answer.has_citation:
        st.warning(labels["uncited"])
    show_text(labels["retrieved"], answer.language)
    for chunk in answer.chunks:
        show_chunk(chunk, answer.language)


def answer_or_explain(question: str) -> Answer | str:
    """Return the answer, or a message that explains what went wrong. Log either one."""
    started = time.perf_counter()
    try:
        with st.spinner("Searching the law... / جارٍ البحث في القانون..."):
            result = ask(question)
    except QuestionError as exc:
        result = str(exc)
    except ConfigError as exc:
        result = f"Configuration problem: {exc}"
    except (AzureError, OpenAIError) as exc:
        result = f"Azure problem: {describe_error(exc)}"
    log_result(question, result, round((time.perf_counter() - started) * 1000))
    return result


def log_result(question: str, result: Answer | str, latency_ms: int) -> None:
    """Save the result. A logging problem is shown, but never costs the user their answer."""
    st.session_state.log_problem = None
    try:
        if isinstance(result, Answer):
            prices = prices_from(load_services()[0])
            save_query(answer_record(result, latency_ms, prices), result.chunks, DB_PATH)
        else:
            save_query(error_record(question, latency_ms, result), [], DB_PATH)
    except (sqlite3.Error, OSError) as exc:
        st.session_state.log_problem = f"This question could not be logged: {exc}"
        return
    try:
        update_power_bi_data()
    except (sqlite3.Error, OSError) as exc:
        st.session_state.log_problem = (
            "This question was logged, but the Power BI files could not be updated. Close them if "
            f"they are open in Excel. The next question will try again. ({exc})"
        )


def show_result(result: Answer | str) -> None:
    with st.chat_message("assistant"):
        if isinstance(result, Answer):
            show_answer(result)
        else:
            st.error(result)


def main() -> None:
    st.set_page_config(page_title="Jordanian Labour Law Q&A", page_icon="⚖️")
    st.title("Jordanian Labour Law Q&A")
    st.caption("اسأل عن قانون العمل الأردني بالعربية أو الإنجليزية")
    st.warning("This is not legal advice. / هذه ليست استشارة قانونية.")

    history = st.session_state.setdefault("history", [])
    for question, result in history:
        st.chat_message("user").write(question)
        show_result(result)

    if log_problem := st.session_state.get("log_problem"):
        st.warning(log_problem)

    # Sending a new question makes Streamlit restart the page, which would drop an unfinished
    # answer. So the input stays disabled until the current question is answered.
    pending = st.session_state.get("pending")
    st.chat_input(
        "Ask a question / اكتب سؤالك",
        key="question",
        disabled=pending is not None,
        on_submit=lambda: st.session_state.update(pending=st.session_state.question),
    )
    if pending is not None:
        st.chat_message("user").write(pending)
        history.append((pending, answer_or_explain(pending)))
        st.session_state.pending = None
        st.rerun()


if __name__ == "__main__":
    main()
