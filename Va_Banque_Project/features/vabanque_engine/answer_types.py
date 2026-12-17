from __future__ import annotations

import json
import math
from dataclasses import dataclass
from random import Random


@dataclass(frozen=True)
class AnswerTypeGroup:
    name: str
    probability: float
    types: tuple[str, ...]


def parse_answer_type_groups(content: str) -> tuple[AnswerTypeGroup, ...]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError("The response is not valid JSON.") from error

    if not isinstance(payload, dict) or not isinstance(payload.get("groups"), list):
        raise ValueError("The response must be a JSON object with a groups list.")
    if not payload["groups"]:
        raise ValueError("The groups list must contain at least one group.")

    groups: list[AnswerTypeGroup] = []
    seen_names: set[str] = set()
    percentage_probabilities: list[int] = []
    probability_format: str | None = None
    for index, record in enumerate(payload["groups"], start=1):
        if not isinstance(record, dict):
            raise ValueError(f"Group {index} must be a JSON object.")

        uses_percentage = (
            "group_name" in record or "selection_probability" in record
        )
        current_format = "percentage" if uses_percentage else "fraction"
        if probability_format is None:
            probability_format = current_format
        elif probability_format != current_format:
            raise ValueError(
                "All groups must use the same probability format."
            )

        if uses_percentage:
            name = record.get("group_name")
            probability_value = record.get("selection_probability")
            if (
                "group_name" not in record
                or "selection_probability" not in record
            ):
                raise ValueError(
                    f"Group {index} must include group_name and "
                    "selection_probability."
                )
            if type(probability_value) is not int or not 0 <= probability_value <= 100:
                raise ValueError(
                    "Group selection_probability must be an integer "
                    "percentage from 0 to 100."
                )
            percentage_probabilities.append(probability_value)
            probability = probability_value / 100
        else:
            name = record.get("name")
            probability_value = record.get("probability")
            probability = probability_value
        raw_types = record.get("types")
        if not isinstance(name, str) or not name.strip():
            name_field = "group_name" if uses_percentage else "name"
            raise ValueError(
                f"Group {index} must have a non-empty {name_field}."
            )
        name = name.strip()
        if name in seen_names:
            raise ValueError(f"Group name {name!r} is duplicated.")
        seen_names.add(name)

        if (
            isinstance(probability_value, bool)
            or not isinstance(probability, (int, float))
            or not 0 <= probability <= 1
            or not math.isfinite(probability)
        ):
            raise ValueError(
                f"Group {name!r} probability must be a number from 0 to 1."
            )
        if not isinstance(raw_types, list) or not raw_types:
            raise ValueError(f"Group {name!r} must contain at least one type.")

        types: list[str] = []
        seen_types: set[str] = set()
        for raw_type in raw_types:
            if not isinstance(raw_type, str) or not raw_type.strip():
                raise ValueError(
                    f"Group {name!r} contains an empty or invalid type."
                )
            answer_type = raw_type.strip()
            if answer_type in seen_types:
                raise ValueError(
                    f"Group {name!r} contains duplicate type "
                    f"{answer_type!r}."
                )
            seen_types.add(answer_type)
            types.append(answer_type)

        groups.append(
            AnswerTypeGroup(
                name=name,
                probability=float(probability),
                types=tuple(types),
            )
        )

    if probability_format == "percentage":
        if sum(percentage_probabilities) != 100:
            raise ValueError("Group selection probabilities must sum to 100.")
        if len(groups) == 1 and percentage_probabilities[0] != 100:
            raise ValueError("A single group must have 100% probability.")
        if len(groups) > 1 and any(
            probability == 0 for probability in percentage_probabilities
        ):
            raise ValueError(
                "Each of multiple groups must have positive probability."
            )
    elif not math.isclose(
        math.fsum(group.probability for group in groups),
        1.0,
        rel_tol=0.0,
        abs_tol=1e-6,
    ):
        raise ValueError("Group probabilities must sum to 1.")
    return tuple(groups)


def draw_answer_types(
    groups: tuple[AnswerTypeGroup, ...],
    count: int,
    *,
    rng: Random | None = None,
) -> tuple[tuple[str, str], ...]:
    if not groups:
        raise ValueError("At least one answer-type group is required.")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("The number of answer types must be a positive integer.")

    random_source = rng if rng is not None else Random()
    draws: list[tuple[str, str]] = []
    for _ in range(count):
        group = random_source.choices(
            groups,
            weights=[item.probability for item in groups],
            k=1,
        )[0]
        draws.append((group.name, random_source.choice(group.types)))
    return tuple(draws)
