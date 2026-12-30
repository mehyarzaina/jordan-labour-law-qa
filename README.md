# Jordanian Labour Law Q&A Assistant (Arabic + English)

> A local assistant that answers questions about the Jordanian Labour Law **only from the law
> text**. It cites article numbers and says "I don't know" when the law doesn't cover a question.
>
> ⚠️ **This is not legal advice.**

_Status: in progress (step 8 of 9: Power BI preparation)._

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

6. Split the text into chunks (free, runs locally):
   ```powershell
   python -m scripts.chunk
   ```

7. Create the embeddings and the two search indexes (about $0.03 the first time):
   ```powershell
   python -m scripts.index
   ```
   Embeddings are cached in `data/processed/embeddings/`, so reruns only pay for changed text.

8. Start the app, then open http://localhost:8501:
   ```powershell
   python -m streamlit run app.py
   ```

## Chunking

Two strategies are built from the same cleaned text, so the evaluation can compare them:

| Strategy | How it splits |
|---|---|
| By article | One chunk per article, plus one per part of the annexed tables |
| By tokens | 500 tokens with a 50-token overlap; each chunk lists every article it touches |

- The script stops if articles 1 to 142 aren't all found, in order, in both languages.
- Neither PDF prints chapter headings. `src/chapters.json` was built from two published copies of
  the law (Mohamah.net and an ILO English translation), which agree on every article range.
- Arabic digits are converted to 0-9 so that both kinds of number match in search.
- Both languages use the effective dates printed in the English PDF. Article 33 is corrected to
  2007-05-01, the date Law No. 12 of 2007 took effect.

## Source documents

| File | Source | Pages | Latest amendment included |
|---|---|---|---|
| `labour_law_ar.pdf` | Qistas, copy dated 2025-07-24 | 76 | Law No. 10 of 2023, in force 2023-06-15 |
| `labour_law_en.pdf` | Jordanian Ministry of Labour | 66 | Articles effective 2023-06-15 |

Both contain the 142 articles plus annexed tables. The PDFs are not in this repository.

## Results

40 questions written from the law text, 20 Arabic and 20 English: 34 the law answers and 6 it
doesn't. None of them were used while building the app, and nothing was tuned on them afterwards.
Run in December 2026 with `gpt-4.1-mini` and `text-embedding-3-large`.

| Measure | By article (used by the app) | By tokens |
|---|---|---|
| Right article in the first result | 65% (22 of 34) | 68% (23 of 34) |
| Right article in the top 3 | 82% (28 of 34) | 88% (30 of 34) |
| Right article in the top 5 | **100%** (34 of 34) | 94% (32 of 34) |
| Answer cites the right article | **100%** (34 of 34) | 88% (30 of 34) |
| Refused when the law has no answer | 4 of 6 | 5 of 6 |
| Refused when the law has an answer | **0 of 34** | 2 of 34 |
| Median response time | 1.8 s | 2.1 s |
| Law text retrieved per question | **1,402 tokens** | 2,492 tokens |
| Average cost per question | **$0.0005** | $0.0009 |

- The app uses article chunks: every answer cited the right article, for about 40% less money.
- Token chunks rank slightly higher in the top 1 and 3, but often cover several articles, so a hit
  is easier to get and says less about which article matters.
- Token chunks also led to one wrong citation (Article 98 instead of 97) and one question the model
  said it couldn't answer although the text was there.
- Both strategies answered a question about unemployment benefit with Article 50, which is about
  temporary work stoppages. With article chunks, the other missed refusal explained that the
  percentage asked for isn't in the law.
- The test is small: one question is about 3 points in the first four rows, and 17 points in the
  refusal row. The questions weren't written by lawyers. "Cites the right article" doesn't check
  every word of the answer.

To run it again (about $0.06 and several minutes): `python -m eval.run_eval`. Scores are saved to
the `eval_runs` and `eval_results` tables in `data/logs.db`.

## Screenshots

<!-- TODO -->

## Indexing

- Each chunking strategy has its own Azure AI Search index: `labour-law-articles` and
  `labour-law-tokens`.
- Both support hybrid search: keyword search matches exact words, vector search matches meaning,
  and Azure merges the two rankings.
- Arabic and English text are in separate fields, so each gets its own language analyzer.
- Embeddings use `text-embedding-3-large` shortened to 1,536 dimensions.

## How an answer is made

1. The question's language is detected, and five articles in that language are retrieved with hybrid
   search. The three best meaning-only matches are always among them, because keyword search can
   push out the right article when the question uses other words than the law ("boss" for
   "employer").
2. If the best meaning-only score is below `REFUSAL_SCORE_THRESHOLD`, the app says "I don't know"
   without calling the chat model. The hybrid score isn't used for this: it only reflects rank, so
   it is just as high for questions the law doesn't cover.
3. Otherwise the model answers from those articles only and cites them, or refuses if they don't
   contain the answer. The threshold is low, so the model makes most of the refusals.
4. Citations of articles that weren't retrieved, and answers without a citation, are flagged.

Each question is answered on its own; the app doesn't remember earlier ones.

## Query log

Every question is saved to `data/logs.db`, a SQLite file that stays on your computer.

| Table | One row per | Contents |
|---|---|---|
| `queries` | Question | Time (UTC), question, language, answer, refusal and who refused (score or model), best score, cited articles, response time, tokens, estimated cost, error |
| `retrieved_chunks` | Article retrieved for a question | Position, chunk id, article numbers, hybrid score, meaning-only score |

- Failed questions are logged with their error; their tokens and cost are left empty.
- Costs are estimates from the `PRICE_...` settings in `.env`, not Azure's bill.
- If logging fails, the app shows a warning and still gives the answer.
- To start over, close the app and delete `data/logs.db`. This also deletes the evaluation scores.

## Dashboard

`python -m scripts.create_views` prepares the query log and evaluation scores for Power BI, as
SQLite views and as CSV files. [docs/power_bi_guide.md](docs/power_bi_guide.md) explains how to
load them and build the two pages.

## Limitations

- **It can answer a nearby question instead of refusing.** Asked in Arabic about pay after losing a
  job, it described pay during a temporary stoppage (Article 50). Always read the cited article.
- **The English translation can mislead.** Its Article 61 reads as if 21 days of annual leave need
  an agreement as well as five years of service. The Arabic requires only the five years.
- **Article 118 differs between the two PDFs.** The Arabic has the older wording (send the balance
  sheet by 1 April); the English has the 2010 wording (prepare statements within four months).
- The annexed injury and pension tables are extracted as plain text, so a percentage can be
  separated from its row. Answers based on them need checking against the PDF.

<!-- TODO: finish in step 9 -->

## Development

```powershell
pytest
ruff check .
```

## Disclaimer

This project is for learning and demonstration. It is **not legal advice**. Always check the
official law text or consult a qualified lawyer.
