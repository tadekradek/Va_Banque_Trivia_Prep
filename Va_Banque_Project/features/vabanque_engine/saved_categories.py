from __future__ import annotations

import csv
from datetime import datetime, timezone
from dataclasses import dataclass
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
from services.ai import GPT_6_LUNA_MODEL, calculate_token_cost
from shared.config import DATA_DIR, DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "vabanque_saved_categories.sqlite3"
CSV_EXPORT_PATH = DATA_DIR / "vabanque_saved_categories.csv"
TABLE_NAME = "saved_categories"
QUESTION_COLUMNS = tuple(
    f"question_{level}" for level in range(1, QUESTION_COUNT + 1)
)
TOKEN_SUMMARY_COLUMNS = (
    "input_tokens",
    "output_tokens",
    "reasoning_tokens",
    "gpt_6_luna_cost_usd",
    "token_usage_json",
)
FORBIDDEN_CATEGORIES_COLUMN = "forbidden_categories_json"
CSV_HEADERS = (
    "id",
    "category",
    "level_1_hierarchy",
    *QUESTION_COLUMNS,
    *TOKEN_SUMMARY_COLUMNS,
    FORBIDDEN_CATEGORIES_COLUMN,
    "saved_at",
)


@dataclass(frozen=True)
class TokenUsageSummary:
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    gpt_6_luna_cost_usd: float | None


@dataclass(frozen=True)
class ForbiddenCategoryRecord:
    category_path: str
    similarity: float
    answers: tuple[str, ...]


@dataclass(frozen=True)
class SavedCategoryRecord:
    record_id: int
    category: str
    level_1_hierarchy: str
    questions: tuple[GeneratedQuestion, ...]
    saved_at: str
    token_usage: tuple[dict[str, object], ...] = ()
    token_summary: TokenUsageSummary | None = None
    forbidden_categories: tuple[ForbiddenCategoryRecord, ...] = ()

    @property
    def token_usage_summary(self) -> TokenUsageSummary:
        return self.token_summary or _summarize_token_usage(self.token_usage)


def leaf_category_name(category: str) -> str:
    return category.rsplit(">", maxsplit=1)[-1].strip()


def normalize_forbidden_categories(
    records: object,
) -> tuple[ForbiddenCategoryRecord, ...]:
    if not isinstance(records, (tuple, list)):
        raise ValueError("Forbidden categories must be a list of matches.")

    normalized: list[ForbiddenCategoryRecord] = []
    for record in records:
        if not isinstance(record, ForbiddenCategoryRecord):
            raise ValueError(
                "Forbidden categories must use ForbiddenCategoryRecord."
            )
        if (
            not isinstance(record.category_path, str)
            or not record.category_path.strip()
            or isinstance(record.similarity, bool)
            or not isinstance(record.similarity, (int, float))
            or not math.isfinite(record.similarity)
            or not 0 <= record.similarity <= 1
            or not isinstance(record.answers, (tuple, list))
            or any(
                not isinstance(answer, str) or not answer.strip()
                for answer in record.answers
            )
        ):
            raise ValueError("A forbidden category match is invalid.")
        normalized.append(
            ForbiddenCategoryRecord(
                category_path=record.category_path.strip(),
                similarity=float(record.similarity),
                answers=tuple(answer.strip() for answer in record.answers),
            )
        )
    return tuple(normalized)


def serialize_forbidden_categories(
    records: object,
) -> str:
    normalized = normalize_forbidden_categories(records)
    return json.dumps(
        [
            {
                "category_path": record.category_path,
                "similarity": record.similarity,
                "answers": record.answers,
            }
            for record in normalized
        ],
        ensure_ascii=False,
    )


def parse_forbidden_categories(
    value: object,
) -> tuple[ForbiddenCategoryRecord, ...]:
    try:
        payload = json.loads(str(value))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError(
            "Saved forbidden categories contain invalid JSON."
        ) from error
    if not isinstance(payload, list):
        raise ValueError("Saved forbidden categories have an invalid structure.")
    records: list[ForbiddenCategoryRecord] = []
    for item in payload:
        if not isinstance(item, dict):
            raise ValueError(
                "Saved forbidden categories have an invalid structure."
            )
        category_path = item.get("category_path")
        similarity = item.get("similarity")
        answers = item.get("answers")
        if (
            not isinstance(category_path, str)
            or isinstance(similarity, bool)
            or not isinstance(similarity, (int, float))
            or not isinstance(answers, list)
        ):
            raise ValueError(
                "Saved forbidden categories have an invalid structure."
            )
        records.append(
            ForbiddenCategoryRecord(
                category_path=category_path,
                similarity=float(similarity),
                answers=tuple(answers),
            )
        )
    return normalize_forbidden_categories(records)


def load_saved_categories(
    database_path: Path = DATABASE_PATH,
    *,
    record_ids: tuple[int, ...] | None = None,
) -> tuple[SavedCategoryRecord, ...]:
    database_path = Path(database_path)
    if record_ids is not None and any(
        isinstance(record_id, bool)
        or not isinstance(record_id, int)
        or record_id == 0
        for record_id in record_ids
    ):
        raise ValueError("Saved category record IDs must be nonzero integers.")
    if record_ids is not None and not record_ids:
        return ()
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

        columns = {
            str(row[1])
            for row in connection.execute(
                f"PRAGMA table_info({TABLE_NAME})"
            )
        }
        selected_columns = tuple(
            column
            if column in columns
            else f"'[]' AS {column}"
            if column in ("token_usage_json", FORBIDDEN_CATEGORIES_COLUMN)
            else f"NULL AS {column}"
            for column in CSV_HEADERS
        )
        query = (
            f"SELECT {', '.join(selected_columns)} "
            f"FROM {TABLE_NAME}"
        )
        parameters: tuple[int, ...] = ()
        if record_ids is not None:
            placeholders = ", ".join("?" for _ in record_ids)
            query += f" WHERE id IN ({placeholders})"
            parameters = record_ids
        query += " ORDER BY id DESC"
        rows = connection.execute(query, parameters).fetchall()

    records: list[SavedCategoryRecord] = []
    token_usage_index = CSV_HEADERS.index("token_usage_json")
    forbidden_categories_index = CSV_HEADERS.index(
        FORBIDDEN_CATEGORIES_COLUMN
    )
    saved_at_index = CSV_HEADERS.index("saved_at")
    for row in rows:
        questions = tuple(
            parse_generated_question(str(row[index + 3]), index + 1)
            for index in range(QUESTION_COUNT)
        )
        token_usage = _parse_token_usage(row[token_usage_index])
        token_summary = TokenUsageSummary(
            input_tokens=_optional_token_count(
                row[CSV_HEADERS.index("input_tokens")]
            ),
            output_tokens=_optional_token_count(
                row[CSV_HEADERS.index("output_tokens")]
            ),
            reasoning_tokens=_optional_token_count(
                row[CSV_HEADERS.index("reasoning_tokens")]
            ),
            gpt_6_luna_cost_usd=_optional_cost(
                row[CSV_HEADERS.index("gpt_6_luna_cost_usd")]
            ),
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
        records.append(
            SavedCategoryRecord(
                record_id=int(row[0]),
                category=leaf_category_name(str(row[1])),
                level_1_hierarchy=str(row[2]),
                questions=questions,
                saved_at=str(row[saved_at_index]),
                token_usage=token_usage,
                token_summary=token_summary,
                forbidden_categories=parse_forbidden_categories(
                    row[forbidden_categories_index]
                ),
            )
        )
    return tuple(records)


def save_category(
    category: str,
    level_1_hierarchy: str,
    questions: tuple[GeneratedQuestion, ...],
    *,
    token_usage: tuple[dict[str, object], ...] = (),
    forbidden_categories: tuple[ForbiddenCategoryRecord, ...] = (),
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_EXPORT_PATH,
) -> int:
    category_name = leaf_category_name(category)
    if not category_name or not level_1_hierarchy.strip():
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
    if not isinstance(token_usage, (tuple, list)) or any(
        not isinstance(usage, dict) for usage in token_usage
    ):
        raise ValueError("Token usage must contain dictionaries.")
    enriched_token_usage = _enrich_token_usage(tuple(token_usage))
    token_summary = _summarize_token_usage(enriched_token_usage)
    forbidden_categories = normalize_forbidden_categories(
        forbidden_categories
    )

    database_path = Path(database_path)
    csv_path = Path(csv_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    saved_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    question_values = tuple(
        json.dumps(question.as_dict(), ensure_ascii=False)
        for question in questions
    )
    insert_column_names = (
        "category",
        "level_1_hierarchy",
        *QUESTION_COLUMNS,
        *TOKEN_SUMMARY_COLUMNS,
        FORBIDDEN_CATEGORIES_COLUMN,
        "saved_at",
    )
    insert_columns = ", ".join(insert_column_names)
    placeholders = ", ".join("?" for _ in insert_column_names)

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
                input_tokens INTEGER,
                output_tokens INTEGER,
                reasoning_tokens INTEGER,
                gpt_6_luna_cost_usd REAL,
                token_usage_json TEXT NOT NULL DEFAULT '[]',
                forbidden_categories_json TEXT NOT NULL DEFAULT '[]',
                saved_at TEXT NOT NULL
            )
            """
        )
        columns = {
            str(row[1])
            for row in connection.execute(
                f"PRAGMA table_info({TABLE_NAME})"
            )
        }
        for column, declaration in (
            ("input_tokens", "INTEGER"),
            ("output_tokens", "INTEGER"),
            ("reasoning_tokens", "INTEGER"),
            ("gpt_6_luna_cost_usd", "REAL"),
            ("token_usage_json", "TEXT NOT NULL DEFAULT '[]'"),
            (FORBIDDEN_CATEGORIES_COLUMN, "TEXT NOT NULL DEFAULT '[]'"),
        ):
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE {TABLE_NAME} "
                    f"ADD COLUMN {column} {declaration}"
                )
        cursor = connection.execute(
            f"INSERT INTO {TABLE_NAME} ({insert_columns}) "
            f"VALUES ({placeholders})",
            (
                category_name,
                level_1_hierarchy.strip(),
                *question_values,
                token_summary.input_tokens,
                token_summary.output_tokens,
                token_summary.reasoning_tokens,
                token_summary.gpt_6_luna_cost_usd,
                json.dumps(enriched_token_usage, ensure_ascii=False),
                serialize_forbidden_categories(forbidden_categories),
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


def _parse_token_usage(value: object) -> tuple[dict[str, object], ...]:
    try:
        payload = json.loads(str(value))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Saved category token usage is invalid JSON.") from error
    if not isinstance(payload, list) or any(
        not isinstance(record, dict) for record in payload
    ):
        raise ValueError("Saved category token usage has an invalid structure.")
    return tuple(payload)


def _enrich_token_usage(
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
        math.fsum(float(value) for value in luna_costs)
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
        reasoning_tokens=_total_token_count(
            usage_records,
            "reasoning_tokens",
        ),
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
        raise ValueError(
            "Saved category token totals must be non-negative integers."
        )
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
        raise ValueError("Saved category cost must be a non-negative number.")
    return float(value)
