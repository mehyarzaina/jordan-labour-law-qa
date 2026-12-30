"""Tests for ingestion using a fake analyzer (no Azure calls)."""

import json

import pytest
from azure.ai.documentintelligence.models import AnalyzeResult
from azure.core.exceptions import HttpResponseError

from scripts.ingest import find_pdfs
from src.ingestion import IngestionError, ingest_pdf


def make_result(page_numbers: list[int], texts: list[str] | None = None) -> AnalyzeResult:
    texts = texts or [f"نص الصفحة {n}" for n in page_numbers]
    pages, paragraphs, offset = [], [], 0
    for number, text in zip(page_numbers, texts, strict=True):
        span = {"offset": offset, "length": len(text)}
        pages.append({"pageNumber": number, "spans": [span]})
        region = {"pageNumber": number, "polygon": []}
        paragraphs.append(
            {"role": "pageFooter", "content": text, "spans": [span], "boundingRegions": [region]}
        )
        offset += len(text) + 1
    return AnalyzeResult({"content": "\n".join(texts), "pages": pages, "paragraphs": paragraphs})


def http_error(message: str) -> HttpResponseError:
    error = HttpResponseError(message)
    error.status_code = 400
    return error


class FakeAnalyzer:
    """Behaves like the free tier for a PDF with `page_count` pages."""

    def __init__(self, page_count: int, fail_at: int | None = None):
        self.page_count = page_count
        self.fail_at = fail_at
        self.ranges: list[str] = []

    def __call__(self, pdf_bytes: bytes, page_range: str) -> AnalyzeResult:
        self.ranges.append(page_range)
        first, last = map(int, page_range.split("-"))
        if first == self.fail_at:
            raise http_error("some other problem")
        if first > self.page_count:
            raise http_error("The page range exceeds the number of pages in the document.")
        return make_result(list(range(first, min(last, self.page_count) + 1)))


@pytest.fixture
def pdf_path(tmp_path):
    path = tmp_path / "law.pdf"
    path.write_bytes(b"%PDF-1.7 fake")
    return path


@pytest.mark.parametrize("page_count", [1, 2, 3, 4])
def test_all_pages_are_saved_for_odd_and_even_counts(pdf_path, tmp_path, page_count):
    ingest_pdf(pdf_path, tmp_path, FakeAnalyzer(page_count))
    saved = json.loads((tmp_path / "law.json").read_text(encoding="utf-8"))
    assert saved["complete"] is True
    assert saved["file"] == "law.pdf"
    assert [page["page"] for page in saved["pages"]] == list(range(1, page_count + 1))
    assert saved["pages"][-1]["text"] == f"نص الصفحة {page_count}"
    assert saved["pages"][0]["paragraphs"] == [{"role": "pageFooter", "text": "نص الصفحة 1"}]


def test_finished_pdf_is_skipped(pdf_path, tmp_path):
    ingest_pdf(pdf_path, tmp_path, FakeAnalyzer(3))
    second = FakeAnalyzer(3)
    ingest_pdf(pdf_path, tmp_path, second)
    assert second.ranges == []


def test_interrupted_run_resumes_after_saved_pages(pdf_path, tmp_path):
    with pytest.raises(HttpResponseError, match="some other problem"):
        ingest_pdf(pdf_path, tmp_path, FakeAnalyzer(5, fail_at=3))
    second = FakeAnalyzer(5)
    document = ingest_pdf(pdf_path, tmp_path, second)
    assert second.ranges == ["3-4", "5-6"]
    assert len(document["pages"]) == 5


def test_replaced_pdf_is_extracted_again(pdf_path, tmp_path):
    ingest_pdf(pdf_path, tmp_path, FakeAnalyzer(3))
    pdf_path.write_bytes(b"%PDF-1.7 newer version")
    assert len(ingest_pdf(pdf_path, tmp_path, FakeAnalyzer(1))["pages"]) == 1


def test_blank_page_raises(pdf_path, tmp_path):
    with pytest.raises(IngestionError, match="Page 2 has no text"):
        ingest_pdf(pdf_path, tmp_path, lambda *_: make_result([1, 2], ["text", "  "]))


def test_wrong_page_numbers_raise(pdf_path, tmp_path):
    with pytest.raises(IngestionError, match="Expected pages"):
        ingest_pdf(pdf_path, tmp_path, lambda *_: make_result([1, 3]))


def test_file_that_is_not_a_pdf_raises(tmp_path):
    path = tmp_path / "law.pdf"
    path.write_bytes(b"")
    with pytest.raises(IngestionError, match="not a PDF"):
        ingest_pdf(path, tmp_path, FakeAnalyzer(1))


def test_missing_files_are_reported(tmp_path):
    with pytest.raises(IngestionError, match="No PDF files"):
        find_pdfs(tmp_path, [])
    with pytest.raises(IngestionError, match="nope.pdf"):
        find_pdfs(tmp_path, ["nope.pdf"])
