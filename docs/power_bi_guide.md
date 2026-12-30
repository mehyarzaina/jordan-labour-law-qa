# Power BI dashboard guide

Two pages: **Usage** (what people ask, how fast, how much it costs) and **Accuracy** (how the two
chunking strategies compare).

## 1. Prepare the data

Ask at least 20 questions in the app first, in both languages and over a few days. Don't type
private details: the dashboard shows the question text.

The app updates the dashboard data after every question. Only after running the evaluation, activate
the virtual environment from the README's setup steps and update it yourself:

```powershell
python -m scripts.create_views
```

Either way, you get four views in `data/logs.db` and a copy of each as a CSV file in `data/power_bi/`.

| View | One row per | Used on |
|---|---|---|
| `v_questions` | Question asked in the app | Usage |
| `v_cited_articles` | Article cited in an answer | Usage |
| `v_eval_results` | Evaluation question and strategy (latest run) | Accuracy |
| `v_eval_hits` | Covered evaluation question, strategy and top 1, 3 or 5 | Accuracy |

## 2. Load it into Power BI Desktop

### Option A: CSV files (recommended)

Nothing to install.

1. **Home > Get data > Text/CSV** and pick `v_questions.csv` in `data/power_bi/`.
2. Check that **File Origin** is `65001: Unicode (UTF-8)` and that Arabic looks right, then **Load**.
3. Repeat for the other three files.

### Option B: ODBC connection to SQLite

This needs the free SQLite ODBC driver by Christian Werner (`sqliteodbc_w64.exe`, from
www.ch-werner.de/sqliteodbc).

> **Security note:** as of December 2026 that site has no valid HTTPS certificate and we found no
> published checksum for the installer, so you can't confirm that the file is genuine. Option A
> gives the same data without that risk.

1. **Home > Get data > More > ODBC**, and choose **(None)** as the data source.
2. Under **Advanced options**, enter this connection string with your own path:
   `Driver={SQLite3 ODBC Driver};Database=C:\path\to\project\data\logs.db`
3. If asked to sign in, choose **Default or Custom** and leave the fields empty.
4. Select the four views. Numbers may arrive as text, so check their types in step 3.

Option B hasn't been tested in this project.

## 3. Check types and relationships

In **Table view**, select each column and check it under **Column tools**:

| Column | Data type | Format | Summarization |
|---|---|---|---|
| `asked_at` | Date/time | | |
| `asked_date` | Date | | |
| `cited_articles`, `expected_articles` | Text (a list like `59, 75` isn't one number) | | |
| `is_refused`, `is_hit`, `cites_right_article`, `wrongly_refused`, `correctly_refused` | Whole number | Percentage, set in the visual | Average |
| `response_seconds` | Decimal number | 1 decimal | Median, set in the visual |
| `cost_usd` | Decimal number | $, 4 decimals | Sum or Average, set in the visual |
| `question_id`, `article_number`, `top_k`, `hit_rank` | As detected | | Don't summarize |

The 0/1 columns work as rates: their average is the percentage of 1s.

In **Model view**, keep only one relationship: `v_questions[question_id]` (one) to
`v_cited_articles[question_id]` (many). Delete any others that Power BI added by itself.

## 4. Page 1: Usage

| Visual | Fields |
|---|---|
| Card: Questions | `v_questions[question_id]`, Count |
| Card: Refused | `is_refused`, Average, as a percentage |
| Card: Median response (s) | `response_seconds`, Median |
| Card: Total cost | `cost_usd`, Sum |
| Line chart: Questions per day | X: `asked_date` (choose the plain date, not Date Hierarchy). Y: `question_id`, Count |
| Donut: Language | Legend: `language`. Values: `question_id`, Count |
| Bar chart: Most cited articles | Y: `v_cited_articles[article]`. X: `v_cited_articles[question_id]`, Count. Filter `article`: Top N, 10, by count of `question_id` |
| Stacked bar: Outcome | Y: `language`. X: `question_id`, Count. Legend: `outcome` |
| Table: Questions | `asked_at`, `question`, `outcome`, `cited_articles`, `response_seconds` |
| Slicers | `asked_date` and `language`, both from `v_questions` |

Failed questions count as questions, but not in the refused percentage or the cost.

## 5. Page 2: Accuracy

Add a filter `strategy` = `By article` to each **card** only, because that's what the app uses. The
charts compare both strategies.

| Visual | Fields |
|---|---|
| Card: Cites the right article | `v_eval_results[cites_right_article]`, Average, % |
| Card: Right article in the top 5 | `v_eval_hits[is_hit]`, Average, %. Also filter `top_k` = 5 |
| Card: Wrongly refused | `v_eval_results[wrongly_refused]`, Average, % |
| Card: Correctly refused | `v_eval_results[correctly_refused]`, Average, % |
| Clustered column: Hit rate | X: `top_k_label`. Y: `is_hit`, Average, %. Legend: `strategy` |
| Bar: Cost per question | Y: `strategy`. X: `v_eval_results[cost_usd]`, Average |
| Bar: Response time | Y: `strategy`. X: `v_eval_results[response_seconds]`, Median |
| Clustered column: Accuracy by language | X: `v_eval_results[language]`. Y: `cites_right_article`, Average, %. Legend: `strategy` |
| Table: What went wrong | `strategy`, `question`, `expected_articles`, `cited_articles`, `verdict`. Filter `verdict` is not `Correct` |

Start the percentage axes at 0, so small differences don't look big. Add a text box: "40 questions
(34 covered by the law, 6 not). Small differences may be chance."

**Check your numbers.** For the December 2026 run you should see:

| | By article | By tokens |
|---|---|---|
| Cites the right article | 100% | 88% |
| Top 1 / 3 / 5 | 65% / 82% / 100% | 68% / 88% / 94% |
| Wrongly refused | 0% | 6% |
| Correctly refused | 67% | 83% |
| Rows in "What went wrong" | 2 | 5 |

## 6. Update it

Click **Home > Refresh**. The app has already updated the files, unless it showed a warning. If it
did, close any CSV file that is open in Excel and ask another question.

## Before you share it

- Add "Test data from the developer, not real users" to the Usage page.
- Read every question in the table before taking screenshots or recording the video.
- The `.pbix` file contains a copy of the data, so it stays out of Git.
