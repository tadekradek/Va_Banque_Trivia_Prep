from __future__ import annotations

from dataclasses import dataclass
import math
import sqlite3
from pathlib import Path

from shared.config import DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "vabanque_domains.sqlite3"
QUESTION_TYPES_DATABASE_PATH = DATABASE_DIR / "vabanque_question_types.sqlite3"
ANSWER_TYPES_DATABASE_PATH = DATABASE_DIR / "type_of_question.sqlite3"


@dataclass(frozen=True)
class Domain:
    domain_id: str
    parent_domain_id: str | None
    domain_name: str
    domain_path: str
    hierarchy_level: int


@dataclass(frozen=True)
class QuestionType:
    type_id: str
    family_id: str
    type_name: str
    family_weight_pct: float
    effective_weight_pct: float
    mechanism_description: str


def load_domains(database_path: Path = DATABASE_PATH) -> tuple[Domain, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque category database not found: {database_path}. "
            "Run `python import_datasets.py --file vabanque_domains.csv` "
            "from Va_Banque_Project."
        )

    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT domain_id, parent_domain_id, domain_name, domain_path,
                   hierarchy_level
            FROM records
            ORDER BY CAST(hierarchy_level AS INTEGER), domain_id
            """
        ).fetchall()

    domains = tuple(
        Domain(
            domain_id=str(domain_id),
            parent_domain_id=(
                str(parent_domain_id) if parent_domain_id is not None else None
            ),
            domain_name=str(domain_name),
            domain_path=str(domain_path),
            hierarchy_level=int(hierarchy_level),
        )
        for (
            domain_id,
            parent_domain_id,
            domain_name,
            domain_path,
            hierarchy_level,
        ) in rows
    )
    _validate_hierarchy(domains)
    return domains


def load_answer_types_by_category(
    database_path: Path = ANSWER_TYPES_DATABASE_PATH,
) -> dict[str, tuple[str, ...]]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque answer-type database not found: {database_path}. "
            "Run `python import_datasets.py --file type_of_question.xlsx` "
            "from Va_Banque_Project."
        )

    with sqlite3.connect(database_path) as connection:
        table_rows = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table' AND name != 'dataset_metadata'
            """
        ).fetchall()
        answer_type_tables: list[tuple[str, tuple[str, ...]]] = []
        for (table_name,) in table_rows:
            quoted_table_name = _quote_sql_identifier(str(table_name))
            columns = tuple(
                str(row[1])
                for row in connection.execute(
                    f"PRAGMA table_info({quoted_table_name})"
                )
            )
            answer_type_columns = tuple(
                column for column in columns if column.startswith("Typ_")
            )
            if "Kategoria" in columns and answer_type_columns:
                answer_type_tables.append(
                    (str(table_name), answer_type_columns)
                )

        if len(answer_type_tables) != 1:
            raise ValueError(
                "The Vabanque answer-type database must contain exactly one "
                "worksheet with Kategoria and Typ_ columns."
            )

        table_name, answer_type_columns = answer_type_tables[0]
        quoted_table_name = _quote_sql_identifier(table_name)
        quoted_category_column = _quote_sql_identifier("Kategoria")
        selected_columns = ", ".join(
            _quote_sql_identifier(column)
            for column in ("Kategoria", *answer_type_columns)
        )
        rows = connection.execute(
            f"SELECT {selected_columns} FROM {quoted_table_name} "
            f"ORDER BY {quoted_category_column}"
        ).fetchall()

    answer_types_by_category: dict[str, tuple[str, ...]] = {}
    for row in rows:
        category_name = str(row[0] or "").strip()
        if not category_name:
            continue
        if category_name in answer_types_by_category:
            raise ValueError(
                f"Duplicate answer-type category in database: "
                f"{category_name!r}."
            )
        answer_types = tuple(
            str(raw_value).strip()
            for raw_value in row[1:]
            if raw_value is not None and str(raw_value).strip()
        )
        if not answer_types:
            raise ValueError(
                f"Category {category_name!r} has no configured answer types."
            )
        answer_types_by_category[category_name] = answer_types

    if not answer_types_by_category:
        raise ValueError(
            "The Vabanque answer-type database contains no category rows."
        )
    return answer_types_by_category


def load_question_types(
    database_path: Path = QUESTION_TYPES_DATABASE_PATH,
) -> tuple[QuestionType, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque question-type database not found: {database_path}. "
            "Run `python import_datasets.py --file vabanque_question_types.csv` "
            "from Va_Banque_Project."
        )

    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT type_id, family_id, type_name, family_weight_pct,
                   effective_weight_pct, mechanism_description
            FROM records
            ORDER BY family_id, type_id
            """
        ).fetchall()

    question_types = tuple(
        QuestionType(
            type_id=str(type_id),
            family_id=str(family_id),
            type_name=str(type_name),
            family_weight_pct=_parse_percentage(
                family_weight_pct,
                "family_weight_pct",
                str(type_id),
            ),
            effective_weight_pct=_parse_percentage(
                effective_weight_pct,
                "effective_weight_pct",
                str(type_id),
            ),
            mechanism_description=str(mechanism_description or ""),
        )
        for (
            type_id,
            family_id,
            type_name,
            family_weight_pct,
            effective_weight_pct,
            mechanism_description,
        ) in rows
    )
    _validate_question_type_weights(question_types)
    return question_types


def default_question_type_weights(
    question_types: tuple[QuestionType, ...],
) -> dict[str, float]:
    if not question_types:
        raise ValueError("At least one question type is required.")
    return {
        question_type.type_id: question_type.effective_weight_pct / 100
        for question_type in question_types
    }


def children_by_parent(
    domains: tuple[Domain, ...],
) -> dict[str, tuple[Domain, ...]]:
    children: dict[str, list[Domain]] = {}
    for domain in domains:
        if domain.parent_domain_id is not None:
            children.setdefault(domain.parent_domain_id, []).append(domain)
    return {parent_id: tuple(items) for parent_id, items in children.items()}


def _validate_hierarchy(domains: tuple[Domain, ...]) -> None:
    if not domains:
        raise ValueError("The Vabanque category database contains no domains.")

    domains_by_id = {domain.domain_id: domain for domain in domains}
    if len(domains_by_id) != len(domains):
        raise ValueError("Vabanque domain IDs must be unique.")

    for domain in domains:
        if not domain.domain_id or not domain.domain_name or domain.hierarchy_level < 1:
            raise ValueError(
                f"Invalid Vabanque domain record: {domain.domain_id!r}."
            )
        if domain.hierarchy_level == 1:
            if domain.parent_domain_id is not None:
                raise ValueError(
                    f"Level-1 domain {domain.domain_id!r} cannot have a parent."
                )
            continue

        parent = domains_by_id.get(domain.parent_domain_id or "")
        if parent is None or parent.hierarchy_level != domain.hierarchy_level - 1:
            raise ValueError(
                f"Domain {domain.domain_id!r} must have a parent at level "
                f"{domain.hierarchy_level - 1}."
            )


def _validate_question_type_weights(
    question_types: tuple[QuestionType, ...],
) -> None:
    if not question_types:
        raise ValueError("The Vabanque question-type database contains no records.")

    type_ids = {question_type.type_id for question_type in question_types}
    if len(type_ids) != len(question_types):
        raise ValueError("Question-type IDs must be unique.")
    if any(
        not question_type.type_id
        or not question_type.family_id
        or not question_type.type_name
        for question_type in question_types
    ):
        raise ValueError("Question-type IDs, families, and names are required.")

    family_types: dict[str, list[QuestionType]] = {}
    for question_type in question_types:
        family_types.setdefault(question_type.family_id, []).append(question_type)

    family_weights: list[float] = []
    for family_id, items in family_types.items():
        family_weight = items[0].family_weight_pct
        if any(
            not math.isclose(
                item.family_weight_pct,
                family_weight,
                abs_tol=1e-9,
            )
            for item in items
        ):
            raise ValueError(
                f"Family {family_id!r} has inconsistent family weights."
            )
        effective_total = math.fsum(
            item.effective_weight_pct for item in items
        )
        if not math.isclose(effective_total, family_weight, abs_tol=1e-6):
            raise ValueError(
                f"Question-type weights for family {family_id!r} must sum "
                "to its family weight."
            )
        family_weights.append(family_weight)

    if not math.isclose(
        math.fsum(family_weights),
        100.0,
        abs_tol=1e-6,
    ):
        raise ValueError("Question-type family weights must sum to 100.")


def _parse_percentage(value: object, field_name: str, type_id: str) -> float:
    try:
        percentage = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"{field_name} for question type {type_id!r} must be numeric."
        ) from error
    if not math.isfinite(percentage) or not 0.0 <= percentage <= 100.0:
        raise ValueError(
            f"{field_name} for question type {type_id!r} must be from 0 to 100."
        )
    return percentage


def _quote_sql_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'
