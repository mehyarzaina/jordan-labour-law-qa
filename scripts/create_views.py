"""Prepare the query log and evaluation scores for Power BI.

The app does this after every question. Run it yourself after an evaluation, or if the app couldn't
update the files:
    python -m scripts.create_views

Creates the views in data/logs.db, for an ODBC connection, and saves a copy of each as a CSV file
in data/power_bi, for use without a driver. Free: it doesn't call Azure.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from src import evaluation, logging_db

VIEWS_PATH = Path("src/views.sql")
CSV_DIR = Path("data/power_bi")
VIEW_NAMES = ["v_questions", "v_cited_articles", "v_eval_results", "v_eval_hits"]


def create_views(connection: sqlite3.Connection) -> None:
    # The tables may not exist yet if the app or the evaluation has never been run.
    connection.executescript(logging_db.SCHEMA)
    connection.executescript(evaluation.SCHEMA)
    connection.executescript(VIEWS_PATH.read_text(encoding="utf-8"))


def on_one_line(value: object) -> object:
    # By default Power BI starts a new row at every line break, even inside quotes.
    return " ".join(value.split()) if isinstance(value, str) else value


def export_view(connection: sqlite3.Connection, view: str, folder: Path) -> int:
    """Save a view as a CSV file. Return how many rows it has."""
    # The name comes from VIEW_NAMES, never from user input.
    cursor = connection.execute(f"SELECT * FROM {view}")
    rows = cursor.fetchall()
    folder.mkdir(parents=True, exist_ok=True)
    # The "sig" marks the file as UTF-8, so that Arabic opens correctly in Excel and Power BI.
    with (folder / f"{view}.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([column[0] for column in cursor.description])
        writer.writerows([on_one_line(value) for value in row] for row in rows)
    return len(rows)


def update_power_bi_data() -> dict[str, int]:
    """Create the views and export them. Return the number of rows in each."""
    with closing(
        sqlite3.connect(logging_db.DB_PATH, timeout=logging_db.LOCK_TIMEOUT_SECONDS)
    ) as connection:
        create_views(connection)
        return {view: export_view(connection, view, CSV_DIR) for view in VIEW_NAMES}


def main() -> int:
    if not logging_db.DB_PATH.exists():
        print(f"{logging_db.DB_PATH} not found. Ask a question in the app first.")
        return 1
    try:
        counts = update_power_bi_data()
    except (sqlite3.Error, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1
    for view, count in counts.items():
        print(f"{view}: {count} rows")
    if not counts["v_questions"]:
        print("No questions logged yet, so the usage charts will be empty. Use the app first.")
    print(f"CSV copies are in {CSV_DIR.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
