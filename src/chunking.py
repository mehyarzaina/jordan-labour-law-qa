"""Split the extracted law text into chunks, either by article or by token count."""

from __future__ import annotations

import json
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path

import tiktoken

ARTICLE_COUNT = 142
TABLE_NAMES = {
    "ar": {1: "الأمراض المهنية", 2: "الإصابات المهنية ونسب العجز", 3: "أنصبة المستحقين في المعاش"},
    "en": {
        1: "Occupational diseases",
        2: "Occupational injuries and disability percentages",
        3: "Pension entitlement shares",
    },
}
CHUNK_TOKENS = 500
OVERLAP_TOKENS = 50
# The tokenizer used by the text-embedding-3 models.
ENCODING_NAME = "cl100k_base"
CHAPTERS_PATH = Path(__file__).with_name("chapters.json")

# The English PDF says 01/07/2007 here. Law No. 12 of 2007 took effect on 2007-05-01.
EFFECTIVE_DATE_CORRECTIONS = {33: "2007-05-01"}

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
ARABIC_WORD = re.compile(r"\S*[\u0600-\u06ff]\S*")
# Stamps that OCR misread as text in the English PDF. Found by comparing the
# OCR result with the PDF's own text layer.
ENGLISH_ARTIFACTS = re.compile(
    r"Profil ing bare un iko, ami le dijo in je suis 1 \.|^Sortestrop loin, oltre, , en$"
    r"|^sufor$|\botor primabi, and and\.|^sepsis$"
)
# Document Intelligence adds these where it thinks it sees a checkbox.
CHECKBOX_MARK = re.compile(r":(?:un)?selected:")

# Lines the publisher added around the law text: branding, page numbers and print dates.
ARABIC_NOISE = re.compile(
    r"قسطاس|هذه الخاصية معدة|^\W*\d+\s*/\s*\d+\W*$|^\W*\d{4}/\d\d/\d\d\W*$|^الاردن$"
    r"|^\W*تاريخ السريان\s*[\d-]+\W*$"
)
# A publication note starts here and runs until the next heading.
ARABIC_END_NOTE = re.compile(r"^\W*المنشور في العدد")

TABLE_TITLE = {
    "ar": re.compile(r"^جدول رقم (\d) لسنة 1996"),
    "en": re.compile(r"^Table No\. (\d) of 1996"),
}
ARABIC_HEADING = re.compile(r"^\W*المادة (\d+(?:\.\d+)?)(?: (?P<after>.+))?$")
ARABIC_HEADING_TITLE_FIRST = re.compile(r"^(?P<before>.+) - المادة (\d+)$")
ENGLISH_HEADING = re.compile(
    r"^Article (\d+)\s*(?P<title>.*?)\s*\(Effective date: (\d\d)/(\d\d)/(\d{4})\)\s*(?P<body>.*)$",
    re.DOTALL,
)
ENGLISH_TABLE_HEADING = re.compile(r"^Article \((\d+)\)$")


class ChunkingError(Exception):
    """Raised when the text can't be split reliably."""


@dataclass
class Section:
    """One article of the law, or one numbered part of an annexed table."""

    language: str
    article: int | None = None
    table: int | None = None
    part: int | None = None
    title: str = ""
    effective_date: str | None = None
    lines: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"article-{self.article}" if self.article else f"table-{self.table}-{self.part}"

    @property
    def reference(self) -> str:
        article, table = {"ar": ("المادة", "الجدول"), "en": ("Article", "Table")}[self.language]
        # Table parts aren't cited: some part headings are missing or misplaced in the PDFs.
        return f"{article} {self.article}" if self.article else f"{table} {self.table}"

    @property
    def text(self) -> str:
        return "\n".join([f"{self.reference} {self.title}".strip(), *self.lines])


@dataclass(frozen=True)
class Heading:
    number: int
    title: str = ""
    effective_date: str | None = None
    body: str = ""


def parse_arabic_heading(text: str) -> Heading | None:
    if match := ARABIC_HEADING.match(text):
        # The Arabic zero looks like a dot, so OCR can read 105 as "1.5".
        return Heading(int(match[1].replace(".", "0")), (match["after"] or "").strip())
    if match := ARABIC_HEADING_TITLE_FIRST.match(text):
        return Heading(int(match[2]), match["before"].strip())
    return None


def parse_english_heading(text: str) -> Heading | None:
    if match := ENGLISH_HEADING.match(text):
        date = f"{match[5]}-{match[4]}-{match[3]}"
        return Heading(int(match[1]), match["title"], date, match["body"])
    if match := ENGLISH_TABLE_HEADING.match(text):
        return Heading(int(match[1]))
    return None


HEADING_PARSERS = {"ar": parse_arabic_heading, "en": parse_english_heading}


def clean_paragraph(text: str, language: str) -> str:
    """Normalize a paragraph, or return "" if it isn't part of the law."""
    text = CHECKBOX_MARK.sub("", text)
    if language == "en":
        # The English PDF has an Arabic ministry stamp on its pages.
        text = ENGLISH_ARTIFACTS.sub("", ARABIC_WORD.sub("", text))
        return re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+", " ", text.translate(ARABIC_DIGITS)).strip()
    return "" if ARABIC_NOISE.search(text) else text


def find_table_title(paragraphs: list[str], language: str) -> int | None:
    for text in paragraphs:
        if match := TABLE_TITLE[language].match(text):
            return int(match[1])
    return None


def new_table_part(language: str, table: int, part: int) -> Section:
    return Section(language, table=table, part=part, title=TABLE_NAMES[language][table])


def split_sections(document: dict, language: str) -> list[Section]:
    """Split an ingested document into articles and table parts, in document order."""
    sections: list[Section] = []
    current: Section | None = None
    in_end_note = False

    for page in document["pages"]:
        paragraphs = [clean_paragraph(p["text"], language) for p in page["paragraphs"]]
        # Every annexed table starts on a new page and opens with its part 1.
        if table := find_table_title(paragraphs, language):
            current = new_table_part(language, table, 1)
            sections.append(current)
            in_end_note = False

        for text in filter(None, paragraphs):
            heading = HEADING_PARSERS[language](text)
            if heading and not (current and current.table and heading.number == 1):
                if current and current.table:
                    current = new_table_part(language, current.table, heading.number)
                else:
                    current = Section(language, article=heading.number)
                sections.append(current)
            if heading:
                in_end_note = False
                current.title = heading.title or current.title
                current.effective_date = heading.effective_date
                text = heading.body
            elif ARABIC_END_NOTE.match(text):
                in_end_note = True
            if in_end_note or current is None:
                continue
            if text:
                current.lines.append(text)
            if page["page"] not in current.pages:
                current.pages.append(page["page"])

    # Two part headings can sit side by side in a table, which leaves the first one empty.
    sections = [s for s in sections if s.article or s.lines]
    check_sections(sections, language)
    return sections


def check_sections(sections: list[Section], language: str) -> None:
    """Stop if an article is missing, repeated, out of order or empty."""
    articles = [s.article for s in sections if s.article]
    expected = list(range(1, ARTICLE_COUNT + 1))
    if articles != expected:
        missing = sorted(set(expected) - set(articles))
        raise ChunkingError(
            f"[{language}] Expected articles 1 to {ARTICLE_COUNT} in order, found "
            f"{len(articles)}. Missing: {missing or 'none, but some are repeated or out of order'}."
        )
    if {s.table for s in sections if s.table} != set(TABLE_NAMES[language]):
        raise ChunkingError(f"[{language}] Expected tables {list(TABLE_NAMES[language])}.")
    empty = [s.reference for s in sections if not s.lines]
    if empty:
        raise ChunkingError(f"[{language}] No text under: {', '.join(empty)}.")


def effective_dates(english_sections: list[Section]) -> dict[int, str]:
    """Return each article's effective date.

    Only the English PDF prints the date inside the heading. In the Arabic text the dates can
    land beside the wrong article, so both languages use the English ones.
    """
    dates = {s.article: s.effective_date for s in english_sections if s.article}
    return dates | EFFECTIVE_DATE_CORRECTIONS


def load_chapters(path: Path = CHAPTERS_PATH) -> list[dict]:
    chapters = json.loads(path.read_text(encoding="utf-8"))
    covered = [n for c in chapters for n in range(c["first_article"], c["last_article"] + 1)]
    if covered != list(range(1, ARTICLE_COUNT + 1)):
        raise ChunkingError(f"{path.name} must cover articles 1 to {ARTICLE_COUNT} exactly once.")
    return chapters


def make_chunk(
    chunk_id: str, text: str, sections: list[Section], source_file: str, chapters: list[dict]
) -> dict:
    """Build a chunk record. Both chunkers use the same fields so they share one index."""
    language = sections[0].language
    articles = [s.article for s in sections if s.article]
    chunk_chapters = [
        c for c in chapters if any(c["first_article"] <= a <= c["last_article"] for a in articles)
    ]
    return {
        "id": chunk_id,
        "language": language,
        "articles": articles,
        "tables": sorted({s.table for s in sections if s.table}),
        "references": list(dict.fromkeys(s.reference for s in sections)),
        "title": sections[0].title if len(sections) == 1 else "",
        "chapters": [c["number"] for c in chunk_chapters],
        "chapter_titles": [c[language] for c in chunk_chapters],
        "effective_date": sections[0].effective_date if len(sections) == 1 else None,
        "source_file": source_file,
        "pages": sorted({page for s in sections for page in s.pages}),
        "token_count": len(get_encoding().encode(text)),
        "text": text,
    }


def get_encoding() -> tiktoken.Encoding:
    # tiktoken caches the encoding, and downloads it the first time it is used.
    return tiktoken.get_encoding(ENCODING_NAME)


def chunk_by_article(sections: list[Section], source_file: str, chapters: list[dict]) -> list[dict]:
    return [
        make_chunk(f"{s.language}-{s.key}", s.text, [s], source_file, chapters) for s in sections
    ]


def split_by_tokens(text: str, size: int, overlap: int) -> list[tuple[int, int]]:
    """Return (start, end) character positions of overlapping windows of up to `size` tokens."""
    if not 0 <= overlap < size:
        raise ValueError(f"overlap must be between 0 and size - 1, got {overlap} and {size}.")
    encoding = get_encoding()
    # Work with character positions: an Arabic letter can span two tokens, so decoding a
    # slice of tokens could produce broken letters.
    _, offsets = encoding.decode_with_offsets(encoding.encode(text))
    windows = []
    start = 0
    while start < len(text):
        last_token = bisect_left(offsets, start) + size
        if last_token >= len(offsets):
            windows.append((start, len(text)))
            break
        end = offsets[last_token]
        # Avoid cutting a word in half when there is a space to cut at.
        last_space = max(text.rfind(" ", start + 1, end), text.rfind("\n", start + 1, end))
        end = last_space if last_space > start else max(end, start + 1)
        windows.append((start, end))

        overlap_start = offsets[max(bisect_left(offsets, end) - overlap, 0)]
        next_space = re.compile(r"\s").search(text, overlap_start, end)
        next_start = next_space.end() if next_space else end
        start = next_start if next_start > start else end
    return windows


def chunk_by_tokens(
    sections: list[Section],
    source_file: str,
    chapters: list[dict],
    size: int = CHUNK_TOKENS,
    overlap: int = OVERLAP_TOKENS,
) -> list[dict]:
    """Split the same text by size, recording every article each chunk touches."""
    ends = []
    position = 0
    for section in sections:
        position += len(section.text) + 1
        ends.append(position)
    full_text = "\n".join(section.text for section in sections)

    chunks = []
    for number, (start, end) in enumerate(split_by_tokens(full_text, size, overlap), start=1):
        touched = [
            section
            for section, section_end in zip(sections, ends, strict=True)
            if section_end - 1 > start and section_end - len(section.text) - 1 < end
        ]
        chunk_id = f"{sections[0].language}-tokens-{number:03d}"
        text = full_text[start:end].strip()
        chunks.append(make_chunk(chunk_id, text, touched, source_file, chapters))
    return chunks
