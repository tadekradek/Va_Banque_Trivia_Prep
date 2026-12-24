from __future__ import annotations

import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from collections.abc import Callable

from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.generation import generate_categories, initial_weights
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
) -> RoundPopulationResult:
    _validate_slot_probabilities(
        level2_probabilities,
        level3_probabilities,
    )
    level1_domains = tuple(
        domain for domain in domains if domain.hierarchy_level == 1
    )
    if len(level1_domains) < ROUND_CATEGORY_COUNT:
        raise ValueError(
            "At least six Level 1 categories are required to generate a "
            "round with distinct roots."
        )

    level1_ids = tuple(domain.domain_id for domain in level1_domains)
    roots = generate_categories(
        domains=domains,
        weights=initial_weights(level1_ids),
        level2_probabilities={domain_id: 0.0 for domain_id in level1_ids},
        level3_probabilities={domain_id: 0.0 for domain_id in level1_ids},
        count=len(level1_domains),
    )

    results: list[AutomaticPopulationResult] = []
    attempt_failures: list[tuple[str, str]] = []
    for root in roots:
        if len(results) == ROUND_CATEGORY_COUNT:
            break
        slot_index = len(results)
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
                    for domain_id in level1_ids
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
        else:
            results.append(result)

    if len(results) == ROUND_CATEGORY_COUNT:
        return RoundPopulationResult(
            categories=tuple(results),
            failures=(),
            warnings=tuple(
                f"{hierarchy}: {message}; a different Level 1 category "
                "was generated instead."
                for hierarchy, message in attempt_failures
            ),
        )

    return RoundPopulationResult(
        categories=tuple(results),
        failures=(
            *attempt_failures,
            (
                "Round",
                f"Only {len(results)} of {ROUND_CATEGORY_COUNT} categories "
                f"were generated after trying all {len(level1_domains)} "
                "distinct Level 1 categories.",
            ),
        ),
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
) -> RoundPopulationResult:
    _validate_topics(topics)
    results: list[AutomaticPopulationResult] = []
    failures: list[tuple[str, str]] = []

    for index, topic in enumerate(topics, start=1):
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
            )
        except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
            failures.append((topic, f"{current_step[0]} failed: {error}"))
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

    return RoundPopulationResult(tuple(results), tuple(failures))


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
