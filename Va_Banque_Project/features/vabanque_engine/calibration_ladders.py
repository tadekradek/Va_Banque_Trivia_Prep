from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from random import sample
import sqlite3

from shared.config import DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "calibration_ladders.sqlite3"
TABLE_NAME = "Sheet1"
LEVEL_COLUMNS = ("1", "2", "3", "4", "5")
REQUIRED_COLUMNS = (
    "Level_1_hierarchy",
    "Kategoria",
    *LEVEL_COLUMNS,
)


@dataclass(frozen=True)
class CalibrationLadder:
    level_1_hierarchy: str
    category: str
    levels: tuple[str, str, str, str, str]

    def as_prompt_value(self) -> dict[str, str]:
        return {
            "category": self.category,
            **{
                str(level): value
                for level, value in enumerate(self.levels, start=1)
            },
        }


def load_calibration_ladders(
    database_path: Path = DATABASE_PATH,
) -> tuple[CalibrationLadder, ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Calibration ladder database not found: {database_path}. "
            "Run `python import_datasets.py --file calibration_ladders.xlsx` "
            "from Va_Banque_Project."
        )

    with sqlite3.connect(database_path) as connection:
        columns = {
            str(row[1])
            for row in connection.execute(
                f'PRAGMA table_info("{TABLE_NAME}")'
            )
        }
        missing_columns = set(REQUIRED_COLUMNS) - columns
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(
                f"Calibration ladder database is missing columns: {missing}. "
                "Re-import it with `python import_datasets.py --file "
                "calibration_ladders.xlsx --force`."
            )

        quoted_columns = ", ".join(
            f'"{column}"' for column in REQUIRED_COLUMNS
        )
        rows = connection.execute(
            f'SELECT {quoted_columns} FROM "{TABLE_NAME}"'
        ).fetchall()

    ladders: list[CalibrationLadder] = []
    for row_number, row in enumerate(rows, start=2):
        values = tuple(
            str(value).strip() if value is not None else ""
            for value in row
        )
        if not all(values):
            raise ValueError(
                f"Calibration ladder row {row_number} contains an empty "
                "required value."
            )
        ladders.append(
            CalibrationLadder(
                level_1_hierarchy=values[0],
                category=values[1],
                levels=(values[2], values[3], values[4], values[5], values[6]),
            )
        )

    if not ladders:
        raise ValueError("The calibration ladder database contains no rows.")
    return tuple(ladders)


def sample_calibration_ladders(
    level_1_hierarchy: str,
    *,
    sample_size: int = 10,
    database_path: Path = DATABASE_PATH,
) -> tuple[CalibrationLadder, ...]:
    if not level_1_hierarchy.strip():
        raise ValueError("A level-1 category is required for calibration.")
    if (
        isinstance(sample_size, bool)
        or not isinstance(sample_size, int)
        or sample_size < 1
    ):
        raise ValueError("Calibration sample size must be a positive integer.")

    excluded_hierarchy = level_1_hierarchy.strip().casefold()
    candidates = tuple(
        dict.fromkeys(
            ladder
            for ladder in load_calibration_ladders(database_path)
            if ladder.level_1_hierarchy.casefold() != excluded_hierarchy
        )
    )
    if not candidates:
        raise ValueError(
            "No calibration ladder rows remain after excluding level-1 "
            f"category {level_1_hierarchy!r}."
        )

    return tuple(sample(candidates, min(sample_size, len(candidates))))
