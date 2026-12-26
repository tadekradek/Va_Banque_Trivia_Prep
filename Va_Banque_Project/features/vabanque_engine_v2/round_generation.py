from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from collections.abc import Callable

from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.generation import (
    GeneratedCategory,
    generate_categories,
    initial_weights,
)
from features.vabanque_engine_v2.automatic_population import (
    AutomaticPopulationResult,
    generate_custom_category_context,
    run_automatic_population,
)
from features.vabanque_engine_v2.data import Domain
from features.vabanque_engine_v2.config import ROUND_CATEGORY_COUNT
from services.ai import AI_API_ERRORS


@dataclass(frozen=True)
class RoundPopulationResult:
    categories: tuple[AutomaticPopulationResult, ...]
    failures: tuple[tuple[str, str], ...]
    warnings: tuple[str, ...] = ()
    category_slots: tuple[int, ...] = ()
    failed_level1_ids: tuple[str, ...] = ()
    failed_slots: tuple[int, ...] = ()


def run_random_round(
    *,
    domains: tuple[Domain, ...],
    level2_probabilities: tuple[float, ...],
    level3_probabilities: tuple[float, ...],
    type_settings: OpenAIChatSettings,
    question_settings: OpenAIChatSettings,
    previous_questions_mode: str,
    type_prompt_history_path: Path,
    question_prompt_history_directory: Path,
    type_api_key: str,
    question_api_key: str,
    set_step: Callable[[str], None],
    selected_level1_ids: tuple[str, ...] | None = None,
    excluded_level1_ids: tuple[str, ...] = (),
    category_count: int = ROUND_CATEGORY_COUNT,
    slot_indices: tuple[int, ...] | None = None,
) -> RoundPopulationResult:
    _validate_slot_probabilities(
        level2_probabilities,
        level3_probabilities,
    )
    if (
        isinstance(category_count, bool)
        or not isinstance(category_count, int)
        or not 1 <= category_count <= ROUND_CATEGORY_COUNT
    ):
        raise ValueError(
            f"Category count must be between 1 and {ROUND_CATEGORY_COUNT}."
        )
    excluded_ids = set(excluded_level1_ids)
    level1_domains = tuple(
        domain
        for domain in domains
        if domain.hierarchy_level == 1
        and domain.domain_id not in excluded_ids
    )
    if selected_level1_ids is not None:
        if (
            len(selected_level1_ids) != category_count
            or len(set(selected_level1_ids)) != category_count
        ):
            raise ValueError(
                f"Exactly {category_count} distinct Level 1 categories "
                "must be selected."
            )
        domains_by_id = {
            domain.domain_id: domain for domain in level1_domains
        }
        if any(domain_id not in domains_by_id for domain_id in selected_level1_ids):
            raise ValueError(
                "A selected Level 1 category is unavailable or already used."
            )
        roots = tuple(
            GeneratedCategory(domains_by_id[domain_id])
            for domain_id in selected_level1_ids
        )
    elif len(level1_domains) < category_count:
        raise ValueError(
            f"At least {category_count} Level 1 categories are required to "
            "generate categories with distinct roots."
        )
    else:
        eligible_ids = tuple(domain.domain_id for domain in level1_domains)
        eligible_weights = initial_weights(eligible_ids)
        all_level1_ids = tuple(
            domain.domain_id
            for domain in domains
            if domain.hierarchy_level == 1
        )
        roots = generate_categories(
            domains=domains,
            weights={
                domain_id: eligible_weights.get(domain_id, 0.0)
                for domain_id in all_level1_ids
            },
            level2_probabilities={
                domain_id: 0.0 for domain_id in all_level1_ids
            },
            level3_probabilities={
                domain_id: 0.0 for domain_id in all_level1_ids
            },
            count=category_count,
        )
    expected_slot_count = len(roots)
    if slot_indices is not None and (
        len(slot_indices) != expected_slot_count
        or len(set(slot_indices)) != len(slot_indices)
        or any(
            isinstance(slot, bool)
            or not isinstance(slot, int)
            or not 0 <= slot < ROUND_CATEGORY_COUNT
            for slot in slot_indices
        )
    ):
        raise ValueError("Category slot indices are invalid.")

    results: list[AutomaticPopulationResult] = []
    category_slots: list[int] = []
    attempt_failures: list[tuple[str, str]] = []
    failed_level1_ids: list[str] = []
    failed_slots: list[int] = []
    stopped_at_hierarchy: str | None = None
    for root_index, root in enumerate(roots):
        if len(results) == category_count:
            break
        slot_index = (
            slot_indices[root_index]
            if slot_indices is not None
            else root_index
        )
        hierarchy = root.level1.domain_name
        current_step = ["Generating category"]

        def set_category_step(step: str) -> None:
            current_step[0] = step
            set_step(
                f"Category {slot_index + 1}/{ROUND_CATEGORY_COUNT} "
                f"({hierarchy}): {step}"
            )

        try:
            result = run_automatic_population(
                domains=domains,
                level1_weights={
                    domain_id: float(domain_id == root.level1.domain_id)
                    for domain_id in (
                        domain.domain_id
                        for domain in domains
                        if domain.hierarchy_level == 1
                    )
                },
                level2_probability=level2_probabilities[slot_index],
                level3_probability=level3_probabilities[slot_index],
                type_settings=type_settings,
                question_settings=question_settings,
                previous_questions_mode=previous_questions_mode,
                type_prompt_history_path=type_prompt_history_path,
                question_prompt_history_directory=(
                    question_prompt_history_directory
                ),
                type_api_key=type_api_key,
                question_api_key=question_api_key,
                set_step=set_category_step,
                save_to_category_inventory=True,
            )
        except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
            attempt_failures.append(
                (hierarchy, f"{current_step[0]} failed: {error}")
            )
            failed_level1_ids.append(root.level1.domain_id)
            failed_slots.append(slot_index)
            stopped_at_hierarchy = hierarchy
            break
        else:
            results.append(result)
            category_slots.append(slot_index)

    if len(results) == category_count:
        return RoundPopulationResult(
            categories=tuple(results),
            failures=(),
            category_slots=tuple(category_slots),
        )

    stopped_message = (
        f"Generation stopped after {len(results)} of {category_count} "
        f"categories because {stopped_at_hierarchy} failed; later "
        "categories were not started."
    )
    return RoundPopulationResult(
        categories=tuple(results),
        failures=(
            *attempt_failures,
            ("Round", stopped_message),
        ),
        category_slots=tuple(category_slots),
        failed_level1_ids=tuple(failed_level1_ids),
        failed_slots=tuple(failed_slots),
    )


def run_random_category(
    *,
    domains: tuple[Domain, ...],
    level2_probability: float,
    level3_probability: float,
    type_settings: OpenAIChatSettings,
    question_settings: OpenAIChatSettings,
    previous_questions_mode: str,
    type_prompt_history_path: Path,
    question_prompt_history_directory: Path,
    type_api_key: str,
    question_api_key: str,
    set_step: Callable[[str], None],
    selected_level1_id: str | None = None,
    excluded_level1_ids: tuple[str, ...] = (),
) -> AutomaticPopulationResult:
    _validate_slot_probabilities(
        (level2_probability,) * ROUND_CATEGORY_COUNT,
        (level3_probability,) * ROUND_CATEGORY_COUNT,
    )
    excluded_ids = set(excluded_level1_ids)
    level1_domains = tuple(
        domain
        for domain in domains
        if domain.hierarchy_level == 1
        and domain.domain_id not in excluded_ids
    )
    if not level1_domains:
        raise ValueError("No eligible Level 1 category is available.")
    if selected_level1_id is None:
        root = generate_categories(
            domains=domains,
            weights=initial_weights(
                tuple(domain.domain_id for domain in level1_domains)
            ),
            level2_probabilities={
                domain.domain_id: 0.0 for domain in level1_domains
            },
            level3_probabilities={
                domain.domain_id: 0.0 for domain in level1_domains
            },
            count=len(level1_domains),
        )[0].level1
    else:
        root = next(
            (
                domain
                for domain in level1_domains
                if domain.domain_id == selected_level1_id
            ),
            None,
        )
        if root is None:
            raise ValueError(
                "The selected Level 1 category is unavailable or already used."
            )

    level1_ids = tuple(
        domain.domain_id
        for domain in domains
        if domain.hierarchy_level == 1
    )
    return run_automatic_population(
        domains=domains,
        level1_weights={
            domain_id: float(domain_id == root.domain_id)
            for domain_id in level1_ids
        },
        level2_probability=level2_probability,
        level3_probability=level3_probability,
        type_settings=type_settings,
        question_settings=question_settings,
        previous_questions_mode=previous_questions_mode,
        type_prompt_history_path=type_prompt_history_path,
        question_prompt_history_directory=question_prompt_history_directory,
        type_api_key=type_api_key,
        question_api_key=question_api_key,
        set_step=set_step,
        save_to_category_inventory=True,
    )


def run_suggested_round(
    *,
    domains: tuple[Domain, ...],
    topics: tuple[str, ...],
    custom_category_settings: OpenAIChatSettings,
    type_settings: OpenAIChatSettings,
    question_settings: OpenAIChatSettings,
    previous_questions_mode: str,
    type_prompt_history_path: Path,
    question_prompt_history_directory: Path,
    custom_category_api_key: str,
    type_api_key: str,
    question_api_key: str,
    set_step: Callable[[str], None],
    topic_slot_indices: tuple[int, ...] | None = None,
) -> RoundPopulationResult:
    _validate_topics(topics)
    if topic_slot_indices is None:
        topic_slot_indices = tuple(range(len(topics)))
    if (
        len(topic_slot_indices) != len(topics)
        or len(set(topic_slot_indices)) != len(topic_slot_indices)
        or any(
            isinstance(slot, bool)
            or not isinstance(slot, int)
            or not 0 <= slot < ROUND_CATEGORY_COUNT
            for slot in topic_slot_indices
        )
    ):
        raise ValueError("Category slot indices are invalid.")
    results: list[AutomaticPopulationResult] = []
    failures: list[tuple[str, str]] = []
    category_slots: list[int] = []
    failed_slots: list[int] = []
    stopped_at_topic: str | None = None

    for index, (topic, slot_index) in enumerate(
        zip(topics, topic_slot_indices),
        start=1,
    ):
        current_step = ["Generating custom category details"]

        def set_category_step(step: str) -> None:
            current_step[0] = step
            set_step(
                f"Category {index}/{ROUND_CATEGORY_COUNT} "
                f"({topic}): {step}"
            )

        custom_token_usage: list[dict[str, object]] = []
        custom_warnings: list[str] = []
        started_result: AutomaticPopulationResult | None = None
        try:
            set_category_step("Generating custom category details...")
            category_context = generate_custom_category_context(
                topic=topic,
                settings=custom_category_settings,
                api_key=custom_category_api_key,
                token_usage=custom_token_usage,
                warnings=custom_warnings,
            )
            root_name = category_context.level1_hierarchy.casefold()
            level1_weights = {
                domain.domain_id: float(
                    domain.hierarchy_level == 1
                    and domain.domain_name.casefold() == root_name
                )
                for domain in domains
                if domain.hierarchy_level == 1
            }
            started_result = run_automatic_population(
                domains=domains,
                level1_weights=level1_weights,
                level2_probability=1.0,
                level3_probability=1.0,
                type_settings=type_settings,
                question_settings=question_settings,
                previous_questions_mode=previous_questions_mode,
                type_prompt_history_path=type_prompt_history_path,
                question_prompt_history_directory=(
                    question_prompt_history_directory
                ),
                type_api_key=type_api_key,
                question_api_key=question_api_key,
                set_step=set_category_step,
                category_context=category_context,
                save_to_category_inventory=True,
                initial_token_usage=tuple(custom_token_usage),
            )
        except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
            failures.append((topic, f"{current_step[0]} failed: {error}"))
            failed_slots.append(slot_index)
            stopped_at_topic = topic
            break
        else:
            results.append(
                replace(
                    started_result,
                    token_usage=(
                        *custom_token_usage,
                        *started_result.token_usage,
                    ),
                    warnings=(
                        *custom_warnings,
                        *started_result.warnings,
                    ),
                )
            )
            category_slots.append(slot_index)

    if failures:
        failures.append(
            (
                "Round",
                f"Generation stopped after {len(results)} of {len(topics)} "
                f"categories because {stopped_at_topic} failed; later "
                "categories were not started.",
            )
        )

    return RoundPopulationResult(
        categories=tuple(results),
        failures=tuple(failures),
        category_slots=tuple(category_slots),
        failed_slots=tuple(failed_slots),
    )


def _validate_slot_probabilities(
    level2_probabilities: tuple[float, ...],
    level3_probabilities: tuple[float, ...],
) -> None:
    if (
        len(level2_probabilities) != ROUND_CATEGORY_COUNT
        or len(level3_probabilities) != ROUND_CATEGORY_COUNT
    ):
        raise ValueError(
            "Exactly six Level 2 and six Level 3 probabilities are required."
        )
    for probability in (*level2_probabilities, *level3_probabilities):
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not 0.0 <= probability <= 1.0
        ):
            raise ValueError("Descent probabilities must be between 0 and 1.")


def _validate_topics(topics: tuple[str, ...]) -> None:
    if not 1 <= len(topics) <= ROUND_CATEGORY_COUNT:
        raise ValueError(
            "Between one and six suggested category titles are required."
        )
    normalized_topics = tuple(topic.strip().casefold() for topic in topics)
    if any(not topic for topic in normalized_topics):
        raise ValueError("All suggested category titles are required.")
    if len(set(normalized_topics)) != len(normalized_topics):
        raise ValueError("Suggested category titles must be unique.")
