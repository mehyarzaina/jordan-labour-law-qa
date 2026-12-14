# Jordanian Labour Law Q&A Assistant (Arabic + English)

> A local assistant that answers questions about the Jordanian Labour Law **only from the law
> text**. It cites article numbers and says "I don't know" when the law doesn't cover a question.
>
> ⚠️ **This is not legal advice.**

_Status: in progress (step 1 of 9: project setup)._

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

<!-- TODO: ingestion, indexing and run steps -->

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
