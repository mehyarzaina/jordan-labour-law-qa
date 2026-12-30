"""Tests for both chunkers, using small made-up documents (no Azure calls)."""

import pytest

from src import chunking
from src.chunking import (
    ChunkingError,
    chunk_by_article,
    chunk_by_tokens,
    clean_paragraph,
    effective_dates,
    load_chapters,
    parse_arabic_heading,
    parse_english_heading,
    split_by_tokens,
    split_sections,
)

DATE = "(Effective date: 14/06/1996)"


@pytest.fixture(autouse=True)
def small_law(monkeypatch):
    """Pretend the law has 3 articles and 2 tables."""
    monkeypatch.setattr(chunking, "ARTICLE_COUNT", 3)
    monkeypatch.setattr(chunking, "TABLE_NAMES", {"ar": {1: "أ", 2: "ب"}, "en": {1: "A", 2: "B"}})


CHAPTERS = [
    {"number": 1, "first_article": 1, "last_article": 2, "ar": "تمهيد", "en": "Preliminary"},
    {"number": 2, "first_article": 3, "last_article": 3, "ar": "التفتيش", "en": "Inspection"},
]


def make_document(*pages: list[str]) -> dict:
    return {
        "file": "law.pdf",
        "complete": True,
        "pages": [
            {"page": number, "paragraphs": [{"role": "", "text": text} for text in texts]}
            for number, texts in enumerate(pages, start=1)
        ],
    }


def english_document() -> dict:
    return make_document(
        [
            "Labor Law",
            f"Article 1 Naming {DATE} وزارة",
            "First body.",
            f"Article 2 {DATE}",
            "a- One",
        ],
        ["b- Two", f"Article 3 Leave {DATE} Starts here", "Then continues.", "وزارة العمل"],
        ["Year: 1996", "Table No. 1 of 1996 - List", "Article (1)", "Anthrax"],
        ["Table No. 2 of 1996", "Thumb 15", "Article (2)", "Article (3)", "Knee 20"],
    )


@pytest.mark.parametrize(
    ("text", "number", "title"),
    [
        ("- المادة 61 الاجازات السنوية", 61, "الاجازات السنوية"),
        ("- المادة 10", 10, ""),
        ("شهادة الخدمة - المادة 30", 30, "شهادة الخدمة"),
        ("- المادة 1.5 إلغاء تسجيل النقابة", 105, "إلغاء تسجيل النقابة"),
    ],
)
def test_arabic_heading_layouts(text, number, title):
    heading = parse_arabic_heading(text)
    assert (heading.number, heading.title) == (number, title)


@pytest.mark.parametrize("text", ["مع مراعاة أحكام المادة (14) من هذا القانون", "المادة (95) من"])
def test_arabic_cross_reference_is_not_a_heading(text):
    assert parse_arabic_heading(text) is None


def test_english_heading_with_body_on_same_line():
    heading = parse_english_heading(f"Article 19 Duties {DATE} The worker shall:")
    assert (heading.number, heading.title) == (19, "Duties")
    assert heading.effective_date == "1996-06-14"
    assert heading.body == "The worker shall:"


def test_english_cross_reference_is_not_a_heading():
    assert parse_english_heading("Article 14 of this Law applies.") is None


def test_article_spanning_pages_is_one_section():
    article = split_sections(english_document(), "en")[1]
    assert article.text == "Article 2\na- One\nb- Two"
    assert article.pages == [1, 2]


def test_tables_are_not_labelled_as_articles():
    tables = split_sections(english_document(), "en")[3:]
    assert [(s.article, s.reference) for s in tables] == [
        (None, "Table 1"),
        (None, "Table 2"),
        (None, "Table 2"),
    ]
    # Text above the table title belongs to the table, not to the last article.
    assert "Year: 1996" in tables[0].text


def test_arabic_noise_and_end_notes_are_removed():
    document = make_document(
        [
            "- المادة ١ التسمية",
            "تاريخ السريان ١٤-٠٦-١٩٩٦",
            "نص ١٥ يوما",
            "٢ قسطاس للتقنيات",
            "٣/ ٣٩",
        ],
        [
            "- المادة ٢",
            "نص",
            "الإجازات - المادة ٣",
            "نص أخير",
            "٢٠٢٥/٠٧/٢٤",
            "المنشور في العدد ٤١١٣",
        ],
        ["بقية ملاحظة النشر"],
        ["جدول رقم ١ لسنة ١٩٩٦", "مرض"],
        ["جدول رقم ٢ لسنة ١٩٩٦", "اصابة"],
    )
    sections = split_sections(document, "ar")
    assert sections[0].text == "المادة 1 التسمية\nنص 15 يوما"
    assert sections[2].text == "المادة 3 الإجازات\nنص أخير"


def test_english_ocr_artifacts_are_removed():
    assert clean_paragraph("Leg fracture\n:selected:", "en") == "Leg fracture"
    assert clean_paragraph("Sortestrop loin, oltre, , en", "en") == ""


def test_missing_article_raises_and_is_named():
    document = make_document([f"Article 1 {DATE}", "x", f"Article 3 {DATE}", "y"])
    with pytest.raises(ChunkingError, match=r"Missing: \[2\]"):
        split_sections(document, "en")


def test_article_without_text_raises():
    document = english_document()
    document["pages"][0]["paragraphs"][2]["text"] = ""
    with pytest.raises(ChunkingError, match="No text under: Article 1"):
        split_sections(document, "en")


def test_article_chunk_metadata():
    chunk = chunk_by_article(split_sections(english_document(), "en"), "law.pdf", CHAPTERS)[2]
    assert chunk["id"] == "en-article-3"
    assert chunk["articles"] == [3]
    assert chunk["chapters"] == [2]
    assert chunk["chapter_titles"] == ["Inspection"]
    assert chunk["effective_date"] == "1996-06-14"
    assert chunk["source_file"] == "law.pdf"
    assert chunk["pages"] == [2]


def test_article_33_date_is_corrected():
    assert effective_dates([])[33] == "2007-05-01"


def test_token_windows_overlap_and_cover_all_text():
    text = " ".join(f"كلمة{i} word{i}" for i in range(300))
    windows = split_by_tokens(text, size=100, overlap=20)
    assert windows[0][0] == 0
    assert windows[-1][1] == len(text)
    for (_, end), (next_start, _) in zip(windows, windows[1:], strict=False):
        assert next_start < end
    words = set(text.split())
    assert all(set(text[a:b].split()) <= words for a, b in windows), "a word was cut in half"
    encoding = chunking.get_encoding()
    assert all(len(encoding.encode(text[a:b])) <= 102 for a, b in windows)


def test_token_windows_handle_text_without_spaces():
    text = "ا" * 500
    windows = split_by_tokens(text, size=50, overlap=10)
    assert windows[-1][1] == len(text)
    assert "".join(text[a:b] for a, b in windows).count("ا") >= 500


def test_short_text_is_one_window():
    assert split_by_tokens("short text", size=100, overlap=10) == [(0, 10)]


def test_overlap_must_be_smaller_than_size():
    with pytest.raises(ValueError, match="overlap"):
        split_by_tokens("text", size=10, overlap=10)


def test_token_chunks_list_every_article_they_touch():
    sections = split_sections(english_document(), "en")
    (chunk,) = chunk_by_tokens(sections, "law.pdf", CHAPTERS)
    assert chunk["articles"] == [1, 2, 3]
    assert chunk["references"] == ["Article 1", "Article 2", "Article 3", "Table 1", "Table 2"]
    assert chunk["chapters"] == [1, 2]

    chunks = chunk_by_tokens(sections, "law.pdf", CHAPTERS, size=8, overlap=0)
    for chunk in chunks:
        for article in (1, 2, 3):
            if f"Article {article}" in chunk["text"]:
                assert article in chunk["articles"]


def test_chapter_list_covers_the_real_law(monkeypatch):
    monkeypatch.setattr(chunking, "ARTICLE_COUNT", 142)
    assert len(load_chapters()) == 12


def test_chapter_gap_raises(tmp_path):
    path = tmp_path / "chapters.json"
    path.write_text('[{"first_article": 1, "last_article": 2}]', encoding="utf-8")
    with pytest.raises(ChunkingError, match="exactly once"):
        load_chapters(path)
