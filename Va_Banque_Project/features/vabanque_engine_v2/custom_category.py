from __future__ import annotations

import json
from pathlib import Path
import random
import sqlite3
from contextlib import closing

from features.vabanque_engine_v2.data import (
    AnswerTypePromptContext,
    DATABASE_PATH,
)


_CATEGORY_ROW_COLUMNS = (
    "domain_id",
    "domain_path",
    "hierarchy_level",
    "ocena",
    "dominujaca_klasa",
    "dominujaca_waga",
    "rozklad",
    "rozklad_json",
)
_RESPONSE_FIELDS = (
    "domain_id",
    "domain_path",
    "hierarchy_level",
    "ocena",
    "dominujaca_klasa",
    "dominujaca_waga",
    "rozklad",
    "rozklad_json",
)
_LEVEL_COUNTS = {1: 3, 2: 4, 3: 3}
_ALLOWED_LEVEL1_CATEGORIES = {
    "Nauki przyrodnicze",
    "Nauki ścisłe",
    "Historia",
    "Geografia",
    "Film",
    "Seriale",
    "Telewizja",
    "Muzyka",
    "Literatura",
    "Sport",
    "Media",
    "Internet",
    "Gry",
    "Sztuka",
    "Scena",
    "Kulinaria",
    "Życie codzienne",
    "Nauki społeczne",
    "Humanistyka",
    "Wierzenia",
    "Technika",
    "Ludzie",
    "Organizacje",
    "Polska",
    "Język",
    "Przyroda",
    "Medycyna",
    "Biznes",
    "Wojskowość",
    "Symbole",
    "Ciekawostki",
}
_ALLOWED_ANSWER_CLASSES = {
    "osoba",
    "miejsce",
    "rok/data",
    "liczba",
    "tytuł dzieła",
    "nazwa własna",
    "termin/pojęcie",
    "organizm (gatunek)",
    "przedmiot/rzecz",
    "wyrażenie/fraza",
    "instytucja/organizacja",
    "wydarzenie",
    "postać fikcyjna/mityczna",
    "substancja/pierwiastek",
    "słowo",
}
_EXPECTED_GRADES = {
    "narzucająca": lambda weight: weight >= 60,
    "średnia": lambda weight: 40 <= weight < 60,
    "otwarta": lambda weight: weight < 40,
}


def sample_custom_category_examples(
    database_path: Path = DATABASE_PATH,
    *,
    rng: random.Random | None = None,
) -> tuple[dict[str, object], ...]:
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(
            f"Vabanque Engine v2 database not found: {database_path}."
        )

    column_sql = ", ".join(f'"{column}"' for column in _CATEGORY_ROW_COLUMNS)
    with closing(sqlite3.connect(database_path)) as connection:
        rows = connection.execute(
            f"SELECT {column_sql} FROM records "
            "ORDER BY domain_id"
        ).fetchall()

    branches: dict[str, dict[int, list[dict[str, object]]]] = {}
    seen_domain_ids: set[str] = set()
    for raw_row in rows:
        record = _category_row_from_database(raw_row)
        domain_id = str(record["domain_id"])
        if domain_id in seen_domain_ids:
            raise ValueError(
                f"V2 category domain IDs must be unique: {domain_id!r}."
            )
        seen_domain_ids.add(domain_id)

        parts = tuple(
            part.strip() for part in str(record["domain_path"]).split(">")
        )
        level = int(record["hierarchy_level"])
        if len(parts) != level or any(not part for part in parts):
            raise ValueError(
                f"V2 category {domain_id!r} has an inconsistent hierarchy path."
            )
        branch = parts[0]
        branches.setdefault(branch, {}).setdefault(level, []).append(record)

    for branch, records_by_level in branches.items():
        if len(records_by_level.get(1, ())) != 1:
            raise ValueError(
                f"V2 category branch {branch!r} must have exactly one "
                "level-1 record."
            )

    random_source = rng if rng is not None else random.Random()
    roots = list(branches)
    level2_only = [
        branch
        for branch, records_by_level in branches.items()
        if records_by_level.get(2) and not records_by_level.get(3)
    ]
    shared_level2_and_3 = [
        branch
        for branch, records_by_level in branches.items()
        if records_by_level.get(2) and records_by_level.get(3)
    ]
    random_source.shuffle(level2_only)
    random_source.shuffle(shared_level2_and_3)

    selected_level2 = level2_only[:4]
    if len(selected_level2) < 4:
        needed_shared = 4 - len(selected_level2)
        available_shared = len(shared_level2_and_3)
        available_level3_roots = sum(
            bool(records_by_level.get(3))
            for records_by_level in branches.values()
        )
        if (
            available_shared < needed_shared
            or available_level3_roots - needed_shared < _LEVEL_COUNTS[3]
        ):
            raise ValueError(
                "Custom category examples require four level-2 and three "
                "level-3 categories from seven different branches."
            )
        selected_level2.extend(shared_level2_and_3[:needed_shared])

    remaining_level3 = [
        branch
        for branch, records_by_level in branches.items()
        if records_by_level.get(3) and branch not in selected_level2
    ]
    if len(remaining_level3) < _LEVEL_COUNTS[3]:
        raise ValueError(
            "Custom category examples require three level-3 categories "
            "from branches not used by the level-2 examples."
        )
    selected_level3 = random_source.sample(
        remaining_level3,
        _LEVEL_COUNTS[3],
    )
    used_branches = set(selected_level2) | set(selected_level3)
    remaining_roots = [
        branch for branch in roots if branch not in used_branches
    ]
    if len(remaining_roots) < _LEVEL_COUNTS[1]:
        raise ValueError(
            "Custom category examples require ten different level-1 branches."
        )
    selected_level1 = random_source.sample(
        remaining_roots,
        _LEVEL_COUNTS[1],
    )

    examples = [
        random_source.choice(branches[branch][1])
        for branch in selected_level1
    ]
    examples.extend(
        random_source.choice(branches[branch][2])
        for branch in selected_level2
    )
    examples.extend(
        random_source.choice(branches[branch][3])
        for branch in selected_level3
    )
    return tuple(examples)


def build_custom_category_prompt(
    topic: str,
    examples: tuple[dict[str, object], ...],
) -> str:
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("A custom category title is required.")
    if len(examples) != sum(_LEVEL_COUNTS.values()):
        raise ValueError("Exactly ten database examples are required.")

    expected_levels = (
        (1,) * _LEVEL_COUNTS[1]
        + (2,) * _LEVEL_COUNTS[2]
        + (3,) * _LEVEL_COUNTS[3]
    )
    branches: set[str] = set()
    lines: list[str] = []
    for example, expected_level in zip(
        examples,
        expected_levels,
        strict=True,
    ):
        if tuple(example) != _CATEGORY_ROW_COLUMNS:
            raise ValueError("A database example has an unexpected row shape.")
        if example.get("hierarchy_level") != expected_level:
            raise ValueError(
                "Database examples must be ordered as 3 level-1, "
                "4 level-2, then 3 level-3 rows."
            )
        branch = str(example["domain_path"]).split(">", 1)[0].strip()
        if branch in branches:
            raise ValueError(
                "Each database example must come from a different "
                "level-1 branch."
            )
        branches.add(branch)
        lines.append(json.dumps(example, ensure_ascii=False))

    return (
        f"Temat: {topic.strip()}\n\n"
        "Przykłady z bazy:\n"
        + "\n".join(lines)
    )


def parse_custom_category_response(
    content: str,
) -> AnswerTypePromptContext:
    try:
        payload = json.loads(content)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("The generated custom category is not valid JSON.") from error
    if not isinstance(payload, dict) or tuple(payload) != _RESPONSE_FIELDS:
        raise ValueError(
            "The generated custom category must contain exactly the eight "
            "database fields in the required order."
        )

    domain_id = _required_text(payload, "domain_id")
    domain_path = _required_text(payload, "domain_path")
    grade = _required_text(payload, "ocena")
    dominant_class = _required_text(payload, "dominujaca_klasa")
    distribution_text = _required_text(payload, "rozklad")
    level = payload["hierarchy_level"]
    dominant_weight = payload["dominujaca_waga"]
    raw_distribution = payload["rozklad_json"]
    if (
        isinstance(level, bool)
        or not isinstance(level, int)
        or isinstance(dominant_weight, bool)
        or not isinstance(dominant_weight, int)
        or not isinstance(raw_distribution, dict)
    ):
        raise ValueError("The generated custom category has invalid field types.")

    path_parts = tuple(part.strip() for part in domain_path.split(">"))
    if (
        level not in (1, 2, 3)
        or len(path_parts) != level
        or any(not part for part in path_parts)
        or path_parts[0] not in _ALLOWED_LEVEL1_CATEGORIES
    ):
        raise ValueError(
            "The generated category has an invalid level or hierarchy path."
        )

    distribution: list[tuple[str, int]] = []
    for class_name, weight in raw_distribution.items():
        if (
            not isinstance(class_name, str)
            or class_name not in _ALLOWED_ANSWER_CLASSES
            or isinstance(weight, bool)
            or not isinstance(weight, int)
            or weight < 5
            or weight % 5
        ):
            raise ValueError(
                "The generated answer-class distribution has an invalid class "
                "or weight."
            )
        distribution.append((class_name, weight))
    if (
        not distribution
        or sum(weight for _, weight in distribution) != 100
        or any(
            distribution[index][1] < distribution[index + 1][1]
            for index in range(len(distribution) - 1)
        )
    ):
        raise ValueError(
            "The generated answer-class weights must be sorted and sum to 100."
        )

    distribution_by_class = dict(distribution)
    expected_distribution_text = "; ".join(
        f"{class_name} {weight}" for class_name, weight in distribution
    )
    maximum_weight = max(distribution_by_class.values())
    if (
        distribution_text != expected_distribution_text
        or dominant_class not in distribution_by_class
        or distribution_by_class[dominant_class] != dominant_weight
        or dominant_weight != maximum_weight
    ):
        raise ValueError(
            "The generated dominant class and distribution fields do not match."
        )
    if grade not in _EXPECTED_GRADES or not _EXPECTED_GRADES[grade](
        dominant_weight
    ):
        raise ValueError(
            "The generated category grade does not match its dominant weight."
        )

    return AnswerTypePromptContext(
        domain_id=domain_id,
        domain_path=domain_path,
        ocena=grade,
        rozklad=distribution_text,
        answer_class_distribution=tuple(distribution),
    )


def _category_row_from_database(raw_row: tuple[object, ...]) -> dict[str, object]:
    values = dict(zip(_CATEGORY_ROW_COLUMNS, raw_row, strict=True))
    text_values: dict[str, str] = {}
    for field in ("domain_id", "domain_path", "ocena", "dominujaca_klasa", "rozklad"):
        value = values[field]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"V2 category row has an invalid {field} field.")
        text_values[field] = value.strip()
    hierarchy_level = _database_integer(
        values["hierarchy_level"],
        "hierarchy_level",
    )
    dominant_weight = _database_integer(
        values["dominujaca_waga"],
        "dominujaca_waga",
    )
    if hierarchy_level not in (1, 2, 3):
        raise ValueError("V2 category rows must have hierarchy levels 1 to 3.")
    try:
        distribution = json.loads(str(values["rozklad_json"]))
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError(
            f"V2 category {text_values['domain_id']!r} has invalid rozklad_json."
        ) from error
    if not isinstance(distribution, dict):
        raise ValueError(
            f"V2 category {text_values['domain_id']!r} has invalid rozklad_json."
        )
    return {
        "domain_id": text_values["domain_id"],
        "domain_path": text_values["domain_path"],
        "hierarchy_level": hierarchy_level,
        "ocena": text_values["ocena"],
        "dominujaca_klasa": text_values["dominujaca_klasa"],
        "dominujaca_waga": dominant_weight,
        "rozklad": text_values["rozklad"],
        "rozklad_json": distribution,
    }


def _database_integer(value: object, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"V2 category field {field} must be an integer.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as error:
        try:
            numeric = float(value)
        except (TypeError, ValueError) as nested_error:
            raise ValueError(
                f"V2 category field {field} must be an integer."
            ) from nested_error
        if not numeric.is_integer():
            raise ValueError(
                f"V2 category field {field} must be an integer."
            ) from error
        parsed = int(numeric)
    return parsed


def _required_text(payload: dict[str, object], field: str) -> str:
    value = payload[field]
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"The generated custom category must contain non-empty {field}."
        )
    return value.strip()
