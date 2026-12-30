-- Clean, readable views for Power BI. Created by scripts/create_views.py.
-- Rates are left to Power BI: averaging a 0/1 column gives a percentage that still works after
-- filtering. Those columns are empty where they don't apply, so averages skip them.

DROP VIEW IF EXISTS v_questions;
CREATE VIEW v_questions AS
SELECT
    id AS question_id,
    -- Jordan has been on UTC+3 all year since 2022.
    datetime(asked_at, '+3 hours') AS asked_at,
    date(asked_at, '+3 hours') AS asked_date,
    question,
    CASE language WHEN 'ar' THEN 'Arabic' ELSE 'English' END AS language,
    CASE
        WHEN error IS NOT NULL THEN 'Failed'
        WHEN refused_by = 'score' THEN 'Refused by score'
        WHEN refused_by = 'model' THEN 'Refused by model'
        ELSE 'Answered'
    END AS outcome,
    refused AS is_refused,
    answer,
    -- "[61, 29]" becomes "61, 29".
    NULLIF(trim(cited_articles, '[]'), '') AS cited_articles,
    round(best_similarity, 3) AS best_similarity,
    round(latency_ms / 1000.0, 2) AS response_seconds,
    input_tokens,
    output_tokens,
    round(estimated_cost_usd, 6) AS cost_usd,
    error
FROM queries;

-- One row per article cited in an answer.
DROP VIEW IF EXISTS v_cited_articles;
CREATE VIEW v_cited_articles AS
SELECT
    queries.id AS question_id,
    cited.value AS article_number,
    'Article ' || cited.value AS article
FROM queries, json_each(queries.cited_articles) AS cited
WHERE queries.refused = 0;

-- Results of the latest evaluation of each chunking strategy, one row per question.
DROP VIEW IF EXISTS v_eval_results;
CREATE VIEW v_eval_results AS
SELECT
    CASE runs.strategy WHEN 'by_article' THEN 'By article' ELSE 'By tokens' END AS strategy,
    results.question_id,
    CASE results.language WHEN 'ar' THEN 'Arabic' ELSE 'English' END AS language,
    results.question,
    CASE results.is_covered WHEN 1 THEN 'Yes' ELSE 'No' END AS law_has_answer,
    NULLIF(trim(results.expected_articles, '[]'), '') AS expected_articles,
    NULLIF(trim(results.cited_articles, '[]'), '') AS cited_articles,
    results.hit_rank,
    CASE WHEN results.is_covered THEN results.cited_expected END AS cites_right_article,
    CASE WHEN results.is_covered THEN results.refused END AS wrongly_refused,
    CASE WHEN NOT results.is_covered THEN results.refused END AS correctly_refused,
    CASE
        WHEN results.error IS NOT NULL THEN 'Failed'
        WHEN results.is_covered AND results.refused THEN 'Wrongly refused'
        WHEN results.is_covered AND NOT results.cited_expected THEN 'Wrong or missing citation'
        WHEN NOT results.is_covered AND NOT results.refused THEN 'Should have refused'
        ELSE 'Correct'
    END AS verdict,
    results.answer,
    round(results.latency_ms / 1000.0, 2) AS response_seconds,
    results.context_tokens,
    round(results.estimated_cost_usd, 6) AS cost_usd
FROM eval_results AS results
JOIN eval_runs AS runs ON runs.id = results.run_id
WHERE runs.id IN (SELECT max(id) FROM eval_runs GROUP BY strategy);

-- One row per covered question and cut-off (top 1, 3 and 5), ready for a column chart.
DROP VIEW IF EXISTS v_eval_hits;
CREATE VIEW v_eval_hits AS
SELECT
    results.strategy,
    results.language,
    results.question_id,
    levels.top_k,
    'Top ' || levels.top_k AS top_k_label,
    CASE WHEN results.hit_rank <= levels.top_k THEN 1 ELSE 0 END AS is_hit
FROM v_eval_results AS results
CROSS JOIN (SELECT 1 AS top_k UNION ALL SELECT 3 UNION ALL SELECT 5) AS levels
WHERE results.law_has_answer = 'Yes' AND results.verdict <> 'Failed';
