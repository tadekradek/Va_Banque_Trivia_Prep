from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from features.chemical_elements.data import DATABASE_PATH as ELEMENTS_DATABASE_PATH
from features.chemical_elements.data import WORKBOOK_PATH as ELEMENTS_WORKBOOK_PATH
from features.chemical_elements.data import ensure_database
from features.paintings_world.data import (
    CSV_PATH as PAINTINGS_CSV_PATH,
    DATABASE_PATH as PAINTINGS_DATABASE_PATH,
    WORKBOOK_PATH as PAINTINGS_WORKBOOK_PATH,
    import_paintings_csv,
    import_paintings_workbook,
)
from features.vabanque_engine_v2.data import (
    DATABASE_PATH as V2_ANSWER_DISTRIBUTIONS_DATABASE_PATH,
    SOURCE_CSV_NAME as V2_ANSWER_DISTRIBUTIONS_SOURCE_NAME,
    WEIGHTS_SOURCE_PATH as V1_DOMAIN_WEIGHTS_SOURCE_PATH,
    import_phase1_database,
    phase1_database_is_current,
)
from shared.config import DATABASE_DIR, DATA_DIR
from shared.tabular_database import import_csv, import_workbook


@dataclass(frozen=True)
class CsvImport:
    database_path: Path
    indexes: tuple[str, ...]
    delimiter: str = ","


_CSV_IMPORTS = {
    "118_elements_wikipedia.csv": CsvImport(
        DATABASE_DIR / "118_elements_wikipedia.sqlite3",
        ("Atomic Number",),
    ),
    "country_metadata.csv": CsvImport(
        DATABASE_DIR / "country_metadata.sqlite3",
        ("country_iso_a3",),
    ),
    "geography_database.csv": CsvImport(
        DATABASE_DIR / "geography_database.sqlite3",
        ("feature_type", "feature_id", "country_iso_a3"),
    ),
    "minerals_export.csv": CsvImport(
        DATABASE_DIR / "minerals_export.sqlite3",
        ("id", "nazwa"),
    ),
    "music_trivia_world.csv": CsvImport(
        DATABASE_DIR / "music_trivia_world.sqlite3",
        ("position",),
    ),
    "vabanque_domains.csv": CsvImport(
        DATABASE_DIR / "vabanque_domains.sqlite3",
        ("domain_id", "parent_domain_id"),
    ),
    "vabanque_question_types.csv": CsvImport(
        DATABASE_DIR / "vabanque_question_types.sqlite3",
        ("type_id", "family_id"),
    ),
    V2_ANSWER_DISTRIBUTIONS_SOURCE_NAME: CsvImport(
        V2_ANSWER_DISTRIBUTIONS_DATABASE_PATH,
        ("domain_id", "hierarchy_level"),
    ),
    "vabanque_question_types.csv": CsvImport(
        DATABASE_DIR / "vabanque_question_types.sqlite3",
        ("type_id", "family_id"),
    ),
    "pierwiastki_chemiczne_118.csv": CsvImport(
        DATABASE_DIR / "pierwiastki_chemiczne_118.sqlite3",
        ("Liczba atomowa", "Symbol"),
    ),
    "world_coor.csv": CsvImport(
        DATABASE_DIR / "world_coor.sqlite3",
        ("name_en",),
        " ",
    ),
    "world_coor_comma_separated.csv": CsvImport(
        DATABASE_DIR / "world_coor_comma_separated.sqlite3",
        ("name_en",),
    ),
}
_WORKBOOK_IMPORTS = {
    "calibration_ladders.xlsx": DATABASE_DIR / "calibration_ladders.sqlite3",
    "type_of_question.xlsx": DATABASE_DIR / "type_of_question.sqlite3",
    "paintings_poland_final.xlsx": DATABASE_DIR / "paintings_poland_final.sqlite3",
}


def _import_source(source_path: Path, force: bool) -> None:
    if source_path.name == ELEMENTS_WORKBOOK_PATH.name:
        if force or not ELEMENTS_DATABASE_PATH.is_file():
            ensure_database(source_path, ELEMENTS_DATABASE_PATH)
            print(f"Imported {source_path.name} -> {ELEMENTS_DATABASE_PATH.name}")
        else:
            print(f"Already imported: {source_path.name}")
        return

    if source_path.name == PAINTINGS_WORKBOOK_PATH.name:
        if PAINTINGS_DATABASE_PATH.is_file():
            print(
                "Preserved app-managed paintings database; "
                "--force does not overwrite painting changes."
            )
            return
        if PAINTINGS_CSV_PATH.is_file():
            import_paintings_csv(
                PAINTINGS_CSV_PATH,
                PAINTINGS_DATABASE_PATH,
                PAINTINGS_CSV_PATH,
            )
            print(
                f"Restored paintings database from "
                f"{PAINTINGS_CSV_PATH.name}"
            )
        else:
            import_paintings_workbook(
                source_path,
                PAINTINGS_DATABASE_PATH,
                PAINTINGS_CSV_PATH,
            )
            print(f"Imported {source_path.name} -> {PAINTINGS_DATABASE_PATH.name}")
        return

    if source_path.name == V2_ANSWER_DISTRIBUTIONS_SOURCE_NAME:
        if (
            not force
            and phase1_database_is_current(
                source_path,
                V1_DOMAIN_WEIGHTS_SOURCE_PATH,
                V2_ANSWER_DISTRIBUTIONS_DATABASE_PATH,
            )
        ):
            print(f"Already imported: {source_path.name}")
            return
        import_phase1_database(
            source_path,
            V1_DOMAIN_WEIGHTS_SOURCE_PATH,
            V2_ANSWER_DISTRIBUTIONS_DATABASE_PATH,
        )
        print(
            f"Imported {source_path.name} with V1 category weights -> "
            f"{V2_ANSWER_DISTRIBUTIONS_DATABASE_PATH.name}"
        )
        return

    if source_path.suffix.casefold() == ".csv":
        settings = _CSV_IMPORTS.get(source_path.name)
        database_path = (
            settings.database_path
            if settings is not None
            else DATABASE_DIR / f"{source_path.stem}.sqlite3"
        )
        if database_path.is_file() and not force:
            print(f"Already imported: {source_path.name}")
            return
        import_csv(
            source_path,
            database_path,
            delimiter=settings.delimiter if settings else ",",
            indexes=settings.indexes if settings else (),
        )
        print(f"Imported {source_path.name} -> {database_path.name}")
        return

    if source_path.suffix.casefold() == ".xlsx":
        database_path = _WORKBOOK_IMPORTS.get(
            source_path.name,
            DATABASE_DIR / f"{source_path.stem}.sqlite3",
        )
        if database_path.is_file() and not force:
            print(f"Already imported: {source_path.name}")
            return
        import_workbook(source_path, database_path)
        print(f"Imported {source_path.name} -> {database_path.name}")
        return

    raise ValueError(f"Unsupported dataset type: {source_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Import the external CSV and Excel datasets into SQLite. "
            "The app reads the databases, not these source files."
        )
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-import existing databases from their source files.",
    )
    parser.add_argument(
        "--file",
        type=Path,
        action="append",
        help="Import only this file in the data directory; may be repeated.",
    )
    arguments = parser.parse_args()

    DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    if arguments.file:
        sources = tuple(
            path if path.is_absolute() else DATA_DIR / path
            for path in arguments.file
        )
    else:
        expected_sources = (
            ELEMENTS_WORKBOOK_PATH,
            PAINTINGS_WORKBOOK_PATH,
            *(DATA_DIR / name for name in _WORKBOOK_IMPORTS),
            *(DATA_DIR / name for name in _CSV_IMPORTS),
        )
        sources = expected_sources

    for source_path in sources:
        _import_source(source_path, arguments.force)


if __name__ == "__main__":
    main()
