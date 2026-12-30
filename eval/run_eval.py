"""Score both chunking strategies on eval/questions.json.

Run from the project root, after scripts.index:
    python -m eval.run_eval

Results go to the eval_runs and eval_results tables in data/logs.db.
Cost: about $0.05 to $0.10. Takes several minutes: it stays under the chat model's token limit,
because waiting for retries would make the response times look slower than they are.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

from azure.core.exceptions import AzureError
from openai import OpenAIError

from scripts.check_services import describe_error
from src.answering import MAX_ANSWER_TOKENS, Answer, QuestionError, answer_question, make_generator
from src.config import ConfigError, Settings, load_settings
from src.evaluation import (
    EvalQuestion,
    EvaluationError,
    load_questions,
    save_run,
    score_answer,
    score_error,
    summarize,
)
from src.indexing import INDEX_SUFFIXES, make_embedder
from src.logging_db import DB_PATH, prices_from
from src.retrieval import make_search_client, retrieve

QUESTIONS_PATH = Path("eval/questions.json")
# Just under the deployment's limit of 30,000 tokens per minute.
TOKENS_PER_MINUTE = 28_000

REPORT_ROWS = [
    ("Hit rate@1", "hit_rate_at_1", "{:.0%}"),
    ("Hit rate@3", "hit_rate_at_3", "{:.0%}"),
    ("Hit rate@5", "hit_rate_at_5", "{:.0%}"),
    ("Cites the expected article", "citation_rate", "{:.0%}"),
    ("Correct refusals", "correct_refusal_rate", "{:.0%}"),
    ("Wrong refusals", "wrong_refusal_rate", "{:.0%}"),
    ("Average response (ms)", "avg_latency_ms", "{:.0f}"),
    ("Median response (ms)", "median_latency_ms", "{:.0f}"),
    ("Law text retrieved (tokens)", "avg_context_tokens", "{:.0f}"),
    ("Average cost ($)", "avg_cost_usd", "{:.5f}"),
    ("Total cost ($)", "total_cost_usd", "{:.4f}"),
    ("Failed questions", "errors", "{}"),
]


def make_ask(settings: Settings, strategy: str):
    embed = make_embedder(settings)
    client = make_search_client(settings, strategy)
    generate = make_generator(settings)

    def ask(question: str) -> Answer:
        return answer_question(
            question,
            settings.refusal_score_threshold,
            lambda text, language: retrieve(text, language, embed, client),
            generate,
        )

    return ask


def pause_seconds(input_tokens: int, elapsed: float) -> float:
    """Return how long to wait so that the next question stays under the token limit."""
    # Azure counts the longest allowed answer against the limit, not the real one.
    needed = (input_tokens + MAX_ANSWER_TOKENS) / TOKENS_PER_MINUTE * 60 if input_tokens else 0
    return max(0.0, needed - elapsed)


def evaluate(settings: Settings, strategy: str, questions: list[EvalQuestion]) -> list[dict]:
    ask = make_ask(settings, strategy)
    prices = prices_from(settings)
    results = []
    for question in questions:
        started = time.perf_counter()
        try:
            answer = ask(question.question)
        except QuestionError as exc:
            results.append(score_error(question, str(exc)))
        except (AzureError, OpenAIError) as exc:
            results.append(score_error(question, describe_error(exc)))
        else:
            elapsed = time.perf_counter() - started
            results.append(score_answer(question, answer, round(elapsed * 1000), prices))
            time.sleep(pause_seconds(answer.input_tokens, elapsed))
        print_result(results[-1])
    return results


def print_result(result: dict) -> None:
    if result.get("error"):
        outcome = f"ERROR: {result['error']}"
    elif result["is_covered"]:
        outcome = f"rank {result['hit_rank']}, " + (
            "refused" if result["refused"] else f"cited {result['cited_articles']}"
        )
    else:
        outcome = "refused" if result["refused"] else "ANSWERED, should refuse"
    print(
        f"  {result['question_id']} expected {result['expected_articles']}: {outcome}", flush=True
    )


def print_report(summaries: dict[str, dict]) -> None:
    print("\n" + " " * 30 + "".join(f"{name:>14}" for name in summaries))
    for label, key, template in REPORT_ROWS:
        values = [summary[key] for summary in summaries.values()]
        cells = ["n/a" if value is None else template.format(value) for value in values]
        print(f"{label:<30}" + "".join(f"{cell:>14}" for cell in cells))


def main() -> int:
    try:
        settings = load_settings()
        questions = load_questions(QUESTIONS_PATH)
        summaries = {}
        for strategy in INDEX_SUFFIXES:
            print(f"{strategy}:", flush=True)
            results = evaluate(settings, strategy, questions)
            summaries[strategy] = summarize(results)
            save_run(
                strategy,
                settings.refusal_score_threshold,
                summaries[strategy],
                results,
                DB_PATH,
            )
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 1
    except EvaluationError as exc:
        print(f"EVALUATION ERROR: {exc}")
        return 1
    except (sqlite3.Error, OSError) as exc:
        print(f"DATABASE ERROR: could not save the results: {exc}")
        return 1
    print_report(summaries)
    if any(summary["errors"] for summary in summaries.values()):
        print("\nSome questions failed, so the scores leave them out. Run it again.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
