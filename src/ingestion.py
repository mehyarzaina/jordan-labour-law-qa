"""Extract PDF text page by page with Azure AI Document Intelligence and save it as JSON."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import AnalyzeResult
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError

from src.config import Settings

LAYOUT_MODEL = "prebuilt-layout"
# The free (F0) tier analyzes at most 2 pages per request.
PAGES_PER_REQUEST = 2
REQUEST_TIMEOUT_SECONDS = 120
POLLING_SECONDS = 2
PAST_LAST_PAGE_MESSAGE = "page range exceeds"

AnalyzePages = Callable[[bytes, str], AnalyzeResult]


class IngestionError(Exception):
    """Raised when a PDF can't be read completely."""


def make_analyzer(settings: Settings) -> AnalyzePages:
    """Return a function that analyzes one page range of a PDF, e.g. "3-4"."""
    # The SDK itself retries network errors, throttling (429) and server errors.
    client = DocumentIntelligenceClient(
        settings.docintel_endpoint, AzureKeyCredential(settings.docintel_key), retry_total=5
    )

    def analyze(pdf_bytes: bytes, page_range: str) -> AnalyzeResult:
        poller = client.begin_analyze_document(
            LAYOUT_MODEL,
            pdf_bytes,
            content_type="application/octet-stream",
            pages=page_range,
            # Makes text offsets match Python string indexes, including Arabic diacritics.
            string_index_type="unicodeCodePoint",
            polling_interval=POLLING_SECONDS,
        )
        result = poller.result(timeout=REQUEST_TIMEOUT_SECONDS)
        if not poller.done():
            raise IngestionError(f"Pages {page_range} timed out. Run the command again to resume.")
        return result

    return analyze


def pages_from_result(result: AnalyzeResult) -> list[dict]:
    """Convert a service result to plain page records."""
    pages = []
    for page in result.pages:
        text = "".join(result.content[s.offset : s.offset + s.length] for s in page.spans).strip()
        if not text:
            raise IngestionError(f"Page {page.page_number} has no text.")
        paragraphs = [
            # Roles such as pageFooter let the chunking step drop headers and footers.
            {
                "role": str(p.role.value if hasattr(p.role, "value") else p.role or ""),
                "text": p.content,
            }
            for p in result.paragraphs or []
            if p.bounding_regions and p.bounding_regions[0].page_number == page.page_number
        ]
        pages.append({"page": page.page_number, "text": text, "paragraphs": paragraphs})
    return pages


def check_page_numbers(pages: list[dict], first_page: int) -> None:
    actual = [page["page"] for page in pages]
    expected = list(range(first_page, first_page + len(pages)))
    if actual != expected:
        raise IngestionError(f"Expected pages {expected}, but the service returned {actual}.")


def is_past_last_page(exc: HttpResponseError) -> bool:
    return exc.status_code == 400 and PAST_LAST_PAGE_MESSAGE in str(exc)


def save_document(document: dict, output_path: Path) -> None:
    # Write to a temporary file first, so an interruption can't leave half a JSON file.
    temporary_path = output_path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary_path.replace(output_path)


def load_or_start_document(pdf_path: Path, pdf_bytes: bytes, output_path: Path) -> dict:
    """Return saved progress for this exact PDF, or an empty document."""
    pdf_hash = hashlib.sha256(pdf_bytes).hexdigest()
    if output_path.exists():
        try:
            saved = json.loads(output_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise IngestionError(f"{output_path} is not valid JSON. Delete it and retry.") from exc
        if saved.get("sha256") == pdf_hash:
            return saved
    return {"file": pdf_path.name, "sha256": pdf_hash, "complete": False, "pages": []}


def ingest_pdf(
    pdf_path: Path,
    output_dir: Path,
    analyze: AnalyzePages,
    report: Callable[[str], None] = print,
) -> dict:
    """Extract every page of a PDF, saving after each request so a rerun can resume."""
    pdf_bytes = pdf_path.read_bytes()
    if not pdf_bytes.startswith(b"%PDF"):
        raise IngestionError(f"{pdf_path.name} is empty or not a PDF.")

    output_path = output_dir / f"{pdf_path.stem}.json"
    document = load_or_start_document(pdf_path, pdf_bytes, output_path)
    if document["complete"]:
        report(f"{pdf_path.name}: already done ({len(document['pages'])} pages), skipped.")
        return document

    while not document["complete"]:
        first_page = len(document["pages"]) + 1
        page_range = f"{first_page}-{first_page + PAGES_PER_REQUEST - 1}"
        try:
            new_pages = pages_from_result(analyze(pdf_bytes, page_range))
        except HttpResponseError as exc:
            if first_page == 1 or not is_past_last_page(exc):
                raise
            new_pages = []
        check_page_numbers(new_pages, first_page)
        if first_page == 1 and not new_pages:
            raise IngestionError(f"The service found no pages in {pdf_path.name}.")

        document["pages"] += new_pages
        document["complete"] = len(new_pages) < PAGES_PER_REQUEST
        save_document(document, output_path)
        report(f"{pdf_path.name}: {len(document['pages'])} pages saved")
    return document
