from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile

from features.vabanque_engine.question_flow import (
    GeneratedQuestion,
    QUESTION_COUNT,
    parse_generated_question,
)
from features.vabanque_engine.saved_categories import (
    FORBIDDEN_CATEGORIES_COLUMN,
    ForbiddenCategoryRecord,
    normalize_forbidden_categories,
    parse_forbidden_categories,
    serialize_forbidden_categories,
)
from features.vabanque_engine_v2.config import ROUND_CATEGORY_COUNT
from services.ai import GPT_6_LUNA_MODEL, calculate_token_cost
from shared.config import DATA_DIR, DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "vabanque_saved_rounds.sqlite3"
CSV_EXPORT_PATH = DATA_DIR / "vabanque_saved_rounds.csv"
ROUND_TABLE_NAME = "saved_rounds"
CATEGORY_TABLE_NAME = "saved_round_categories"
QUESTION_COLUMNS = tuple(
    f"question_{number}" for number in range(1, QUESTION_COUNT + 1)
)
TOKEN_SUMMARY_COLUMNS = (
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "gpt_6_luna_cost_usd",
)
CSV_HEADERS = (
    "round_id",
    "saved_at",
    "category_position",
    "category",
    "level_1_hierarchy",
    *QUESTION_COLUMNS,
    *TOKEN_SUMMARY_COLUMNS,
    "token_usage_json",
    FORBIDDEN_CATEGORIES_COLUMN,
)


@dataclass(frozen=True)
class TokenUsageSummary:
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    gpt_6_luna_cost_usd: float | None


@dataclass(frozen=True)
class SavedRoundCategory:
    category: str
    level_1_hierarchy: str
    questions: tuple[GeneratedQuestion, ...]
    token_usage: tuple[dict[str, object], ...] = ()
    token_summary: TokenUsageSummary | None = None
    forbidden_categories: tuple[ForbiddenCategoryRecord, ...] = ()


@dataclass(frozen=True)
class SavedRoundRecord:
    record_id: int
    categories: tuple[SavedRoundCategory, ...]
    saved_at: str

    @property
    def token_usage_summary(self) -> TokenUsageSummary:
        return _summarize_token_usage(
            tuple(
                usage
                for category in self.categories
                for usage in category.token_usage
            )
        )


def load_saved_rounds(
    database_path: Path = DATABASE_PATH,
) -> tuple[SavedRoundRecord, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        return ()

    with sqlite3.connect(database_path) as connection:
        existing_tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if ROUND_TABLE_NAME not in existing_tables:
            return ()
        if CATEGORY_TABLE_NAME not in existing_tables:
            raise ValueError(
                "Saved-round inventory is missing its category table."
            )
        category_columns = {
            str(row[1])
            for row in connection.execute(
                f"PRAGMA table_info({CATEGORY_TABLE_NAME})"
            )
        }
        usage_columns = tuple(
            _column_or_default(category_columns, column)
            for column in (
                "token_usage_json",
                FORBIDDEN_CATEGORIES_COLUMN,
                "input_tokens",
                "output_tokens",
                "reasoning_tokens",
                "gpt_6_luna_cost_usd",
            )
        )
        rows = connection.execute(
            f"""
            SELECT rounds.id, rounds.saved_at, categories.category,
                   categories.level_1_hierarchy,
                   {", ".join(f"categories.{column}" for column in QUESTION_COLUMNS)},
                   {", ".join(usage_columns)}
            FROM {ROUND_TABLE_NAME} AS rounds
            JOIN {CATEGORY_TABLE_NAME} AS categories
              ON categories.round_id = rounds.id
            ORDER BY rounds.id DESC, categories.category_position
            """
        ).fetchall()

    grouped: dict[int, tuple[str, list[SavedRoundCategory]]] = {}
    for row in rows:
        record_id = int(row[0])
        saved_at = str(row[1])
        questions = tuple(
            parse_generated_question(str(row[index + 4]), index + 1)
            for index in range(QUESTION_COUNT)
        )
        token_usage = _parse_token_usage(row[9])
        forbidden_categories = parse_forbidden_categories(row[10])
        token_summary = TokenUsageSummary(
            input_tokens=_optional_token_count(row[11]),
            output_tokens=_optional_token_count(row[12]),
            reasoning_tokens=_optional_token_count(row[13]),
            gpt_6_luna_cost_usd=_optional_cost(row[14]),
        )
        if token_usage and not any(
            value is not None
            for value in (
                token_summary.input_tokens,
                token_summary.output_tokens,
                token_summary.reasoning_tokens,
                token_summary.gpt_6_luna_cost_usd,
            )
        ):
            token_summary = _summarize_token_usage(token_usage)
        category = SavedRoundCategory(
            category=str(row[2]),
            level_1_hierarchy=str(row[3]),
            questions=questions,
            token_usage=token_usage,
            token_summary=token_summary,
            forbidden_categories=forbidden_categories,
        )
        if record_id not in grouped:
            grouped[record_id] = (saved_at, [])
        grouped[record_id][1].append(category)

    records: list[SavedRoundRecord] = []
    for record_id, (saved_at, categories) in grouped.items():
        if len(categories) != ROUND_CATEGORY_COUNT:
            raise ValueError(
                f"Saved round {record_id} must contain exactly six categories."
            )
        records.append(
            SavedRoundRecord(
                record_id=record_id,
                categories=tuple(categories),
                saved_at=saved_at,
            )
        )
    return tuple(records)


def save_round(
    categories: tuple[SavedRoundCategory, ...],
    *,
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_EXPORT_PATH,
) -> int:
    categories = _normalize_round_categories(categories)
    _validate_round(categories)
    database_path = Path(database_path)
    csv_path = Path(csv_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    saved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prepared_categories = tuple(
        (
            category,
            tuple(
                json.dumps(question.as_dict(), ensure_ascii=False)
                for question in category.questions
            ),
            _add_costs_to_usage(category.token_usage),
            serialize_forbidden_categories(category.forbidden_categories),
        )
        for category in categories
    )
    insert_columns = ", ".join(
        (
            "round_id",
            "category_position",
            "category",
            "level_1_hierarchy",
            *QUESTION_COLUMNS,
            *TOKEN_SUMMARY_COLUMNS,
            "token_usage_json",
            FORBIDDEN_CATEGORIES_COLUMN,
        )
    )
    placeholders = ", ".join(
        "?"
        for _ in range(
            4 + QUESTION_COUNT + len(TOKEN_SUMMARY_COLUMNS) + 2
        )
    )

    previous_csv = csv_path.read_bytes() if csv_path.is_file() else None
    connection = sqlite3.connect(database_path)
    temporary_csv: Path | None = None
    csv_replaced = False
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        _ensure_schema(connection)
        cursor = connection.execute(
            "INSERT INTO saved_rounds (saved_at) VALUES (?)",
            (saved_at,),
        )
        record_id = int(cursor.lastrowid)
        connection.executemany(
            f"INSERT INTO {CATEGORY_TABLE_NAME} ({insert_columns}) "
            f"VALUES ({placeholders})",
            tuple(
                (
                    record_id,
                    position,
                    category.category.strip(),
                    category.level_1_hierarchy.strip(),
                    *question_values,
                    *_token_summary_values(
                        _summarize_token_usage(token_usage)
                    ),
                    json.dumps(token_usage, ensure_ascii=False),
                    forbidden_categories_json,
                )
                for position, (
                    category,
                    question_values,
                    token_usage,
                    forbidden_categories_json,
                ) in enumerate(prepared_categories, start=1)
            ),
        )
        rows = connection.execute(
            f"""
            SELECT rounds.id, rounds.saved_at, categories.category_position,
                   categories.category, categories.level_1_hierarchy,
                   {", ".join(f"categories.{column}" for column in QUESTION_COLUMNS)},
                   {", ".join(f"categories.{column}" for column in TOKEN_SUMMARY_COLUMNS)},
                   categories.token_usage_json,
                   categories.{FORBIDDEN_CATEGORIES_COLUMN}
            FROM {ROUND_TABLE_NAME} AS rounds
            JOIN {CATEGORY_TABLE_NAME} AS categories
              ON categories.round_id = rounds.id
            ORDER BY rounds.id, categories.category_position
            """
        ).fetchall()
        temporary_csv = _write_csv_temp(csv_path, rows)
        os.replace(temporary_csv, csv_path)
        temporary_csv = None
        csv_replaced = True
        connection.commit()
        return record_id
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


def _normalize_round_categories(
    categories: tuple[SavedRoundCategory, ...],
) -> tuple[SavedRoundCategory, ...]:
    if len(categories) != ROUND_CATEGORY_COUNT:
        raise ValueError("A saved round must contain exactly six categories.")

    normalized_categories: list[SavedRoundCategory] = []
    for category in categories:
        category_name = _saved_value(category, "category")
        level_1_hierarchy = _saved_value(category, "level_1_hierarchy")
        questions = _saved_value(category, "questions")
        token_usage = _saved_value(category, "token_usage", ())
        forbidden_categories = _saved_value(
            category,
            "forbidden_categories",
            (),
        )
        if (
            not isinstance(category_name, str)
            or not category_name.strip()
            or not isinstance(level_1_hierarchy, str)
            or not level_1_hierarchy.strip()
        ):
            raise ValueError(
                "Each saved category must have a category and Level 1."
            )
        if not isinstance(questions, (tuple, list)):
            raise ValueError(
                "Each saved category must contain exactly five questions."
            )
        if not isinstance(token_usage, (tuple, list)):
            raise ValueError("Token usage records must be dictionaries.")
        forbidden_categories = normalize_forbidden_categories(
            forbidden_categories
        )

        normalized_categories.append(
            SavedRoundCategory(
                category=category_name.strip(),
                level_1_hierarchy=level_1_hierarchy.strip(),
                questions=tuple(
                    _normalize_question(question, question_number)
                    for question_number, question in enumerate(
                        questions,
                        start=1,
                    )
                ),
                token_usage=tuple(token_usage),
                forbidden_categories=forbidden_categories,
            )
        )
    return tuple(normalized_categories)


def _normalize_question(
    question: object,
    question_number: int,
) -> GeneratedQuestion:
    clue = _saved_value(question, "clue")
    answer = _saved_value(question, "answer")
    if (
        not isinstance(clue, str)
        or not clue.strip()
        or not isinstance(answer, str)
        or not answer.strip()
    ):
        raise ValueError(
            f"Question {question_number}/{QUESTION_COUNT} must contain "
            "non-empty string fields 'clue' and 'answer'."
        )
    return GeneratedQuestion(clue=clue.strip(), answer=answer.strip())


def _saved_value(value: object, key: str, default: object = None) -> object:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _validate_round(categories: tuple[SavedRoundCategory, ...]) -> None:
    if len(categories) != ROUND_CATEGORY_COUNT:
        raise ValueError("A saved round must contain exactly six categories.")
    for category in categories:
        if (
            not isinstance(category, SavedRoundCategory)
            or not category.category.strip()
            or not category.level_1_hierarchy.strip()
        ):
            raise ValueError(
                "Each saved category must have a category and Level 1."
            )
        if len(category.questions) != QUESTION_COUNT:
            raise ValueError(
                "Each saved category must contain exactly five questions."
            )
        if any(
            not isinstance(question, GeneratedQuestion)
            or not question.clue.strip()
            or not question.answer.strip()
            for question in category.questions
        ):
            raise ValueError(
                "Each saved question must contain a clue and an answer."
            )
        if any(not isinstance(usage, dict) for usage in category.token_usage):
            raise ValueError("Token usage records must be dictionaries.")
        normalize_forbidden_categories(category.forbidden_categories)


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS saved_rounds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            saved_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS saved_round_categories (
            round_id INTEGER NOT NULL
                REFERENCES saved_rounds(id) ON DELETE CASCADE,
            category_position INTEGER NOT NULL,
            category TEXT NOT NULL,
            level_1_hierarchy TEXT NOT NULL,
            question_1 TEXT NOT NULL,
            question_2 TEXT NOT NULL,
            question_3 TEXT NOT NULL,
            question_4 TEXT NOT NULL,
            question_5 TEXT NOT NULL,
            forbidden_categories_json TEXT NOT NULL DEFAULT '[]',
            PRIMARY KEY (round_id, category_position)
        )
        """
    )
    existing_columns = {
        str(row[1])
        for row in connection.execute(
            f"PRAGMA table_info({CATEGORY_TABLE_NAME})"
        )
    }
    new_columns = {
        "input_tokens": "INTEGER",
        "output_tokens": "INTEGER",
        "reasoning_tokens": "INTEGER",
        "gpt_6_luna_cost_usd": "REAL",
        "token_usage_json": "TEXT NOT NULL DEFAULT '[]'",
        FORBIDDEN_CATEGORIES_COLUMN: "TEXT NOT NULL DEFAULT '[]'",
    }
    for column, definition in new_columns.items():
        if column not in existing_columns:
            connection.execute(
                f"ALTER TABLE {CATEGORY_TABLE_NAME} "
                f"ADD COLUMN {column} {definition}"
            )


def _column_or_default(columns: set[str], column: str) -> str:
    if column in columns:
        return f"categories.{column}"
    if column in ("token_usage_json", FORBIDDEN_CATEGORIES_COLUMN):
        return "'[]'"
    return "NULL"


def _parse_token_usage(value: object) -> tuple[dict[str, object], ...]:
    try:
        payload = json.loads(str(value))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Saved round token usage is invalid JSON.") from error
    if not isinstance(payload, list) or any(
        not isinstance(record, dict) for record in payload
    ):
        raise ValueError("Saved round token usage has an invalid structure.")
    return tuple(payload)


def _add_costs_to_usage(
    usage_records: tuple[dict[str, object], ...],
) -> tuple[dict[str, object], ...]:
    enriched: list[dict[str, object]] = []
    for record in usage_records:
        cost = calculate_token_cost(
            model=(
                record.get("model")
                if isinstance(record.get("model"), str)
                else None
            ),
            input_tokens=record.get("input_tokens"),
            cached_input_tokens=record.get("cached_input_tokens"),
            cache_write_tokens=record.get("cache_write_tokens"),
            output_tokens=record.get("output_tokens"),
        )
        enriched.append(
            {
                **record,
                "cost_usd": cost.total_usd if cost is not None else None,
            }
        )
    return tuple(enriched)


def _summarize_token_usage(
    usage_records: tuple[dict[str, object], ...],
) -> TokenUsageSummary:
    luna_records = tuple(
        record
        for record in usage_records
        if record.get("model") == GPT_6_LUNA_MODEL
    )
    luna_costs = tuple(record.get("cost_usd") for record in luna_records)
    cost = (
        math.fsum(
            float(value)
            for value in luna_costs
            if isinstance(value, (int, float))
        )
        if luna_records
        and all(
            not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value)
            and value >= 0
            for value in luna_costs
        )
        else None
    )
    return TokenUsageSummary(
        input_tokens=_total_token_count(usage_records, "input_tokens"),
        output_tokens=_total_token_count(usage_records, "output_tokens"),
        reasoning_tokens=_total_token_count(usage_records, "reasoning_tokens"),
        gpt_6_luna_cost_usd=cost,
    )


def _total_token_count(
    usage_records: tuple[dict[str, object], ...],
    field: str,
) -> int | None:
    values = tuple(record.get(field) for record in usage_records)
    if not values or any(
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        for value in values
    ):
        return None
    return sum(values)


def _optional_token_count(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("Saved round token totals must be non-negative integers.")
    return value


def _optional_cost(value: object) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError("Saved round cost must be a non-negative number.")
    return float(value)


def _token_summary_values(summary: TokenUsageSummary) -> tuple[object, ...]:
    return (
        summary.input_tokens,
        summary.output_tokens,
        summary.reasoning_tokens,
        summary.gpt_6_luna_cost_usd,
    )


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
