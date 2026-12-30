# Jordanian Labour Law Q&A Assistant (Arabic + English)

A local assistant that answers questions about the Jordanian Labour Law **only from the law text**,
in Arabic or English. It cites the article, shows the text it used, and says "I don't know" when it
can't find an answer in the law.

On a 40-question test, all 34 questions the law covers were answered with the right article cited.
It refused 4 of the 6 questions the law doesn't cover. [See the full results](#results).

> ⚠️ **This is not legal advice.** It is a learning project. Check the official law or ask a lawyer.

**Contents:** [Problem](#problem) · [Architecture](#architecture) · [Results](#results) ·
[Screenshots](#screenshots) · [Setup](#setup) · [Sources](#sources) · [How it works](#how-it-works) ·
[Dashboard](#dashboard) · [Limitations](#limitations)

## Problem

Workers and employers in Jordan often have simple questions: how much annual leave do I get, can I
be fired for complaining, how long is maternity leave? The answers are in a law of 142 articles,
written in formal language that rarely uses the words people ask with.

A general chatbot can answer from memory, but it may mix up countries, use an old version of the
law or invent an article. This project takes a stricter approach:

- **Only the law text:** the model is told to use nothing but the articles it is given.
- **Checkable:** every answer shows its sources, and citations that can't be verified are flagged.
- **Allowed to say no:** if the articles don't answer the question, the assistant should say so.
- **Measured:** accuracy, refusals, speed and cost are tested instead of assumed.

## Architecture

```mermaid
flowchart TB
    subgraph prepare["1. Prepare the law (once)"]
        pdf["Law PDFs<br/>Arabic and English"] --> ocr["Azure AI Document Intelligence<br/>text extraction"]
        ocr --> chunk["Chunking<br/>by article, by tokens"]
        chunk --> embed["Azure OpenAI<br/>embeddings"]
        embed --> index[("Azure AI Search<br/>two hybrid indexes")]
    end

    subgraph answer["2. Answer a question"]
        app["Streamlit app"] --> search["Hybrid search<br/>top 5 articles"]
        search --> check{"Relevant enough?"}
        check -- yes --> llm["Azure OpenAI chat model<br/>answers from the articles only"]
        check -- no --> refuse["I don't know"]
        llm -- not in the articles --> refuse
        llm --> cited["Answer with cited articles"]
    end

    subgraph measure["3. Measure"]
        db[("SQLite<br/>data/logs.db")] --> bi["Power BI dashboard"]
        test["40 test questions"] --> db
    end

    index --> search
    cited --> db
    refuse --> db
```

| Part | Tool |
|---|---|
| Text extraction | Azure AI Document Intelligence, layout model (free tier) |
| Embeddings and answers | Azure OpenAI: `text-embedding-3-large` and `gpt-4.1-mini` |
| Search | Azure AI Search (free tier) |
| App | Streamlit, running locally |
| Query log and scores | SQLite |
| Dashboard | Power BI Desktop |
| Language, tests and linting | Python 3.11+, pytest, ruff |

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

<!-- After adding each file to docs/images/, delete the arrows around its line. -->
<!-- ![Arabic answer with its cited article](docs/images/app_arabic.png) -->
<!-- ![A question the law doesn't cover](docs/images/app_refusal.png) -->
<!-- ![Usage dashboard](docs/images/dashboard_usage.png) -->
<!-- ![Accuracy dashboard](docs/images/dashboard_accuracy.png) -->

_Coming soon._

## Setup

The commands are for Windows PowerShell, run from the project folder. You need Python 3.11 or later
and an Azure subscription (Azure for Students works).

**Cost:** extraction and search fit the free tiers. Azure OpenAI bills per token: about $0.03 to
build the indexes, then about $0.0005 per question.

1. **Create the Azure resources.** Follow [docs/azure_setup.md](docs/azure_setup.md), which includes
   a budget alert.

2. **Install the project:**
   ```powershell
   python -m venv $env:USERPROFILE\.venvs\labour-law-qa
   & "$env:USERPROFILE\.venvs\labour-law-qa\Scripts\Activate.ps1"
   pip install -r requirements.txt
   ```
   The virtual environment is outside the project so that OneDrive or Dropbox doesn't sync its
   thousands of files. Run the second line again in every new terminal. If you see
   `No module named 'azure'`, that step was missed.

3. **Add your keys,** then check them. `.env` is ignored by Git; never commit it.
   ```powershell
   Copy-Item .env.example .env
   # Fill in the values in .env, then:
   python -m scripts.check_services
   ```

4. **Add the law.** Save the PDFs in `data/raw/` as `labour_law_ar.pdf` and `labour_law_en.pdf`
   (see [Sources](#sources)).

5. **Build the search indexes:**
   ```powershell
   python -m scripts.ingest   # extract the text (several minutes on the free tier)
   python -m scripts.chunk    # split it into articles (runs locally)
   python -m scripts.index    # create embeddings and upload them (about $0.03)
   ```
   If `ingest` stops, run it again and it resumes. Don't run two copies at once: the free tier
   allows about one request per second.

6. **Start the app,** then open http://localhost:8501:
   ```powershell
   python -m streamlit run app.py
   ```

Optional: `python -m eval.run_eval` repeats the evaluation. Run `python -m scripts.create_views`
afterwards to update the dashboard data.

## Sources

Every answer comes from these two copies of the Jordanian Labour Law (Law No. 8 of 1996 and its
amendments), and from nothing else:

| Language | File | Source | Pages | Latest amendment included |
|---|---|---|---|---|
| Arabic | `labour_law_ar.pdf` | [Qistas](https://qistas.com), copy dated 2025-07-24 | 76 | Law No. 10 of 2023, in force 2023-06-15 |
| English | `labour_law_en.pdf` | [Jordanian Ministry of Labour (PDF)](https://www.mol.gov.jo/ebv4.0/root_storage/en/eb_list_page/labor_law_no_8_of_1996.pdf) | 66 | Articles effective 2023-06-15 |

Both contain the 142 articles plus annexed tables. The PDFs are not in this repository.

Two more copies were used only to check which chapter each article belongs to, never to answer
questions:

- Arabic: [Mohamah.net](https://www.mohamah.net/law/?p=51432)
- English: an International Labour Organization translation, listed in the
  [ILO NATLEX database](https://natlex.ilo.org/dyn/natlex2/r/natlex/fe/details?p3_isn=45676)

## How it works

### Chunking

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

### Indexing

- Each chunking strategy has its own Azure AI Search index: `labour-law-articles` and
  `labour-law-tokens`.
- Both support hybrid search: keyword search matches exact words, vector search matches meaning,
  and Azure merges the two rankings.
- Arabic and English text are in separate fields, so each gets its own language analyzer.
- Embeddings use `text-embedding-3-large` shortened to 1,536 dimensions.

### How an answer is made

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

### Query log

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

After every question, the app updates the dashboard data (SQLite views and CSV files), so Power BI
only needs a click on **Refresh**. After an evaluation, run `python -m scripts.create_views`.
[docs/power_bi_guide.md](docs/power_bi_guide.md) explains how to load the data and build two pages:
usage and accuracy.

## Limitations

- **It can answer a nearby question instead of refusing.** Asked in Arabic about pay after losing a
  job, it described pay during a temporary stoppage (Article 50). Always read the cited article.
- **The English translation can mislead.** Its Article 61 reads as if 21 days of annual leave need
  an agreement as well as five years of service. The Arabic requires only the five years.
- **Article 118 differs between the two PDFs.** The Arabic has the older wording (send the balance
  sheet by 1 April); the English has the 2010 wording (prepare statements within four months).
- The annexed injury and pension tables are extracted as plain text, so a percentage can be
  separated from its row. Answers based on them need checking against the PDF.
- **The law may have changed.** The copies used here include amendments up to 2023. Later ones, and
  the regulations and instructions issued under the law, aren't included.
- **Wording matters.** A question phrased very differently from the law can miss the right article.
- **The test is small:** 40 questions, not reviewed by a lawyer.
- **It runs locally for one user.** It has no login or public hosting.
- **Questions are sent to your Azure resources** and saved in the local log, so don't include
  private details.

## Project structure

```
app.py          Streamlit app: welcome page and chat
src/            Extraction, chunking, search, answering, logging and evaluation code
scripts/        Commands for setup and dashboard data
eval/           Test questions and the evaluation command
tests/          Automated tests (no Azure calls)
static/         The app's styles and font
docs/           Azure setup, Power BI guide and images
data/           PDFs, extracted text and the query log (stays on your computer)
```

## Development

```powershell
python -m pytest
python -m ruff check .
```

## Credits

The app uses the [IBM Plex Sans Arabic](https://github.com/IBM/plex) font, under the
[SIL Open Font License](static/IBMPlexSansArabic-LICENSE.txt).

## Disclaimer

This project is for learning and demonstration. It is **not legal advice**, and it isn't affiliated
with the Jordanian Ministry of Labour. Always check the official law text or consult a qualified
lawyer.
