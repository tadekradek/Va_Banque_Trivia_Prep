from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Generator
from urllib.parse import urlsplit

from shared.config import DATABASE_DIR, DATA_DIR


WORKBOOK_PATH = DATA_DIR / "elements_database.xlsx"
DATABASE_PATH = DATABASE_DIR / "elements_database.sqlite3"
WIKIPEDIA_LINKS_DATABASE_PATH = DATABASE_DIR / "118_elements_wikipedia.sqlite3"
CHEMICAL_INVENTORY_DATABASE_PATH = (
    DATABASE_DIR / "pierwiastki_chemiczne_118.sqlite3"
)
_SCHEMA_VERSION = 2
_CHEMICAL_INVENTORY_ID_COLUMNS = (
    "Liczba atomowa",
    "Symbol",
    "Pierwiastek",
)
_WIKIPEDIA_COLUMNS = (
    "Atomic Number",
    "Element",
    "Symbol",
    "Wikipedia URL",
)
_ELEMENT_NAME_COLUMNS = {
    "elements": frozenset({"nazwa_pl", "nazwa_en", "nazwa_lac"}),
    "applications": frozenset({"pierwiastek"}),
    "element_records": frozenset({"pierwiastek"}),
    "study_progress": frozenset({"nazwa_pl"}),
}


@dataclass(frozen=True)
class ForeignKey:
    columns: tuple[str, ...]
    reference_table: str
    reference_columns: tuple[str, ...]


@dataclass(frozen=True)
class TableDefinition:
    source_sheet: str
    table_name: str
    primary_key: tuple[str, ...] = ()
    foreign_keys: tuple[ForeignKey, ...] = ()
    indexes: tuple[tuple[str, ...], ...] = ()


_ELEMENT_FK = ForeignKey(("Z",), "elements", ("Z",))
_TABLES = (
    TableDefinition(
        "pierwiastki",
        "elements",
        ("Z",),
        indexes=(("symbol",), ("nazwa_pl",), ("nazwa_en",), ("grupa", "okres")),
    ),
    TableDefinition(
        "zastosowania",
        "applications",
        ("id",),
        (_ELEMENT_FK,),
        (("Z",), ("dziedzina",)),
    ),
    TableDefinition("zwiazki", "compounds", ("id",)),
    TableDefinition(
        "pierwiastki_zwiazki",
        "element_compounds",
        ("Z", "id_zwiazku"),
        (
            _ELEMENT_FK,
            ForeignKey(("id_zwiazku",), "compounds", ("id",)),
        ),
        (("id_zwiazku",),),
    ),
    TableDefinition("mineraly_rudy", "minerals", ("id",)),
    TableDefinition(
        "mineraly_pierwiastki",
        "mineral_elements",
        ("Z", "id_mineralu"),
        (
            _ELEMENT_FK,
            ForeignKey(("id_mineralu",), "minerals", ("id",)),
        ),
        (("id_mineralu",),),
    ),
    TableDefinition("stopy", "alloys", ("id",)),
    TableDefinition(
        "sklad_stopow",
        "alloy_composition",
        ("id_stopu", "Z"),
        (
            ForeignKey(("id_stopu",), "alloys", ("id",)),
            _ELEMENT_FK,
        ),
        (("Z",),),
    ),
    TableDefinition(
        "rekordy_naj",
        "element_records",
        ("id",),
        (_ELEMENT_FK,),
        (("Z",), ("kategoria",)),
    ),
    TableDefinition(
        "izotopy",
        "isotopes",
        ("id",),
        (_ELEMENT_FK,),
        (("Z",),),
    ),
    TableDefinition("skala_mohsa", "hardness_scale", ("twardosc",)),
    TableDefinition("nazwy_grup", "group_names", indexes=(("grupa",),)),
    TableDefinition(
        "nauka",
        "study_progress",
        ("Z",),
        (_ELEMENT_FK,),
    ),
    TableDefinition("weryfikacja", "data_verification"),
    TableDefinition("listy", "lookup_lists"),
)


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sqlite_value(value: object) -> object:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    return value


def _column_type(values: tuple[object, ...]) -> str:
    populated = tuple(value for value in values if value is not None)
    if not populated:
        return "TEXT"
    if all(isinstance(value, (int, bool)) for value in populated):
        return "INTEGER"
    if all(isinstance(value, (int, float, bool)) for value in populated):
        return "REAL"
    return "TEXT"


def _read_workbook(source_path: Path) -> dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]]:
    import openpyxl

    workbook = openpyxl.load_workbook(source_path, data_only=True, read_only=True)
    try:
        sheets: dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]] = {}
        for definition in _TABLES:
            if definition.source_sheet not in workbook.sheetnames:
                raise ValueError(
                    f"Element workbook is missing the required sheet "
                    f"{definition.source_sheet!r}."
                )
            worksheet = workbook[definition.source_sheet]
            header_row = next(
                worksheet.iter_rows(min_row=1, max_row=1, values_only=True),
                None,
            )
            if not header_row or any(
                not isinstance(header, str) or not header.strip()
                for header in header_row
            ):
                raise ValueError(
                    f"Element workbook sheet {definition.source_sheet!r} "
                    "must have a non-empty text header in every column."
                )
            headers = tuple(header.strip() for header in header_row)
            if len(set(headers)) != len(headers):
                raise ValueError(
                    f"Element workbook sheet {definition.source_sheet!r} "
                    "contains duplicate column headers."
                )
            required_columns = set(definition.primary_key)
            for foreign_key in definition.foreign_keys:
                required_columns.update(foreign_key.columns)
            for index in definition.indexes:
                required_columns.update(index)
            missing_columns = required_columns.difference(headers)
            if missing_columns:
                raise ValueError(
                    f"Element workbook sheet {definition.source_sheet!r} "
                    f"is missing required columns: {', '.join(sorted(missing_columns))}."
                )

            rows = []
            for row_number, values in enumerate(
                worksheet.iter_rows(min_row=2, values_only=True),
                start=2,
            ):
                if not any(value is not None for value in values):
                    continue
                if len(values) != len(headers):
                    raise ValueError(
                        f"Element workbook sheet {definition.source_sheet!r} "
                        f"row {row_number} does not match its header width."
                    )
                rows.append(
                    tuple(
                        value.capitalize()
                        if (
                            isinstance(value, str)
                            and header in _ELEMENT_NAME_COLUMNS.get(
                                definition.table_name,
                                frozenset(),
                            )
                        )
                        else _sqlite_value(value)
                        for header, value in zip(headers, values)
                    )
                )
            sheets[definition.table_name] = (headers, rows)
        return sheets
    finally:
        workbook.close()


def _create_table(
    connection: sqlite3.Connection,
    definition: TableDefinition,
    headers: tuple[str, ...],
    rows: list[tuple[object, ...]],
) -> None:
    column_definitions = []
    for column_index, header in enumerate(headers):
        values = tuple(row[column_index] for row in rows)
        column_definitions.append(
            f"{_quote_identifier(header)} {_column_type(values)}"
        )
    constraints = []
    if definition.primary_key:
        primary_key = ", ".join(
            _quote_identifier(column) for column in definition.primary_key
        )
        constraints.append(f"PRIMARY KEY ({primary_key})")
    for foreign_key in definition.foreign_keys:
        columns = ", ".join(
            _quote_identifier(column) for column in foreign_key.columns
        )
        reference_columns = ", ".join(
            _quote_identifier(column)
            for column in foreign_key.reference_columns
        )
        constraints.append(
            f"FOREIGN KEY ({columns}) "
            f"REFERENCES {_quote_identifier(foreign_key.reference_table)} "
            f"({reference_columns})"
        )
    all_definitions = column_definitions + constraints
    connection.execute(
        f"CREATE TABLE {_quote_identifier(definition.table_name)} "
        f"({', '.join(all_definitions)})"
    )
    if rows:
        placeholders = ", ".join("?" for _ in headers)
        connection.executemany(
            f"INSERT INTO {_quote_identifier(definition.table_name)} "
            f"VALUES ({placeholders})",
            rows,
        )
    for index_number, index_columns in enumerate(definition.indexes):
        index_name = f"idx_{definition.table_name}_{index_number}"
        columns = ", ".join(
            _quote_identifier(column) for column in index_columns
        )
        connection.execute(
            f"CREATE INDEX {_quote_identifier(index_name)} "
            f"ON {_quote_identifier(definition.table_name)} ({columns})"
        )


def _build_database(
    source_path: Path,
    database_path: Path,
    source_hash: str,
) -> None:
    sheets = _read_workbook(source_path)
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            connection.execute(
                "CREATE TABLE import_metadata "
                "(schema_version INTEGER NOT NULL, source_sha256 TEXT NOT NULL)"
            )
            for definition in _TABLES:
                headers, rows = sheets[definition.table_name]
                _create_table(connection, definition, headers, rows)
            connection.execute(
                "INSERT INTO import_metadata VALUES (?, ?)",
                (_SCHEMA_VERSION, source_hash),
            )
            violations = connection.execute(
                "PRAGMA foreign_key_check"
            ).fetchall()
            if violations:
                raise ValueError(
                    "Element workbook contains rows that do not match its "
                    "declared element, compound, mineral, or alloy relationships."
                )
    finally:
        connection.close()


def _database_matches(database_path: Path, source_hash: str) -> bool:
    if not database_path.is_file():
        return False
    connection = sqlite3.connect(database_path)
    try:
        metadata = connection.execute(
            "SELECT schema_version, source_sha256 FROM import_metadata"
        ).fetchone()
    except sqlite3.Error as error:
        raise RuntimeError(
            f"Could not inspect the chemical-elements database at {database_path}."
        ) from error
    finally:
        connection.close()
    return metadata == (_SCHEMA_VERSION, source_hash)


def ensure_database(
    source_path: Path = WORKBOOK_PATH,
    database_path: Path = DATABASE_PATH,
) -> None:
    if not source_path.is_file():
        raise FileNotFoundError(f"Element workbook not found: {source_path}")
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if _database_matches(database_path, source_hash):
        return

    database_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=database_path.parent,
            prefix=f"{database_path.stem}-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
        _build_database(source_path, temporary_path, source_hash)
        os.replace(temporary_path, database_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


@contextmanager
def _connect(
    database_path: Path,
) -> Generator[sqlite3.Connection, None, None]:
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Chemical-elements database not found: {database_path}. "
            "Run `python import_datasets.py` from Va_Banque_Project first."
        )
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def _records(
    connection: sqlite3.Connection,
    query: str,
    parameters: tuple[object, ...] = (),
) -> tuple[dict[str, object], ...]:
    return tuple(
        dict(row)
        for row in connection.execute(query, parameters).fetchall()
    )


def get_elements(
    database_path: Path = DATABASE_PATH,
) -> tuple[dict[str, object], ...]:
    with _connect(database_path) as connection:
        return _records(connection, 'SELECT * FROM "elements" ORDER BY "Z"')


@lru_cache(maxsize=1)
def _load_chemical_inventory_properties() -> dict[
    int, tuple[tuple[str, str], ...]
]:
    properties_by_atomic_number = {}
    if not CHEMICAL_INVENTORY_DATABASE_PATH.is_file():
        raise FileNotFoundError(
            "Chemical inventory database not found: "
            f"{CHEMICAL_INVENTORY_DATABASE_PATH}. "
            "Run `python import_datasets.py` from Va_Banque_Project first."
        )
    with closing(sqlite3.connect(CHEMICAL_INVENTORY_DATABASE_PATH)) as connection:
        headers = tuple(
            row[1]
            for row in connection.execute(
                'PRAGMA table_info("records")'
            ).fetchall()
        )
        if (
            len(headers) < 4
            or headers[:3] != _CHEMICAL_INVENTORY_ID_COLUMNS
            or any(not header for header in headers)
            or len(set(headers)) != len(headers)
        ):
            raise ValueError(
                "Chemical inventory CSV must start with "
                f"{', '.join(_CHEMICAL_INVENTORY_ID_COLUMNS)} and contain "
                "unique property columns from column D onward."
            )
        property_columns = headers[3:]

        for row_number, values in enumerate(
            connection.execute('SELECT * FROM "records"'),
            start=2,
        ):
            row = dict(zip(headers, values))
            try:
                atomic_number = int(row.get("Liczba atomowa") or "")
            except ValueError as error:
                raise ValueError(
                    f"Chemical inventory CSV row {row_number} has an invalid "
                    "atomic number."
                ) from error

            if not 1 <= atomic_number <= 118:
                raise ValueError(
                    f"Chemical inventory CSV row {row_number} has an atomic "
                    "number outside 1-118."
                )
            if atomic_number in properties_by_atomic_number:
                raise ValueError(
                    "Chemical inventory CSV contains duplicate atomic number "
                    f"{atomic_number}."
                )
            if not (row.get("Symbol") or "").strip() or not (
                row.get("Pierwiastek") or ""
            ).strip():
                raise ValueError(
                    f"Chemical inventory CSV row {row_number} must include "
                    "an element symbol and name."
                )

            properties_by_atomic_number[atomic_number] = tuple(
                (column, (row.get(column) or "").strip())
                for column in property_columns
            )

    missing_atomic_numbers = sorted(
        set(range(1, 119)).difference(properties_by_atomic_number)
    )
    if missing_atomic_numbers:
        raise ValueError(
            "Chemical inventory CSV is missing atomic numbers: "
            + ", ".join(map(str, missing_atomic_numbers))
            + "."
        )
    return properties_by_atomic_number


def get_element_inventory_properties(
    atomic_number: int,
) -> tuple[tuple[str, str], ...]:
    if not 1 <= atomic_number <= 118:
        raise ValueError(
            f"Atomic number must be between 1 and 118, got {atomic_number}."
        )
    return _load_chemical_inventory_properties()[atomic_number]


@lru_cache(maxsize=1)
def _load_element_wikipedia_urls() -> dict[int, str]:
    wikipedia_urls = {}
    if not WIKIPEDIA_LINKS_DATABASE_PATH.is_file():
        raise FileNotFoundError(
            "Element Wikipedia database not found: "
            f"{WIKIPEDIA_LINKS_DATABASE_PATH}. "
            "Run `python import_datasets.py` from Va_Banque_Project first."
        )
    with closing(sqlite3.connect(WIKIPEDIA_LINKS_DATABASE_PATH)) as connection:
        headers = tuple(
            row[1]
            for row in connection.execute(
                'PRAGMA table_info("records")'
            ).fetchall()
        )
        if not set(_WIKIPEDIA_COLUMNS).issubset(headers):
            raise ValueError(
                f"Wikipedia links database must contain the columns "
                f"{', '.join(_WIKIPEDIA_COLUMNS)}."
            )

        for row_number, values in enumerate(
            connection.execute('SELECT * FROM "records"'),
            start=2,
        ):
            row = dict(zip(headers, values))
            try:
                atomic_number = int(row.get("Atomic Number") or "")
            except ValueError as error:
                raise ValueError(
                    f"Wikipedia links CSV row {row_number} has an invalid "
                    "atomic number."
                ) from error

            element_name = (row.get("Element") or "").strip()
            symbol = (row.get("Symbol") or "").strip()
            wikipedia_url = (row.get("Wikipedia URL") or "").strip()
            if not element_name or not symbol:
                raise ValueError(
                    f"Wikipedia links CSV row {row_number} must include an "
                    "element name and symbol."
                )
            if not 1 <= atomic_number <= 118:
                raise ValueError(
                    f"Wikipedia links CSV row {row_number} has an atomic "
                    "number outside 1-118."
                )
            if atomic_number in wikipedia_urls:
                raise ValueError(
                    f"Wikipedia links CSV contains duplicate atomic number "
                    f"{atomic_number}."
                )

            parsed_url = urlsplit(wikipedia_url)
            if (
                parsed_url.scheme != "https"
                or parsed_url.netloc.casefold() != "en.wikipedia.org"
                or not parsed_url.path.startswith("/wiki/")
            ):
                raise ValueError(
                    f"Wikipedia links CSV row {row_number} has an invalid "
                    "English Wikipedia URL."
                )
            wikipedia_urls[atomic_number] = wikipedia_url

    missing_atomic_numbers = sorted(
        set(range(1, 119)).difference(wikipedia_urls)
    )
    if missing_atomic_numbers:
        raise ValueError(
            "Wikipedia links CSV is missing atomic numbers: "
            + ", ".join(map(str, missing_atomic_numbers))
            + "."
        )
    return wikipedia_urls


def get_element_wikipedia_url(atomic_number: int) -> str:
    if not 1 <= atomic_number <= 118:
        raise ValueError(
            f"Atomic number must be between 1 and 118, got {atomic_number}."
        )
    return _load_element_wikipedia_urls()[atomic_number]


def get_element_by_atomic_number(
    atomic_number: int,
    database_path: Path = DATABASE_PATH,
) -> dict[str, object] | None:
    with _connect(database_path) as connection:
        rows = _records(
            connection,
            'SELECT * FROM "elements" WHERE "Z" = ?',
            (atomic_number,),
        )
    return rows[0] if rows else None


def get_element_connections(
    atomic_number: int,
    database_path: Path = DATABASE_PATH,
) -> dict[str, tuple[dict[str, object], ...]]:
    queries = {
        "applications": (
            'SELECT * FROM "applications" WHERE "Z" = ? ORDER BY "id"',
        ),
        "compounds": (
            'SELECT c.* FROM "compounds" AS c '
            'JOIN "element_compounds" AS ec ON ec."id_zwiazku" = c."id" '
            'WHERE ec."Z" = ? ORDER BY c."id"',
        ),
        "minerals": (
            'SELECT m.* FROM "minerals" AS m '
            'JOIN "mineral_elements" AS me ON me."id_mineralu" = m."id" '
            'WHERE me."Z" = ? ORDER BY m."id"',
        ),
        "alloys": (
            'SELECT a.* FROM "alloys" AS a '
            'JOIN "alloy_composition" AS ac ON ac."id_stopu" = a."id" '
            'WHERE ac."Z" = ? ORDER BY a."id"',
        ),
        "isotopes": (
            'SELECT * FROM "isotopes" WHERE "Z" = ? ORDER BY "id"',
        ),
        "records": (
            'SELECT * FROM "element_records" WHERE "Z" = ? ORDER BY "id"',
        ),
        "study_progress": (
            'SELECT * FROM "study_progress" WHERE "Z" = ?',
        ),
    }
    with _connect(database_path) as connection:
        return {
            name: _records(connection, query, (atomic_number,))
            for name, (query,) in queries.items()
        }


def get_connected_elements(
    atomic_number: int,
    database_path: Path = DATABASE_PATH,
) -> tuple[dict[str, object], ...]:
    query = """
        WITH connected_z AS (
            SELECT related."Z"
            FROM "element_compounds" AS selected
            JOIN "element_compounds" AS related
              ON related."id_zwiazku" = selected."id_zwiazku"
            WHERE selected."Z" = ? AND related."Z" != ?
            UNION
            SELECT related."Z"
            FROM "mineral_elements" AS selected
            JOIN "mineral_elements" AS related
              ON related."id_mineralu" = selected."id_mineralu"
            WHERE selected."Z" = ? AND related."Z" != ?
            UNION
            SELECT related."Z"
            FROM "alloy_composition" AS selected
            JOIN "alloy_composition" AS related
              ON related."id_stopu" = selected."id_stopu"
            WHERE selected."Z" = ? AND related."Z" != ?
        )
        SELECT e.*
        FROM "elements" AS e
        JOIN connected_z AS connected ON connected."Z" = e."Z"
        ORDER BY e."Z"
    """
    parameters = (atomic_number,) * 6
    with _connect(database_path) as connection:
        return _records(connection, query, parameters)
