"""Extract the law PDFs in data/raw to JSON files in data/processed.

Run from the project root:
    python -m scripts.ingest                      # every PDF in data/raw
    python -m scripts.ingest labour_law_ar.pdf    # only this one

Finished PDFs are skipped and interrupted ones resume, so reruns don't waste free pages.
Run one copy at a time: the free tier allows about one request per second.
Cost: free on the F0 tier (500 pages a month). On S0, every page is billed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from azure.core.exceptions import AzureError

from scripts.check_services import describe_error
from src.config import ConfigError, load_settings
from src.ingestion import IngestionError, ingest_pdf, make_analyzer

RAW_DIR = Path("data/raw")
PROCESSED_DIR = Path("data/processed")


def find_pdfs(raw_dir: Path, names: list[str]) -> list[Path]:
    paths = [raw_dir / name for name in names] if names else sorted(raw_dir.glob("*.pdf"))
    if not paths:
        raise IngestionError(f"No PDF files in {raw_dir}.")
    missing = [path.name for path in paths if not path.is_file()]
    if missing:
        raise IngestionError(f"Not found in {raw_dir}: {', '.join(missing)}")
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract law PDFs to JSON.")
    parser.add_argument("files", nargs="*", help="PDF names in data/raw (default: all)")
    args = parser.parse_args()

    try:
        analyze = make_analyzer(load_settings())
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        for pdf_path in find_pdfs(RAW_DIR, args.files):
            ingest_pdf(pdf_path, PROCESSED_DIR, analyze)
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1
    except (IngestionError, OSError) as exc:
        print(f"INGESTION ERROR: {exc}")
        return 1
    except AzureError as exc:
        print(f"AZURE ERROR: {describe_error(exc)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
