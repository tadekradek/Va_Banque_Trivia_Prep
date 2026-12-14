from __future__ import annotations

import csv
import hashlib
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from typing import Iterable, Iterator, TextIO

from openpyxl import load_workbook


_BATCH_SIZE = 1000
_MAX_CSV_FIELD_SIZE = 1_000_000_000


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _normalise_headers(headers: Iterable[object]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for column_number, raw_header in enumerate(headers, start=1):
        header = str(raw_header).strip() if raw_header is not None else ""
        if not header:
            header = f"column_{column_number}"
        if header.casefold() in seen:
            raise ValueError(f"Dataset contains duplicate column {header!r}.")
        seen.add(header.casefold())
        result.append(header)
    if not result:
        raise ValueError("Dataset must have a header row.")
    return tuple(result)


def _open_csv(path: Path, delimiter: str) -> tuple[TextIO, tuple[str, ...], Iterator[list[str]]]:
    csv.field_size_limit(_MAX_CSV_FIELD_SIZE)
    with path.open("rb") as binary_file:
        sample = binary_file.read(65536)
    try:
        sample.decode("utf-8-sig")
        encoding = "utf-8-sig"
    except UnicodeDecodeError:
        encoding = "cp1250"

    text_file = path.open("r", encoding=encoding, newline="")
    reader = csv.reader(text_file, delimiter=delimiter, skipinitialspace=delimiter == " ")
    try:
        headers = _normalise_headers(next(reader, ()))
    except Exception:
        text_file.close()
        raise
    return text_file, headers, iter(reader)


def _source_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for block in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _create_database(
    source_path: Path,
    database_path: Path,
    table_definitions: Iterable[tuple[str, tuple[str, ...], Iterable[Iterable[object]]]],
    indexes: dict[str, tuple[str, ...]],
) -> None:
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

        connection = sqlite3.connect(temporary_path)
        try:
            with connection:
                connection.execute(
                    "CREATE TABLE dataset_metadata "
                    "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
                )
                connection.executemany(
                    "INSERT INTO dataset_metadata VALUES (?, ?)",
                    (
                        ("source_filename", source_path.name),
                        ("source_sha256", _source_hash(source_path)),
                    ),
                )
                for table_name, headers, rows in table_definitions:
                    columns = ", ".join(
                        f"{_quote_identifier(header)} TEXT"
                        for header in headers
                    )
                    connection.execute(
                        f"CREATE TABLE {_quote_identifier(table_name)} ({columns})"
                    )
                    placeholders = ", ".join("?" for _ in headers)
                    insert_sql = (
                        f"INSERT INTO {_quote_identifier(table_name)} "
                        f"VALUES ({placeholders})"
                    )
                    batch: list[tuple[object, ...]] = []
                    for row_number, raw_row in enumerate(rows, start=2):
                        row = tuple(raw_row)
                        if len(row) != len(headers):
                            raise ValueError(
                                f"{source_path.name} row {row_number} does not "
                                "match its header width."
                            )
                        batch.append(
                            tuple(
                                None if value is None or value == "" else str(value)
                                for value in row
                            )
                        )
                        if len(batch) >= _BATCH_SIZE:
                            connection.executemany(insert_sql, batch)
                            batch.clear()
                    if batch:
                        connection.executemany(insert_sql, batch)

                    for index_number, column in enumerate(
                        indexes.get(table_name, ())
                    ):
                        if column in headers:
                            index_name = f"idx_{table_name}_{index_number}"
                            connection.execute(
                                f"CREATE INDEX {_quote_identifier(index_name)} "
                                f"ON {_quote_identifier(table_name)} "
                                f"({_quote_identifier(column)})"
                            )
        finally:
            connection.close()

        os.replace(temporary_path, database_path)
        temporary_path = None
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def import_csv(
    source_path: Path,
    database_path: Path,
    *,
    delimiter: str = ",",
    indexes: tuple[str, ...] = (),
) -> None:
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {source_path}")
    if len(delimiter) != 1:
        raise ValueError("CSV delimiter must be one character.")

    text_file, headers, rows = _open_csv(source_path, delimiter)
    try:
        _create_database(
            source_path,
            Path(database_path),
            (("records", headers, rows),),
            {"records": indexes},
        )
    finally:
        text_file.close()


def _sheet_table_name(sheet_name: str, used_names: set[str]) -> str:
    base_name = re.sub(r"\W+", "_", sheet_name.strip(), flags=re.UNICODE).strip("_")
    if not base_name:
        base_name = "sheet"
    if base_name[0].isdigit():
        base_name = f"sheet_{base_name}"
    table_name = base_name
    suffix = 2
    while table_name.casefold() in used_names:
        table_name = f"{base_name}_{suffix}"
        suffix += 1
    used_names.add(table_name.casefold())
    return table_name


def import_workbook(
    source_path: Path,
    database_path: Path,
) -> None:
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Dataset workbook not found: {source_path}")

    workbook = load_workbook(source_path, data_only=True, read_only=True)
    try:
        used_names: set[str] = set()
        table_definitions = []
        for worksheet in workbook.worksheets:
            rows = worksheet.iter_rows(values_only=True)
            headers = _normalise_headers(next(rows, ()))
            table_name = _sheet_table_name(worksheet.title, used_names)
            table_definitions.append((table_name, headers, rows))
        if not table_definitions:
            raise ValueError(f"Dataset workbook has no worksheets: {source_path}")
        _create_database(source_path, Path(database_path), table_definitions, {})
    finally:
        workbook.close()
