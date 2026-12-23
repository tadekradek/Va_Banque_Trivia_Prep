from __future__ import annotations

import json
from dataclasses import dataclass
from random import Random


ANSWER_TYPE_FORMS = (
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
)


@dataclass(frozen=True)
class GeneratedAnswerType:
    type: str
    form: str
    selection_probability: int
    answer_shape: str = ""


@dataclass(frozen=True)
class GeneratedAnswerTypeGroup:
    group_name: str
    selection_probability: int
    types: tuple[GeneratedAnswerType, ...]


@dataclass(frozen=True)
class GeneratedAnswerTypePool:
    groups: tuple[GeneratedAnswerTypeGroup, ...]
    category_brief: str = ""
    avoid: tuple[str, ...] = ()


@dataclass(frozen=True)
class DrawnAnswerType:
    group_name: str
    type: str
    form: str
    answer_shape: str = ""


def parse_generated_answer_type_pool(
    content: str,
    *,
    require_context_fields: bool = True,
) -> GeneratedAnswerTypePool:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError("The response is not valid JSON.") from error

    if not isinstance(payload, dict):
        raise ValueError("The response must be a JSON object.")
    if "analysis" not in payload:
        raise ValueError("The response must include an 'analysis' field.")

    raw_groups = payload.get("groups")
    if not isinstance(raw_groups, list) or not raw_groups:
        raise ValueError("The response must contain a non-empty groups list.")

    raw_category_brief = payload.get("category_brief")
    if not require_context_fields and raw_category_brief in (None, ""):
        category_brief = ""
    elif (
        not isinstance(raw_category_brief, str)
        or not raw_category_brief.strip()
    ):
        raise ValueError(
            "The response must include a non-empty category_brief."
        )
    else:
        category_brief = raw_category_brief.strip()

    raw_avoid = payload.get("avoid")
    if not require_context_fields and raw_avoid in (None, []):
        avoid: tuple[str, ...] = ()
    else:
        if not isinstance(raw_avoid, list):
            raise ValueError("The response must include an avoid list.")
        if require_context_fields and not 2 <= len(raw_avoid) <= 4:
            raise ValueError("The avoid list must contain 2 to 4 items.")
        if not require_context_fields and len(raw_avoid) > 4:
            raise ValueError("The avoid list cannot contain more than 4 items.")
        if any(
            not isinstance(item, str) or not item.strip()
            for item in raw_avoid
        ):
            raise ValueError("Each avoid item must be a non-empty string.")
        avoid = tuple(item.strip() for item in raw_avoid)

    groups: list[GeneratedAnswerTypeGroup] = []
    seen_group_names: set[str] = set()
    for group_index, raw_group in enumerate(raw_groups, start=1):
        if not isinstance(raw_group, dict):
            raise ValueError(f"Group {group_index} must be a JSON object.")
        group_name = raw_group.get("group_name")
        group_weight = raw_group.get("selection_probability")
        raw_types = raw_group.get("types")
        if not isinstance(group_name, str) or not group_name.strip():
            raise ValueError(
                f"Group {group_index} must have a non-empty group_name."
            )
        group_name = group_name.strip()
        if group_name in seen_group_names:
            raise ValueError(f"Group name {group_name!r} is duplicated.")
        seen_group_names.add(group_name)
        _validate_probability(
            group_weight,
            f"Group {group_name!r} selection_probability",
        )
        if not isinstance(raw_types, list) or not raw_types:
            raise ValueError(
                f"Group {group_name!r} must contain a non-empty types list."
            )

        types: list[GeneratedAnswerType] = []
        seen_type_names: set[str] = set()
        for type_index, raw_type in enumerate(raw_types, start=1):
            if not isinstance(raw_type, dict):
                raise ValueError(
                    f"Type {type_index} in group {group_name!r} must be "
                    "a JSON object."
                )
            type_name = raw_type.get("type")
            form = raw_type.get("form")
            type_weight = raw_type.get("selection_probability")
            if not isinstance(type_name, str) or not type_name.strip():
                raise ValueError(
                    f"Type {type_index} in group {group_name!r} must have "
                    "a non-empty type."
                )
            type_name = type_name.strip()
            if type_name in seen_type_names:
                raise ValueError(
                    f"Type {type_name!r} is duplicated in group "
                    f"{group_name!r}."
                )
            seen_type_names.add(type_name)
            if not isinstance(form, str) or form not in ANSWER_TYPE_FORMS:
                raise ValueError(
                    f"Type {type_name!r} in group {group_name!r} must use "
                    "one of the 15 recognized answer forms."
                )
            raw_answer_shape = raw_type.get("answer_shape")
            if (
                not require_context_fields
                and raw_answer_shape in (None, "")
            ):
                answer_shape = ""
            elif (
                not isinstance(raw_answer_shape, str)
                or not raw_answer_shape.strip()
            ):
                raise ValueError(
                    f"Type {type_name!r} in group {group_name!r} must have "
                    "a non-empty answer_shape."
                )
            else:
                answer_shape = raw_answer_shape.strip()
            _validate_probability(
                type_weight,
                f"Type {type_name!r} selection_probability",
            )
            types.append(
                GeneratedAnswerType(
                    type=type_name,
                    form=form,
                    selection_probability=type_weight,
                    answer_shape=answer_shape,
                )
            )

        if sum(item.selection_probability for item in types) != 100:
            raise ValueError(
                f"Type probabilities in group {group_name!r} must sum to 100."
            )
        groups.append(
            GeneratedAnswerTypeGroup(
                group_name=group_name,
                selection_probability=group_weight,
                types=tuple(types),
            )
        )

    if sum(group.selection_probability for group in groups) != 100:
        raise ValueError("Group selection probabilities must sum to 100.")

    return GeneratedAnswerTypePool(
        groups=tuple(groups),
        category_brief=category_brief,
        avoid=avoid,
    )


def draw_answer_types(
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    count: int,
    *,
    rng: Random | None = None,
) -> tuple[DrawnAnswerType, ...]:
    if not groups:
        raise ValueError("At least one answer-type group is required.")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("The number of answer types must be a positive integer.")

    random_source = rng if rng is not None else Random()
    draws: list[DrawnAnswerType] = []
    for _ in range(count):
        group = random_source.choices(
            groups,
            weights=[item.selection_probability for item in groups],
            k=1,
        )[0]
        answer_type = random_source.choices(
            group.types,
            weights=[item.selection_probability for item in group.types],
            k=1,
        )[0]
        draws.append(
            DrawnAnswerType(
                group_name=group.group_name,
                type=answer_type.type,
                form=answer_type.form,
                answer_shape=answer_type.answer_shape,
            )
        )
    return tuple(draws)


def serialize_answer_type_groups(
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    *,
    category_brief: str = "",
    avoid: tuple[str, ...] = (),
) -> str:
    return json.dumps(
        {
            "analysis": "",
            "category_brief": category_brief,
            "avoid": list(avoid),
            "groups": [
                {
                    "group_name": group.group_name,
                    "selection_probability": group.selection_probability,
                    "types": [
                        {
                            "type": answer_type.type,
                            "form": answer_type.form,
                            "answer_shape": answer_type.answer_shape,
                            "selection_probability": (
                                answer_type.selection_probability
                            ),
                        }
                        for answer_type in group.types
                    ],
                }
                for group in groups
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


def _validate_probability(value: object, field_name: str) -> None:
    if type(value) is not int or value <= 0 or value > 100:
        raise ValueError(
            f"{field_name} must be a positive integer from 1 to 100."
        )
