"""Split the extracted law text into chunks, by article and by token count.

Run from the project root, after scripts.ingest:
    python -m scripts.chunk

Writes data/processed/chunks/by_article.json and by_tokens.json. Runs locally, so it's free.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

from src.chunking import (
    ChunkingError,
    chunk_by_article,
    chunk_by_tokens,
    effective_dates,
    load_chapters,
    split_sections,
)

PROCESSED_DIR = Path("data/processed")
LANGUAGES = ("ar", "en")


def load_document(language: str) -> dict:
    path = PROCESSED_DIR / f"labour_law_{language}.json"
    if not path.exists():
        raise ChunkingError(f"{path} not found. Run python -m scripts.ingest first.")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not document["complete"]:
        raise ChunkingError(f"{path} is incomplete. Run python -m scripts.ingest to finish it.")
    return document


def save_chunks(name: str, chunks: list[dict]) -> None:
    path = PROCESSED_DIR / "chunks" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
    sizes = [chunk["token_count"] for chunk in chunks]
    print(f"{path}: {len(chunks)} chunks, {min(sizes)} to {max(sizes)} tokens each")


def build_all_chunks() -> tuple[list[dict], list[dict]]:
    chapters = load_chapters()
    documents = {language: load_document(language) for language in LANGUAGES}
    sections = {lang: split_sections(doc, lang) for lang, doc in documents.items()}
    dates = effective_dates(sections["en"])

    by_article, by_tokens = [], []
    for language in LANGUAGES:
        for section in sections[language]:
            section.effective_date = dates.get(section.article)
        source_file = documents[language]["file"]
        by_article += chunk_by_article(sections[language], source_file, chapters)
        by_tokens += chunk_by_tokens(sections[language], source_file, chapters)
    return by_article, by_tokens


def main() -> int:
    try:
        by_article, by_tokens = build_all_chunks()
        save_chunks("by_article", by_article)
        save_chunks("by_tokens", by_tokens)
    except requests.RequestException as exc:
        print(f"NETWORK ERROR: tiktoken could not download its vocabulary file: {exc}")
        return 1
    except (ChunkingError, OSError, json.JSONDecodeError) as exc:
        print(f"CHUNKING ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
