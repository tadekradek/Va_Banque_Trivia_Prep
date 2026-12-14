from __future__ import annotations

import csv
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Generator

from shared.config import DATABASE_DIR, DATA_DIR


WORKBOOK_PATH = DATA_DIR / "paintings_world_final.xlsx"
DATABASE_PATH = DATABASE_DIR / "paintings_world_final.sqlite3"
CSV_PATH = DATA_DIR / "paintings_world_final.csv"
IMAGES_DIRECTORY = Path(r"G:\Paintings_World")

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass(frozen=True)
class Painting:
    painting_id: str
    polish_title: str
    english_title: str
    artist: str
    category: str
    details: tuple[tuple[str, str], ...]


def _json_value(value: object) -> object:
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return value


def _inventory_from_workbook(workbook_path: Path) -> tuple[
    tuple[object, ...], dict[int, tuple[object, ...]], int
]:
    from openpyxl import load_workbook

    if not workbook_path.is_file():
        raise FileNotFoundError(f"Paintings workbook not found: {workbook_path}")
    workbook = load_workbook(workbook_path, data_only=True, read_only=True)
    try:
        if not workbook.worksheets:
            raise ValueError("The paintings workbook does not contain a worksheet.")
        sheet = workbook.worksheets[0]
        header = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if header is None or len(header) < 4:
            raise ValueError("The paintings workbook has an invalid header row.")
        rows: dict[int, tuple[object, ...]] = {}
        max_row = sheet.max_row
        for row_number, values in enumerate(
            sheet.iter_rows(min_row=2, values_only=True),
            start=2,
        ):
            row = tuple(_json_value(value) for value in values)
            if any(value is not None for value in row):
                rows[row_number] = row
        return tuple(header), rows, max_row
    finally:
        workbook.close()


@contextmanager
def _connect(database_path: Path) -> Generator[sqlite3.Connection, None, None]:
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Paintings database not found: {database_path}. "
            "Run `python import_datasets.py` from Va_Banque_Project first."
        )
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def read_painting_inventory(
    database_path: Path = DATABASE_PATH,
) -> tuple[tuple[object, ...], dict[int, tuple[object, ...]], int]:
    with _connect(database_path) as connection:
        metadata = dict(
            connection.execute(
                "SELECT key, value FROM dataset_metadata"
            ).fetchall()
        )
        headers = tuple(json.loads(metadata["headers"]))
        max_row = int(metadata["max_row"])
        rows = {
            int(row_number): tuple(json.loads(values_json))
            for row_number, values_json in connection.execute(
                "SELECT row_number, values_json FROM painting_rows "
                "ORDER BY row_number"
            )
        }
    return headers, rows, max_row


def _write_csv_temp(
    headers: tuple[object, ...],
    rows: dict[int, tuple[object, ...]],
    max_row: int,
    directory: Path,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8-sig",
        newline="",
        dir=directory,
        prefix="paintings-world-",
        suffix=".csv.tmp",
        delete=False,
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)
        writer = csv.writer(temporary_file, lineterminator="\n")
        writer.writerow(headers)
        for row_number in range(2, max_row + 1):
            values = rows.get(row_number, ())
            writer.writerow(
                tuple(values[: len(headers)])
                + (None,) * max(0, len(headers) - len(values))
            )
    return temporary_path


def save_painting_inventory(
    rows: dict[int, tuple[object, ...]],
    max_row: int,
    *,
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_PATH,
) -> None:
    headers, _, _ = read_painting_inventory(database_path)
    if max_row < 1:
        raise ValueError("Paintings inventory row count must be positive.")
    normalized_rows: dict[int, tuple[object, ...]] = {}
    for row_number, values in rows.items():
        if row_number < 2 or row_number > max_row:
            raise ValueError(f"Invalid paintings inventory row: {row_number}.")
        if len(values) > len(headers):
            raise ValueError(
                f"Painting row {row_number} has more values than its header."
            )
        normalized_rows[row_number] = tuple(
            _json_value(value) for value in values
        )

    temporary_csv = _write_csv_temp(headers, normalized_rows, max_row, csv_path.parent)
    previous_csv = csv_path.read_bytes() if csv_path.is_file() else None
    csv_replaced = False
    try:
        with _connect(database_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM painting_rows")
            connection.executemany(
                "INSERT INTO painting_rows (row_number, values_json) VALUES (?, ?)",
                (
                    (
                        row_number,
                        json.dumps(values, ensure_ascii=False),
                    )
                    for row_number, values in sorted(normalized_rows.items())
                ),
            )
            connection.execute(
                "UPDATE dataset_metadata SET value = ? WHERE key = 'max_row'",
                (str(max_row),),
            )
            os.replace(temporary_csv, csv_path)
            csv_replaced = True
            connection.commit()
    except Exception:
        if csv_replaced:
            if previous_csv is None:
                csv_path.unlink(missing_ok=True)
            else:
                csv_path.write_bytes(previous_csv)
        raise
    finally:
        if temporary_csv.exists():
            temporary_csv.unlink()
    load_paintings.cache_clear()


def import_paintings_workbook(
    workbook_path: Path = WORKBOOK_PATH,
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_PATH,
) -> None:
    headers, rows, max_row = _inventory_from_workbook(Path(workbook_path))
    _create_paintings_database(
        headers,
        rows,
        max_row,
        Path(workbook_path).name,
        Path(database_path),
    )
    save_painting_inventory(
        rows,
        max_row,
        database_path=Path(database_path),
        csv_path=Path(csv_path),
    )


def import_paintings_csv(
    source_path: Path,
    database_path: Path = DATABASE_PATH,
    csv_path: Path = CSV_PATH,
) -> None:
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Paintings CSV not found: {source_path}")
    with source_path.open(encoding="utf-8-sig", newline="") as csv_file:
        reader = csv.reader(csv_file)
        headers = tuple(next(reader, ()))
        if len(headers) < 4:
            raise ValueError("The paintings CSV has an invalid header row.")
        rows: dict[int, tuple[object, ...]] = {}
        max_row = 1
        for row_number, values in enumerate(reader, start=2):
            max_row = row_number
            row_values = [value if value != "" else None for value in values]
            if row_values:
                numeric_id = _numeric_id(row_values[0])
                if numeric_id is not None:
                    row_values[0] = numeric_id
            row = tuple(row_values)
            if len(row) > len(headers):
                raise ValueError(
                    f"Paintings CSV row {row_number} has more values than its header."
                )
            if any(value is not None for value in row):
                rows[row_number] = row
    _create_paintings_database(
        headers,
        rows,
        max_row,
        source_path.name,
        Path(database_path),
    )
    save_painting_inventory(
        rows,
        max_row,
        database_path=Path(database_path),
        csv_path=Path(csv_path),
    )


def _create_paintings_database(
    headers: tuple[object, ...],
    rows: dict[int, tuple[object, ...]],
    max_row: int,
    source_filename: str,
    database_path: Path,
) -> None:
    database_path = Path(database_path)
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
                connection.executescript(
                    "CREATE TABLE dataset_metadata "
                    "(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
                    "CREATE TABLE painting_rows "
                    "(row_number INTEGER PRIMARY KEY, values_json TEXT NOT NULL);"
                )
                connection.executemany(
                    "INSERT INTO dataset_metadata VALUES (?, ?)",
                    (
                        ("headers", json.dumps(headers, ensure_ascii=False)),
                        ("max_row", str(max_row)),
                        ("source_filename", source_filename),
                    ),
                )
                connection.executemany(
                    "INSERT INTO painting_rows VALUES (?, ?)",
                    (
                        (
                            row_number,
                            json.dumps(values, ensure_ascii=False),
                        )
                        for row_number, values in sorted(rows.items())
                    ),
                )
        finally:
            connection.close()
        os.replace(temporary_path, database_path)
        temporary_path = None
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _numeric_id(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


@lru_cache(maxsize=1)
def load_paintings() -> tuple[Painting, ...]:
    headers, rows, _ = read_painting_inventory()
    paintings: list[Painting] = []
    seen_ids: set[str] = set()
    for values in rows.values():
        painting_id = _numeric_id(values[0] if values else None)
        if painting_id is None:
            continue
        painting_id_text = str(painting_id)
        if painting_id_text in seen_ids:
            raise ValueError(f"Duplicate painting ID in database: {painting_id_text}")
        seen_ids.add(painting_id_text)

        def cell(index: int) -> str:
            return str(values[index] or "").strip() if index < len(values) else ""

        polish_title = cell(1)
        english_title = cell(2)
        artist = cell(3)
        if not polish_title or not english_title or not artist:
            raise ValueError(
                f"Painting {painting_id_text} must have Polish and English titles "
                "and an artist."
            )
        details = tuple(
            (str(headers[index] or f"Column {index + 1}"), cell(index))
            for index in range(5, min(len(headers), len(values)))
            if cell(index)
        )
        paintings.append(
            Painting(
                painting_id=painting_id_text,
                polish_title=polish_title,
                english_title=english_title,
                artist=artist,
                category=cell(5),
                details=details,
            )
        )
    if not paintings:
        raise ValueError("No complete painting records were found in the database.")
    return tuple(paintings)


@lru_cache(maxsize=1)
def load_painting_images() -> dict[str, Path]:
    if not IMAGES_DIRECTORY.is_dir():
        raise ValueError(f"Painting image folder not found: {IMAGES_DIRECTORY}")
    image_paths_by_id: dict[str, list[Path]] = {}
    for image_path in IMAGES_DIRECTORY.iterdir():
        if image_path.is_file() and image_path.suffix.lower() in _IMAGE_EXTENSIONS:
            image_paths_by_id.setdefault(image_path.stem, []).append(image_path)
    return {
        painting_id: preferred_painting_image_path(image_paths)
        for painting_id, image_paths in image_paths_by_id.items()
    }


def preferred_painting_image_path(
    image_paths: tuple[Path, ...] | list[Path],
) -> Path:
    """Choose the largest file as canonical when an ID has duplicate images."""
    if not image_paths:
        raise ValueError("At least one painting image path is required.")
    return max(
        image_paths,
        key=lambda image_path: (
            image_path.stat().st_size,
            image_path.suffix.casefold() == ".jpg",
            image_path.name.casefold(),
        ),
    )
