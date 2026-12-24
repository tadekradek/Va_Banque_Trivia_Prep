from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass

from features.vabanque_engine.data import Domain
from shared.config import DATA_DIR, DATABASE_DIR
from shared.tabular_database import import_csv


SOURCE_CSV_NAME = "vabanque_rozklady_klas_odpowiedzi_ALL.csv"
SOURCE_PATH = DATA_DIR / SOURCE_CSV_NAME
WEIGHTS_SOURCE_PATH = DATA_DIR / "vabanque_domains.csv"
DATABASE_PATH = DATABASE_DIR / "vabanque_answer_class_distributions.sqlite3"
WEIGHT_COLUMN = "waga_prawdopodobienstwa_wylosowania"
_REQUIRED_COLUMNS = (
    "domain_id",
    "domain_path",
    "hierarchy_level",
    WEIGHT_COLUMN,
)


@dataclass(frozen=True)
class AnswerTypePromptContext:
    domain_id: str
    domain_path: str
    ocena: str
    rozklad: str
    answer_class_distribution: tuple[tuple[str, int], ...] = ()

    @property
    def category_name(self) -> str:
        return self.domain_path.rsplit(">", 1)[-1].strip()

    @property
    def level1_hierarchy(self) -> str:
        return self.domain_path.split(">", 1)[0].strip()

    @property
    def hierarchy_level(self) -> int:
        return len(self.domain_path.split(">"))


def phase1_database_is_current(
    source_path: Path = SOURCE_PATH,
    weights_source_path: Path = WEIGHTS_SOURCE_PATH,
    database_path: Path = DATABASE_PATH,
) -> bool:
    database_path = Path(database_path)
    if not database_path.is_file():
        return False

    with closing(sqlite3.connect(database_path)) as connection:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(records)")
        }
        metadata = dict(
            connection.execute(
                "SELECT key, value FROM dataset_metadata"
            ).fetchall()
        )

    return (
        WEIGHT_COLUMN in columns
        and metadata.get("source_sha256") == _source_hash(source_path)
        and metadata.get("weight_source_sha256")
        == _source_hash(weights_source_path)
    )


def import_phase1_database(
    source_path: Path = SOURCE_PATH,
    weights_source_path: Path = WEIGHTS_SOURCE_PATH,
    database_path: Path = DATABASE_PATH,
) -> None:
    source_path = Path(source_path)
    weights_source_path = Path(weights_source_path)
    database_path = Path(database_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"V2 category dataset not found: {source_path}")
    if not weights_source_path.is_file():
        raise FileNotFoundError(
            f"V1 category-weight dataset not found: {weights_source_path}"
        )

    database_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="vabanque-engine-v2-",
        dir=database_path.parent,
    ) as temporary_directory:
        temporary_path = Path(temporary_directory)
        staged_database_path = temporary_path / "phase1.sqlite3"
        weights_database_path = temporary_path / "v1_weights.sqlite3"
        import_csv(
            source_path,
            staged_database_path,
            indexes=("domain_id", "hierarchy_level"),
        )
        import_csv(
            weights_source_path,
            weights_database_path,
            indexes=("domain_id",),
        )

        weights_by_id = _load_legacy_weights(weights_database_path)
        with closing(sqlite3.connect(staged_database_path)) as connection:
            with connection:
                columns = {
                    str(row[1])
                    for row in connection.execute("PRAGMA table_info(records)")
                }
                missing_columns = set(_REQUIRED_COLUMNS[:-1]) - columns
                if missing_columns:
                    raise ValueError(
                        "V2 category dataset is missing required columns: "
                        + ", ".join(sorted(missing_columns))
                    )
                category_rows = connection.execute(
                    "SELECT domain_id, domain_path, hierarchy_level "
                    "FROM records"
                ).fetchall()
                _validate_weight_coverage(category_rows, weights_by_id)
                connection.execute(
                    f'ALTER TABLE records ADD COLUMN "{WEIGHT_COLUMN}" TEXT'
                )
                connection.executemany(
                    f'UPDATE records SET "{WEIGHT_COLUMN}" = ? '
                    "WHERE domain_id = ?",
                    tuple(
                        (weight_record[2], domain_id)
                        for domain_id, weight_record in weights_by_id.items()
                    ),
                )
                connection.executemany(
                    "INSERT OR REPLACE INTO dataset_metadata (key, value) "
                    "VALUES (?, ?)",
                    (
                        ("weight_source_filename", weights_source_path.name),
                        (
                            "weight_source_sha256",
                            _source_hash(weights_source_path),
                        ),
                    ),
                )

        os.replace(staged_database_path, database_path)


def load_domains(
    database_path: Path = DATABASE_PATH,
) -> tuple[Domain, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque Engine v2 database not found: {database_path}. "
            "Run `python import_datasets.py --file "
            f"{SOURCE_CSV_NAME}` from Va_Banque_Project."
        )

    with closing(sqlite3.connect(database_path)) as connection:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(records)")
        }
        missing_columns = set(_REQUIRED_COLUMNS) - columns
        if missing_columns:
            raise ValueError(
                "Vabanque Engine v2 database is missing required columns: "
                + ", ".join(sorted(missing_columns))
                + ". Re-import the V2 category dataset."
            )
        rows = connection.execute(
            f"""
            SELECT domain_id, domain_path, hierarchy_level,
                   "{WEIGHT_COLUMN}"
            FROM records
            ORDER BY CAST(hierarchy_level AS INTEGER), domain_id
            """
        ).fetchall()

    domain_ids = [str(row[0]) for row in rows]
    if len(set(domain_ids)) != len(domain_ids):
        raise ValueError("V2 category domain IDs must be unique.")

    path_to_id = {str(row[1]): str(row[0]) for row in rows}
    domains: list[Domain] = []
    for domain_id, domain_path, hierarchy_level, weight_value in rows:
        domain_id = str(domain_id)
        domain_path = str(domain_path)
        try:
            level = int(hierarchy_level)
            weight = float(weight_value)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"Invalid level or sampling weight for V2 category "
                f"{domain_id!r}."
            ) from error
        path_parts = tuple(
            part.strip() for part in domain_path.split(">")
        )
        if (
            level not in (1, 2, 3)
            or len(path_parts) != level
            or any(not part for part in path_parts)
            or not math.isfinite(weight)
            or weight < 0
        ):
            raise ValueError(f"Invalid V2 category record: {domain_id!r}.")

        parent_path = " > ".join(path_parts[:-1])
        parent_domain_id = path_to_id.get(parent_path) if level > 1 else None
        if level > 1 and parent_domain_id is None:
            raise ValueError(
                f"V2 category {domain_id!r} has no level-{level - 1} parent."
            )
        domains.append(
            Domain(
                domain_id=domain_id,
                parent_domain_id=parent_domain_id,
                domain_name=path_parts[-1],
                domain_path=domain_path,
                hierarchy_level=level,
                waga=weight,
            )
        )
    return tuple(domains)


def load_answer_type_prompt_context(
    domain_id: str,
    database_path: Path = DATABASE_PATH,
) -> AnswerTypePromptContext:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque Engine v2 database not found: {database_path}."
        )

    with closing(sqlite3.connect(database_path)) as connection:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(records)")
        }
        required_columns = {
            "domain_id",
            "domain_path",
            "hierarchy_level",
            "ocena",
            "rozklad",
        }
        missing_columns = required_columns - columns
        if missing_columns:
            raise ValueError(
                "Vabanque Engine v2 database is missing prompt fields: "
                + ", ".join(sorted(missing_columns))
            )
        row = connection.execute(
            """
            SELECT domain_id, domain_path, ocena, rozklad, hierarchy_level
            FROM records
            WHERE domain_id = ?
            """,
            (domain_id,),
        ).fetchone()

    if row is None:
        raise ValueError(
            f"V2 category {domain_id!r} was not found in the distribution "
            "database."
        )
    domain_id, domain_path, ocena, rozklad, raw_level = row
    values = tuple(
        str("" if value is None else value).strip()
        for value in (domain_id, domain_path, ocena, rozklad)
    )
    if any(not value for value in values):
        raise ValueError(
            f"V2 category {domain_id!r} is missing answer-type prompt data."
        )
    path_parts = tuple(part.strip() for part in values[1].split(">"))
    try:
        hierarchy_level = int(raw_level)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"V2 category {domain_id!r} has an invalid hierarchy level."
        ) from error
    if (
        hierarchy_level not in {1, 2, 3}
        or hierarchy_level != len(path_parts)
        or any(not part for part in path_parts)
    ):
        raise ValueError(
            f"V2 category {domain_id!r} has an inconsistent hierarchy path."
        )
    return AnswerTypePromptContext(*values)


def load_answer_class_distribution(
    domain_id: str,
    database_path: Path = DATABASE_PATH,
) -> dict[str, float]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque Engine v2 database not found: {database_path}."
        )
    with closing(sqlite3.connect(database_path)) as connection:
        row = connection.execute(
            "SELECT rozklad_json FROM records WHERE domain_id = ?",
            (domain_id,),
        ).fetchone()

    if row is None:
        raise ValueError(
            f"V2 category {domain_id!r} was not found in the distribution "
            "database."
        )
    try:
        payload = json.loads(row[0])
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError(
            f"V2 category {domain_id!r} has invalid rozklad_json."
        ) from error
    if not isinstance(payload, dict) or not payload:
        raise ValueError(
            f"V2 category {domain_id!r} has an invalid class distribution."
        )

    distribution: dict[str, float] = {}
    for class_name, raw_weight in payload.items():
        if (
            not isinstance(class_name, str)
            or not class_name.strip()
            or isinstance(raw_weight, bool)
            or not isinstance(raw_weight, (int, float))
            or not math.isfinite(raw_weight)
            or raw_weight < 0
        ):
            raise ValueError(
                f"V2 category {domain_id!r} has an invalid class weight."
            )
        distribution[class_name.strip()] = float(raw_weight)
    if not math.isclose(
        math.fsum(distribution.values()),
        100.0,
        rel_tol=0.0,
        abs_tol=0.01,
    ):
        raise ValueError(
            f"V2 category {domain_id!r} class weights must sum to 100."
        )
    return distribution


def _load_legacy_weights(
    weights_database_path: Path,
) -> dict[str, tuple[str, int, float]]:
    with closing(sqlite3.connect(weights_database_path)) as connection:
        columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(records)")
        }
        required = {"domain_id", "domain_path", "hierarchy_level", "waga"}
        missing = required - columns
        if missing:
            raise ValueError(
                "V1 category dataset is missing required columns: "
                + ", ".join(sorted(missing))
            )
        rows = connection.execute(
            """
            SELECT domain_id, domain_path, hierarchy_level, waga
            FROM records
            """
        ).fetchall()

    weights: dict[str, tuple[str, int, float]] = {}
    for domain_id, domain_path, hierarchy_level, raw_weight in rows:
        domain_id = str(domain_id)
        if domain_id in weights:
            raise ValueError(
                f"V1 category dataset has duplicate domain ID {domain_id!r}."
            )
        try:
            level = int(hierarchy_level)
            weight = float(raw_weight)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"V1 waga for domain {domain_id!r} must be numeric."
            ) from error
        if not math.isfinite(weight) or weight < 0:
            raise ValueError(
                f"V1 waga for domain {domain_id!r} must be non-negative."
            )
        weights[domain_id] = (str(domain_path), level, weight)
    return weights


def _validate_weight_coverage(
    category_rows: list[tuple[object, ...]],
    weights_by_id: dict[str, tuple[str, int, float]],
) -> None:
    category_ids: set[str] = set()
    for domain_id, domain_path, hierarchy_level in category_rows:
        domain_id = str(domain_id)
        if domain_id in category_ids:
            raise ValueError(
                f"V2 category dataset has duplicate domain ID {domain_id!r}."
            )
        category_ids.add(domain_id)
        weight_record = weights_by_id.get(domain_id)
        if weight_record is None:
            raise ValueError(
                f"V1 category weights do not contain V2 domain {domain_id!r}."
            )
        weight_path, weight_level, _ = weight_record
        if (
            str(domain_path) != weight_path
            or int(hierarchy_level) != weight_level
        ):
            raise ValueError(
                f"V1 weight data does not match V2 domain {domain_id!r}."
            )

    extra_ids = set(weights_by_id) - category_ids
    if extra_ids:
        raise ValueError(
            "V1 category weights contain domains missing from the V2 "
            f"dataset: {', '.join(sorted(extra_ids)[:5])}."
        )


def _source_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source_file:
        for block in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
