from __future__ import annotations

import csv
from datetime import datetime, timezone
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from features.vabanque_engine.question_flow import (
    GeneratedQuestion,
    QUESTION_COUNT,
    parse_generated_question,
)
from shared.config import DATA_DIR, DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "vabanque_saved_categories.sqlite3"
CSV_EXPORT_PATH = DATA_DIR / "vabanque_saved_categories.csv"
TABLE_NAME = "saved_categories"
QUESTION_COLUMNS = tuple(
    f"question_{level}" for level in range(1, QUESTION_COUNT + 1)
)
CSV_HEADERS = (
    "id",
    "category",
    "level_1_hierarchy",
    *QUESTION_COLUMNS,
    "saved_at",
)


@dataclass(frozen=True)
class SavedCategoryRecord:
    record_id: int
    category: str
    level_1_hierarchy: str
    questions: tuple[GeneratedQuestion, ...]
    saved_at: str


def load_saved_categories(
    database_path: Path = DATABASE_PATH,
) -> tuple[SavedCategoryRecord, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        return ()

    with sqlite3.connect(database_path) as connection:
        table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = ?",
            (TABLE_NAME,),
        ).fetchone()
        if table_exists is None:
            return ()

        rows = connection.execute(
            f"SELECT {', '.join(CSV_HEADERS)} "
            f"FROM {TABLE_NAME} ORDER BY id DESC"
        ).fetchall()

    records: list[SavedCategoryRecord] = []
    for row in rows:
        questions = tuple(
            parse_generated_question(str(row[index + 3]), index + 1)
            for index in range(QUESTION_COUNT)
        )
        records.append(
            SavedCategoryRecord(
                record_id=int(row[0]),
                category=str(row[1]),
                level_1_hierarchy=str(row[2]),
                questions=questions,
                saved_at=str(row[-1]),
            )
        )
    return tuple(records)


def save_category(
    category: str,
    level_1_hierarchy: str,
    questions: tuple[GeneratedQuestion, ...],
    *,
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_EXPORT_PATH,
) -> int:
    if not category.strip() or not level_1_hierarchy.strip():
        raise ValueError("Category and level-1 hierarchy are required.")
    if len(questions) != QUESTION_COUNT:
        raise ValueError("Exactly five questions are required.")
    if any(
        not isinstance(question, GeneratedQuestion)
        or not question.clue.strip()
        or not question.answer.strip()
        for question in questions
    ):
        raise ValueError("Each question must contain a clue and an answer.")

    database_path = Path(database_path)
    csv_path = Path(csv_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    saved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    question_values = tuple(
        json.dumps(question.as_dict(), ensure_ascii=False)
        for question in questions
    )
    insert_columns = ", ".join(
        ("category", "level_1_hierarchy", *QUESTION_COLUMNS, "saved_at")
    )
    placeholders = ", ".join("?" for _ in range(QUESTION_COUNT + 3))

    previous_csv = csv_path.read_bytes() if csv_path.is_file() else None
    connection = sqlite3.connect(database_path)
    temporary_csv: Path | None = None
    csv_replaced = False
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS saved_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                level_1_hierarchy TEXT NOT NULL,
                question_1 TEXT NOT NULL,
                question_2 TEXT NOT NULL,
                question_3 TEXT NOT NULL,
                question_4 TEXT NOT NULL,
                question_5 TEXT NOT NULL,
                saved_at TEXT NOT NULL
            )
            """
        )
        cursor = connection.execute(
            f"INSERT INTO {TABLE_NAME} ({insert_columns}) "
            f"VALUES ({placeholders})",
            (
                category.strip(),
                level_1_hierarchy.strip(),
                *question_values,
                saved_at,
            ),
        )
        rows = connection.execute(
            f"SELECT {', '.join(CSV_HEADERS)} FROM {TABLE_NAME} ORDER BY id"
        ).fetchall()
        temporary_csv = _write_csv_temp(csv_path, rows)
        os.replace(temporary_csv, csv_path)
        temporary_csv = None
        csv_replaced = True
        connection.commit()
        return int(cursor.lastrowid)
    except Exception:
        connection.rollback()
        if csv_replaced:
            if previous_csv is None:
                csv_path.unlink(missing_ok=True)
            else:
                csv_path.write_bytes(previous_csv)
        raise
    finally:
        connection.close()
        if temporary_csv is not None and temporary_csv.exists():
            temporary_csv.unlink()


def _write_csv_temp(
    csv_path: Path,
    rows: list[tuple[object, ...]],
) -> Path:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            dir=csv_path.parent,
            prefix=f"{csv_path.stem}-",
            suffix=".csv.tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            writer = csv.writer(temporary_file, lineterminator="\n")
            writer.writerow(CSV_HEADERS)
            writer.writerows(rows)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise
    assert temporary_path is not None
    return temporary_path
