from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from random import Random

from features.vabanque_engine.calibration_ladders import (
    DATABASE_PATH as V1_CALIBRATION_DATABASE_PATH,
    load_calibration_ladders,
)
from features.vabanque_engine_v2.config import (
    CALIBRATION_LADDER_SAMPLE_SIZE,
    CATEGORY_DISTRIBUTIONS_DATABASE_PATH,
)
from features.vabanque_engine_v2.data import load_domains


@dataclass(frozen=True)
class CalibrationReference:
    main_category_id: str | None
    level_1_hierarchy: str
    category: str
    levels: tuple[str, str, str, str, str]

    def as_prompt_line(self) -> str:
        level_text = " ".join(
            f"{level}) {value}"
            for level, value in enumerate(self.levels, start=1)
        )
        return f"- {self.category}: {level_text}"


def load_calibration_references(
    database_path: Path = V1_CALIBRATION_DATABASE_PATH,
    categories_database_path: Path = CATEGORY_DISTRIBUTIONS_DATABASE_PATH,
    *,
    level1_domain_ids: dict[str, str] | None = None,
) -> tuple[CalibrationReference, ...]:
    if level1_domain_ids is None:
        domains = load_domains(categories_database_path)
        level1_domain_ids = {
            domain.domain_path.strip().casefold(): domain.domain_id
            for domain in domains
            if domain.hierarchy_level == 1
        }

    ladders = load_calibration_ladders(database_path)
    return tuple(
        CalibrationReference(
            main_category_id=level1_domain_ids.get(
                ladder.level_1_hierarchy.strip().casefold()
            ),
            level_1_hierarchy=ladder.level_1_hierarchy,
            category=ladder.category,
            levels=ladder.levels,
        )
        for ladder in ladders
    )


def sample_calibration_references(
    main_category_id: str,
    *,
    sample_size: int = CALIBRATION_LADDER_SAMPLE_SIZE,
    database_path: Path = V1_CALIBRATION_DATABASE_PATH,
    categories_database_path: Path = CATEGORY_DISTRIBUTIONS_DATABASE_PATH,
    level1_domain_ids: dict[str, str] | None = None,
    rng: Random | None = None,
) -> tuple[CalibrationReference, ...]:
    if not isinstance(main_category_id, str) or not main_category_id.strip():
        raise ValueError("A level-1 category ID is required for calibration.")
    if (
        isinstance(sample_size, bool)
        or not isinstance(sample_size, int)
        or sample_size < 1
    ):
        raise ValueError("Calibration sample size must be a positive integer.")

    candidates = tuple(
        dict.fromkeys(
            reference
            for reference in load_calibration_references(
                database_path,
                categories_database_path,
                level1_domain_ids=level1_domain_ids,
            )
            if reference.main_category_id != main_category_id
        )
    )
    if not candidates:
        raise ValueError(
            "No calibration rows remain after excluding level-1 category "
            f"{main_category_id!r}."
        )

    groups: dict[tuple[str, str], list[CalibrationReference]] = defaultdict(list)
    for reference in candidates:
        if reference.main_category_id is None:
            group_key = ("unmapped", reference.level_1_hierarchy.casefold())
        else:
            group_key = ("domain_id", reference.main_category_id)
        groups[group_key].append(reference)

    random_source = rng if rng is not None else Random()
    group_keys = list(groups)
    random_source.shuffle(group_keys)
    for references in groups.values():
        random_source.shuffle(references)

    selected: list[CalibrationReference] = []
    while len(selected) < min(sample_size, len(candidates)):
        for group_key in group_keys:
            if groups[group_key]:
                selected.append(groups[group_key].pop())
                if len(selected) == min(sample_size, len(candidates)):
                    break
    return tuple(selected)
