"""Local chat app. Run from the project root: python -m streamlit run app.py"""

from __future__ import annotations

import html
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import streamlit as st
from azure.core.exceptions import AzureError
from openai import OpenAIError

from scripts.check_services import describe_error
from scripts.create_views import update_power_bi_data
from src.answering import Answer, QuestionError, answer_question, make_generator
from src.config import ConfigError, load_settings
from src.indexing import make_embedder
from src.logging_db import DB_PATH, answer_record, error_record, prices_from, save_query
from src.retrieval import RetrievedChunk, detect_language, make_search_client, retrieve

STYLE_PATH = Path(__file__).parent / "static" / "chat.css"
EXAMPLES = [
    "كم مدة الإشعار قبل ترك العمل؟",
    "هل يوم الجمعة عطلة مدفوعة الأجر؟",
    "How is overtime paid?",
    "How long is maternity leave?",
]
ABOUT = {
    "en": {
        "title": "Answers from the Jordanian Labour Law",
        "intro": "Ask about work in Jordan, such as leave, pay or notice. The app finds the "
        "articles that fit your question and answers from them.",
        "points": [
            "Answers name the article they come from, and you can open its text to check.",
            "The app is built to say it doesn't know when the law doesn't cover your question.",
            "It includes amendments up to 2023. It is not legal advice.",
            "Questions are sent to Azure and saved on this computer, so leave out private details.",
        ],
    },
    "ar": {
        "title": "إجابات من قانون العمل الأردني",
        "intro": "اسأل عن العمل في الأردن، مثل الإجازات أو الأجور أو الإشعار. يبحث التطبيق عن "
        "المواد المناسبة لسؤالك ويجيب منها.",
        "points": [
            "تذكر الإجابات رقم المادة التي تستند إليها، ويمكنك فتح نصها للتحقق.",
            "صُمم التطبيق ليقول إنه لا يعرف عندما لا يغطي القانون سؤالك.",
            "يشمل التعديلات حتى عام 2023، وهو ليس استشارة قانونية.",
            "تُرسل الأسئلة إلى Azure وتُحفظ على هذا الجهاز، فلا تكتب معلومات خاصة.",
        ],
    },
}
LABELS = {
    "ar": {
        "searching": "جارٍ البحث في القانون...",
        "others": "نصوص أخرى تم العثور عليها",
        "pages": "الصفحات",
        "effective": "تاريخ السريان",
        "unverified": "تنبيه: الإجابة تذكر مواد لم يتم استرجاع نصها، تحقق منها في القانون",
        "uncited": "تنبيه: هذه الإجابة لا تذكر رقم المادة. تحقق منها في النصوص أدناه.",
        "question_problem": "تعذّرت الإجابة عن هذا السؤال. جرّب صياغة أقصر أو أوضح.",
        "service_problem": "حدثت مشكلة ولم تتم الإجابة عن سؤالك. حاول مرة أخرى.",
        "details": "تفاصيل المشكلة",
    },
    "en": {
        "searching": "Searching the law...",
        "others": "Other text found",
        "pages": "Pages",
        "effective": "In force since",
        "unverified": "Check these in the law: the answer cites articles that weren't retrieved",
        "uncited": "This answer doesn't cite an article. Check it against the text below.",
        "question_problem": "I couldn't answer this question. Try a shorter or clearer one.",
        "service_problem": "Something went wrong, so there's no answer yet. Please try again.",
        "details": "What went wrong",
    },
}


@dataclass(frozen=True)
class Problem:
    """Why a question got no answer."""

    language: str
    detail: str
    # True if the question itself was the problem, not the setup or a service.
    in_question: bool = False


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


def show_text(text: str, language: str, style: str) -> None:
    """Show plain text, right to left for Arabic, with a class from static/chat.css."""
    direction = "rtl" if language == "ar" else "ltr"
    # Escaped because the text comes from a user, a model or a PDF.
    body = html.escape(text, quote=False).replace("\n", "<br>")
    st.markdown(f'<div class="{style}" dir="{direction}">{body}</div>', unsafe_allow_html=True)


def show_question(question: str) -> None:
    show_text(question, detect_language(question), "question")


def show_law_text(chunk: RetrievedChunk, language: str) -> None:
    labels = LABELS[language]
    details = f"{labels['pages']}: {', '.join(map(str, chunk.pages))}"
    if chunk.effective_date:
        details += f" | {labels['effective']}: {chunk.effective_date}"
    show_text(details, language, "note")
    show_text(chunk.text, language, "law")


def show_sources(answer: Answer) -> None:
    """Show each cited article on its own, and the rest of the retrieved text in one section."""
    cited = [c for c in answer.chunks if set(c.articles) & set(answer.cited_articles)]
    others = [c for c in answer.chunks if c not in cited]
    for chunk in cited:
        with st.expander(chunk.label):
            show_law_text(chunk, answer.language)
    if others:
        with st.expander(f"{LABELS[answer.language]['others']} ({len(others)})"):
            for chunk in others:
                show_text(chunk.label, answer.language, "law-title")
                show_law_text(chunk, answer.language)


def show_answer(answer: Answer) -> None:
    labels = LABELS[answer.language]
    show_text(answer.text, answer.language, "answer")
    if answer.refused:
        return
    if answer.unverified_articles:
        articles = ", ".join(map(str, answer.unverified_articles))
        show_text(f"{labels['unverified']}: {articles}", answer.language, "flag")
    if not answer.has_citation:
        show_text(labels["uncited"], answer.language, "flag")
    show_sources(answer)


def show_problem(problem: Problem) -> None:
    labels = LABELS[problem.language]
    message = labels["question_problem" if problem.in_question else "service_problem"]
    show_text(message, problem.language, "answer")
    with st.expander(labels["details"]):
        show_text(problem.detail, "en", "note")


def answer_or_explain(question: str) -> Answer | Problem:
    """Return the answer, or what went wrong. Log either one."""
    language = detect_language(question)
    started = time.perf_counter()
    try:
        with (
            st.container(key=f"reply-{language}-waiting"),
            st.spinner(LABELS[language]["searching"]),
        ):
            result = ask(question)
    except QuestionError as exc:
        result = Problem(language, str(exc), in_question=True)
    except ConfigError as exc:
        result = Problem(language, f"Configuration problem: {exc}")
    except (AzureError, OpenAIError) as exc:
        result = Problem(language, f"Azure problem: {describe_error(exc)}")
    log_result(question, result, round((time.perf_counter() - started) * 1000))
    return result


def log_result(question: str, result: Answer | Problem, latency_ms: int) -> None:
    """Save the result. A logging problem is shown, but never costs the user their answer."""
    st.session_state.log_problem = None
    try:
        if isinstance(result, Answer):
            prices = prices_from(load_services()[0])
            save_query(answer_record(result, latency_ms, prices), result.chunks, DB_PATH)
        else:
            save_query(error_record(question, latency_ms, result.detail), [], DB_PATH)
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


def show_reply(number: int, result: Answer | Problem) -> None:
    with st.container(key=f"reply-{result.language}-{number}"):
        if isinstance(result, Answer):
            show_answer(result)
        else:
            show_problem(result)


def set_pending(question: str) -> None:
    st.session_state.pending = question


def clear_chat() -> None:
    """Empty the screen. The saved questions stay in the log."""
    st.session_state.history = []
    st.session_state.log_problem = None


def set_chat_open(is_open: bool) -> None:
    st.session_state.chat_open = is_open


def show_header() -> None:
    with st.container(
        key="header",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.markdown(
            '<div class="brand">Jordanian Labour Law<span>قانون العمل الأردني</span></div>',
            unsafe_allow_html=True,
            width="content",
        )
        if st.session_state.get("chat_open"):
            show_chat_buttons()


def show_chat_buttons() -> None:
    # Any click restarts the page, which would drop an answer that is on its way.
    busy = st.session_state.get("pending") is not None
    with st.container(horizontal=True, width="content"):
        st.button("About", type="tertiary", on_click=set_chat_open, args=[False], disabled=busy)
        has_messages = bool(st.session_state.get("history"))
        st.button("New chat", on_click=clear_chat, disabled=busy or not has_messages)


def show_about() -> None:
    """Explain the app in both languages, side by side."""
    with st.container(key="about"):
        for column, (language, about) in zip(
            st.columns(2, gap="large"), ABOUT.items(), strict=True
        ):
            with column:
                show_text(about["title"], language, "about-title")
                show_text(about["intro"], language, "answer")
        # Above the details, so it's visible without scrolling.
        st.button(
            "Start a chat / ابدأ المحادثة", type="primary", on_click=set_chat_open, args=[True]
        )
        for column, (language, about) in zip(
            st.columns(2, gap="large"), ABOUT.items(), strict=True
        ):
            with column:
                for point in about["points"]:
                    show_text(point, language, "about-point")


def show_welcome() -> None:
    show_text("Ask about your rights at work\nاسأل عن حقوقك في العمل", "en", "welcome")
    with st.container(horizontal=True):
        for example in EXAMPLES:
            st.button(example, on_click=set_pending, args=[example])


def show_input(disabled: bool) -> None:
    with st.bottom:
        st.chat_input(
            "Ask about the law / اسأل عن القانون",
            key="question",
            disabled=disabled,
            on_submit=lambda: set_pending(st.session_state.question),
        )
        st.markdown(
            '<div class="disclaimer">This is not legal advice. Check the article before you rely '
            "on it. / <bdi>هذه ليست استشارة قانونية.</bdi></div>",
            unsafe_allow_html=True,
        )


def main() -> None:
    st.set_page_config(page_title="Jordanian Labour Law", page_icon=":material/balance:")
    st.html(STYLE_PATH)
    show_header()
    if st.session_state.get("chat_open"):
        show_chat()
    else:
        show_about()


def show_chat() -> None:
    history = st.session_state.setdefault("history", [])
    pending = st.session_state.get("pending")
    # Always present, so the examples disappear at once instead of staying clickable while an
    # answer is on its way.
    welcome = st.empty()
    if not history and pending is None:
        with welcome.container():
            show_welcome()
    for number, (question, result) in enumerate(history):
        show_question(question)
        show_reply(number, result)

    if log_problem := st.session_state.get("log_problem"):
        st.warning(log_problem)

    # Sending a new question makes Streamlit restart the page, which would drop an unfinished
    # answer. So the input stays disabled until the current question is answered.
    show_input(disabled=pending is not None)
    if pending is not None:
        show_question(pending)
        history.append((pending, answer_or_explain(pending)))
        st.session_state.pending = None
        st.rerun()


if __name__ == "__main__":
    main()
