# Jordanian Labour Law Q&A Assistant (Arabic + English)

> A local assistant that answers questions about the Jordanian Labour Law **only from the law
> text**. It cites article numbers and says "I don't know" when the law doesn't cover a question.
>
> ⚠️ **This is not legal advice.**

_Status: in progress (step 2 of 9: ingestion)._

## Problem

<!-- TODO (step 9) -->

## Architecture

<!-- TODO (step 9): Mermaid diagram -->

## Tech stack

- Python 3.11+
- Azure AI Document Intelligence (layout model)
- Azure OpenAI (embedding model and chat model)
- Azure AI Search (Free tier, hybrid search)
- Streamlit
- SQLite
- Power BI Desktop

## Setup

1. Create the Azure resources: see [docs/azure_setup.md](docs/azure_setup.md).
2. Create a virtual environment and install the dependencies:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   If the project sits in a synced folder (OneDrive, Dropbox), create the venv outside it,
   e.g. `python -m venv $env:USERPROFILE\.venvs\labour-law-qa`, to avoid syncing thousands of files.
3. Copy `.env.example` to `.env` and fill in your values.
4. Check the keys: `python -m scripts.check_services`

5. Save the law PDFs in `data/raw/` as `labour_law_ar.pdf` and `labour_law_en.pdf`, then extract
   their text to `data/processed/`:
   ```powershell
   python -m scripts.ingest
   ```
   It takes several minutes on the free tier. If it stops, run it again and it resumes. Don't run
   two copies at once: the free tier allows about one request per second.

<!-- TODO: indexing and run steps -->

## Source documents

| File | Source | Pages | Latest amendment included |
|---|---|---|---|
| `labour_law_ar.pdf` | Qistas, copy dated 2025-07-24 | 76 | Law No. 10 of 2023, in force 2023-06-15 |
| `labour_law_en.pdf` | Jordanian Ministry of Labour | 66 | Articles effective 2023-06-15 |

Both contain the 142 articles plus annexed tables. The PDFs are not in this repository.

## Results

<!-- TODO (step 7): evaluation table -->

## Screenshots

<!-- TODO -->

## Limitations

<!-- TODO -->

## Development

```powershell
pytest
ruff check .
```

## Disclaimer

This project is for learning and demonstration. It is **not legal advice**. Always check the
official law text or consult a qualified lawyer.
