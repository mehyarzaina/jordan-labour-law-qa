"""The text and HTML of the welcome page. It is all fixed text, so nothing needs escaping."""

from __future__ import annotations

TITLES = {
    "en": "Answers from the Jordanian Labour Law",
    "ar": "إجابات من قانون العمل الأردني",
}
INTROS = {
    "en": "Ask about work in Jordan, such as leave, pay or notice. The app finds the articles that "
    "fit your question and answers from them.",
    "ar": "اسأل عن العمل في الأردن، مثل الإجازات أو الأجور أو الإشعار. يبحث التطبيق عن المواد "
    "المناسبة لسؤالك ويجيب منها.",
}
# Each fact has a short heading and a sentence, in English and then in Arabic.
FACTS = [
    (
        ("Sources", "Answers name the article they come from, and you can open its text to check."),
        ("المصادر", "تذكر الإجابات رقم المادة التي تستند إليها، ويمكنك فتح نصها للتحقق."),
    ),
    (
        (
            "Limits",
            "The app is built to say it doesn't know when the law doesn't cover your question.",
        ),
        ("الحدود", "صُمم التطبيق ليقول إنه لا يعرف عندما لا يغطي القانون سؤالك."),
    ),
    (
        ("Coverage", "It includes amendments up to 2023. It is not legal advice."),
        ("النطاق", "يشمل التعديلات حتى عام 2023، وهو ليس استشارة قانونية."),
    ),
    (
        (
            "Privacy",
            "Questions are sent to Azure and saved on this computer, so leave out private details.",
        ),
        ("الخصوصية", "تُرسل الأسئلة إلى Azure وتُحفظ على هذا الجهاز، فلا تكتب معلومات خاصة."),
    ),
]
REPOSITORY = "https://github.com/mehyarzaina/jordan-labour-law-qa"


def titles_html() -> str:
    return (
        f'<div class="hero-title" role="heading" aria-level="1">{TITLES["en"]}</div>'
        f'<div class="hero-title-ar" lang="ar" dir="rtl">{TITLES["ar"]}</div>'
    )


def example_html() -> str:
    """Show a real question, the app's answer and the law text it used."""
    return (
        '<div class="example">'
        '<div class="question">How long is maternity leave?</div>'
        '<div class="example-answer">Maternity leave is a total duration of ten weeks, with full '
        "pay. The period of leave after childbirth shall not be less than six weeks "
        "(Article 70).</div>"
        '<div class="example-law">'
        '<div class="example-law-title">Article 70 - Maternity leave</div>'
        "A working woman shall have the right to obtain <mark>full paid maternity leave</mark> "
        "before and after childbirth, with a total duration of <mark>ten weeks</mark>, provided "
        "that the period of leave after childbirth shall not be <mark>less than six weeks</mark>"
        "...</div></div>"
    )


def details_html() -> str:
    """Pair the English and Arabic text row by row, so both columns stay level."""
    rows = [
        '<div class="pair pair-intro">'
        f'<div>{INTROS["en"]}</div><div lang="ar" dir="rtl">{INTROS["ar"]}</div></div>'
    ]
    for (heading, text), (heading_ar, text_ar) in FACTS:
        rows.append(
            '<div class="pair">'
            f"<div><strong>{heading}</strong>{text}</div>"
            f'<div lang="ar" dir="rtl"><strong>{heading_ar}</strong>{text_ar}</div></div>'
        )
    return f'<div class="details">{"".join(rows)}</div>'


def footer_html() -> str:
    return (
        '<div class="site-footer"><span>Jordanian Labour Law No. 8 of 1996 and its amendments up '
        "to 2023. For learning and demonstration.</span>"
        f'<a href="{REPOSITORY}" target="_blank" rel="noopener">Source code on GitHub</a></div>'
    )
