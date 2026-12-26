from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import Callable

import streamlit as st

from dotenv import load_dotenv

from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.forbidden_categories_ui import (
    render_forbidden_categories,
)
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2 import custom_category_ui, question_generator_ui
from features.vabanque_engine_v2.config import (
    DEFAULT_PREVIOUS_QUESTIONS_MODE,
    ROUND_CATEGORY_COUNT,
    TYPE_ANSWER_PROMPT_HISTORY_PATH,
)
from features.vabanque_engine_v2.round_generation import (
    run_random_round,
    run_suggested_round,
)
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundCategory,
    save_round,
)
from services.ai import AI_API_ERRORS, require_api_key
from shared.config import PROJECT_DIR


_ROUND_MODE_KEY = "vabanque_engine_v2_full_round_mode"
_ROUND_REASONING_KEY = "vabanque_engine_v2_full_round_reasoning_effort"
_ROUND_RESULTS_KEY = "vabanque_engine_v2_full_round_results"
_ROUND_CATEGORY_SLOTS_KEY = "vabanque_engine_v2_full_round_category_slots"
_ROUND_FAILURES_KEY = "vabanque_engine_v2_full_round_failures"
_ROUND_WARNINGS_KEY = "vabanque_engine_v2_full_round_retry_warnings"
_ROUND_MISSING_TOPICS_KEY = "vabanque_engine_v2_full_round_missing_topics"
_ROUND_RETRY_COUNT_KEY = "vabanque_engine_v2_full_round_retry_count"
_ROUND_STEP_KEY = "vabanque_engine_v2_full_round_step"
_ROUND_ERROR_KEY = "vabanque_engine_v2_full_round_error"
_ROUND_SAVE_STATUS_KEY = "vabanque_engine_v2_full_round_save_status"
_ROUND_SAVE_ERROR_KEY = "vabanque_engine_v2_full_round_save_error"
_ROUND_MAX_OUTPUT_TOKENS_KEY = (
    "vabanque_engine_v2_full_round_max_output_tokens"
)
_LEVEL2_PROBABILITY_KEY_PREFIX = (
    "vabanque_engine_v2_full_round_level2_probability"
)
_LEVEL3_PROBABILITY_KEY_PREFIX = (
    "vabanque_engine_v2_full_round_level3_probability"
)
_TOPIC_KEY_PREFIX = "vabanque_engine_v2_full_round_topic"
_ADDITIONAL_TOPIC_KEY_PREFIX = (
    "vabanque_engine_v2_full_round_additional_topic"
)
_BULK_ADJUSTMENT_KEY_PREFIX = (
    "vabanque_engine_v2_full_round_bulk_adjustment"
)
_REASONING_EFFORT_OPTIONS = ("low", "medium", "high")


def render(
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
    *,
    type_settings_for_reasoning: Callable[[str], OpenAIChatSettings],
    question_settings_for_reasoning: Callable[[str], OpenAIChatSettings],
    render_usage_summary: Callable[[object], None],
) -> None:
    has_results = bool(st.session_state.get(_ROUND_RESULTS_KEY))
    with st.expander(
        "Generate Full Round",
        expanded=bool(
            st.session_state.get(_ROUND_MODE_KEY)
            or has_results
            or st.session_state.get(_ROUND_ERROR_KEY)
        ),
    ):
        mode = st.session_state.get(_ROUND_MODE_KEY)
        if mode is None:
            columns = st.columns(2)
            with columns[0]:
                st.button(
                    "Generate randomly",
                    key="vabanque_engine_v2_full_round_select_random",
                    on_click=_select_mode,
                    args=("random",),
                    disabled=len(level1_domains) < ROUND_CATEGORY_COUNT,
                    help=(
                        "At least six Level 1 categories are needed to "
                        "generate distinct roots."
                    ),
                    use_container_width=True,
                )
            with columns[1]:
                st.button(
                    "Generate with user suggested categories",
                    key="vabanque_engine_v2_full_round_select_suggested",
                    on_click=_select_mode,
                    args=("suggested",),
                    use_container_width=True,
                )
            return

        if mode == "random":
            st.button(
                "Generate randomly",
                key="vabanque_engine_v2_full_round_selected_random",
                disabled=True,
                use_container_width=True,
            )
            level2_probabilities = ()
            level3_probabilities = ()
            topics: tuple[str, ...] = ()
        elif mode == "suggested":
            st.button(
                "Generate with user suggested categories",
                key="vabanque_engine_v2_full_round_selected_suggested",
                disabled=True,
                use_container_width=True,
            )
            st.caption(
                "Each title is first enriched by the existing Custom "
                "Category GPT with V2 hierarchy and answer-class metadata, "
                "then sent through the Type of Answers and question agents."
            )
            has_attempted = _has_round_attempt()
            topics = tuple(
                st.text_input(
                    f"Category {index}",
                    key=f"{_TOPIC_KEY_PREFIX}_{index}",
                    max_chars=500,
                    placeholder="Enter a category title",
                    disabled=has_attempted,
                )
                for index in range(1, ROUND_CATEGORY_COUNT + 1)
            )
            if has_attempted:
                results = st.session_state.get(_ROUND_RESULTS_KEY, ())
                missing_count = ROUND_CATEGORY_COUNT - len(results)
                st.info(
                    f"{len(results)} out of {ROUND_CATEGORY_COUNT} "
                    "categories generated."
                )
                additional_topics = _render_additional_topic_inputs(
                    missing_count
                )
                generation_topics = additional_topics
                input_error = _additional_input_error(
                    additional_topics,
                    results,
                )
            else:
                generation_topics = topics
                input_error = _round_input_error(
                    mode,
                    topics,
                    len(level1_domains),
                )
            level2_probabilities = ()
            level3_probabilities = ()
        else:
            st.error(f"Unknown full-round generation mode: {mode!r}.")
            st.button(
                "Clear generator",
                key="vabanque_engine_v2_full_round_clear_invalid",
                on_click=_clear_round_generator,
            )
            return

        if mode == "random":
            has_attempted = _has_round_attempt()
            if has_attempted:
                level2_probabilities = ()
                level3_probabilities = ()
            else:
                level2_probabilities, level3_probabilities = (
                    _render_random_controls()
                )
            generation_topics = ()
            if has_attempted:
                results = st.session_state.get(_ROUND_RESULTS_KEY, ())
                completed_root_names = {
                    result.level_1_hierarchy.strip().casefold()
                    for result in results
                }
                missing_count = ROUND_CATEGORY_COUNT - len(results)
                available_root_count = sum(
                    domain.domain_name.casefold()
                    not in completed_root_names
                    for domain in level1_domains
                )
                input_error = (
                    f"Only {available_root_count} unused Level 1 "
                    f"categories remain for {missing_count} outstanding "
                    "categories."
                    if available_root_count < missing_count
                    else None
                )
            else:
                input_error = _round_input_error(
                    mode,
                    generation_topics,
                    len(level1_domains),
                )

        reasoning_effort = st.selectbox(
            "Model reasoning level",
            options=_REASONING_EFFORT_OPTIONS,
            key=_ROUND_REASONING_KEY,
        )
        max_output_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=2500,
            step=100,
            key=_ROUND_MAX_OUTPUT_TOKENS_KEY,
            help=(
                "Applied to each Type of Answers and question response, and "
                "to Custom Category responses in suggested mode."
            ),
        )
        if input_error:
            st.caption(input_error)

        progress_display = st.empty()
        has_attempted = _has_round_attempt()
        if mode in {"suggested", "random"} and has_attempted:
            missing_count = ROUND_CATEGORY_COUNT - len(
                st.session_state.get(_ROUND_RESULTS_KEY, ())
            )
            if missing_count and st.button(
                "Generate missing categories",
                key="vabanque_engine_v2_full_round_generate_missing",
                type="primary",
                disabled=bool(input_error),
            ):
                _run_round_generation(
                    mode=mode,
                    domains=domains,
                    topics=generation_topics,
                    level2_probabilities=(),
                    level3_probabilities=(),
                    reasoning_effort=reasoning_effort,
                    max_output_tokens=int(max_output_tokens),
                    type_settings_for_reasoning=type_settings_for_reasoning,
                    question_settings_for_reasoning=(
                        question_settings_for_reasoning
                    ),
                    progress_display=progress_display,
                    additional=True,
                )
                st.rerun()
        elif not has_attempted and st.button(
            "Generate",
            key="vabanque_engine_v2_full_round_generate",
            type="primary",
            disabled=bool(input_error),
        ):
            _run_round_generation(
                mode=mode,
                domains=domains,
                topics=generation_topics,
                level2_probabilities=level2_probabilities,
                level3_probabilities=level3_probabilities,
                reasoning_effort=reasoning_effort,
                max_output_tokens=int(max_output_tokens),
                type_settings_for_reasoning=type_settings_for_reasoning,
                question_settings_for_reasoning=(
                    question_settings_for_reasoning
                ),
                progress_display=progress_display,
            )
            if (
                st.session_state.get(_ROUND_RESULTS_KEY) is not None
                or st.session_state.get(_ROUND_FAILURES_KEY) is not None
                or st.session_state.get(_ROUND_ERROR_KEY)
            ):
                st.rerun()

        error = st.session_state.get(_ROUND_ERROR_KEY)
        if error:
            st.error(error)
        step = st.session_state.get(_ROUND_STEP_KEY)
        if step:
            st.info(step)
        _render_round_results(render_usage_summary)

        st.button(
            "Clear generator",
            key="vabanque_engine_v2_full_round_clear",
            on_click=_clear_round_generator,
        )


def _render_additional_topic_inputs(
    missing_count: int,
) -> tuple[str, ...]:
    if missing_count <= 0:
        return ()
    retry_number = int(st.session_state.get(_ROUND_RETRY_COUNT_KEY, 0)) + 1
    missing_topics = st.session_state.get(_ROUND_MISSING_TOPICS_KEY, ())
    topics: list[str] = []
    for index in range(1, missing_count + 1):
        key = f"{_ADDITIONAL_TOPIC_KEY_PREFIX}_{retry_number}_{index}"
        if key not in st.session_state:
            st.session_state[key] = (
                missing_topics[index - 1]
                if index <= len(missing_topics)
                else ""
            )
        topics.append(
            st.text_input(
                f"Additional category {index}",
                key=key,
                max_chars=500,
                placeholder="Enter a replacement category title",
            )
        )
    return tuple(topics)


def _render_random_controls() -> tuple[tuple[float, ...], tuple[float, ...]]:
    _render_bulk_adjustment(2)
    _render_bulk_adjustment(3)

    level2_probabilities: list[float] = []
    level3_probabilities: list[float] = []
    for index in range(1, ROUND_CATEGORY_COUNT + 1):
        columns = st.columns(2)
        with columns[0]:
            level2_probabilities.append(
                st.slider(
                    f"Category {index}: Level 2 descent probability",
                    min_value=0.0,
                    max_value=1.0,
                    value=1.0,
                    step=0.01,
                    key=f"{_LEVEL2_PROBABILITY_KEY_PREFIX}_{index}",
                )
            )
        with columns[1]:
            level3_probabilities.append(
                st.slider(
                    f"Category {index}: Level 3 descent probability",
                    min_value=0.0,
                    max_value=1.0,
                    value=1.0,
                    step=0.01,
                    key=f"{_LEVEL3_PROBABILITY_KEY_PREFIX}_{index}",
                )
            )
    return tuple(level2_probabilities), tuple(level3_probabilities)


def _render_bulk_adjustment(level: int) -> None:
    st.caption(f"Adjust all six Level {level} probabilities")
    slider_key = _bulk_adjustment_key(level, "slider")
    input_key = _bulk_adjustment_key(level, "input")
    direction_key = _bulk_adjustment_key(level, "direction")
    slider_column, input_column = st.columns((3, 1), gap="small")
    slider_column.slider(
        f"Level {level} adjustment amount",
        min_value=0.0,
        max_value=1.0,
        step=0.01,
        format="%.2f",
        key=slider_key,
        on_change=_on_bulk_adjustment_amount_changed,
        args=(slider_key, input_key),
        label_visibility="collapsed",
    )
    input_column.number_input(
        f"Level {level} adjustment amount",
        min_value=0.0,
        max_value=1.0,
        step=0.01,
        format="%.2f",
        key=input_key,
        on_change=_on_bulk_adjustment_amount_changed,
        args=(input_key, slider_key),
        label_visibility="collapsed",
        help="Provide a value from 0 to 1.",
    )
    direction_column, apply_column = st.columns((3, 1), gap="small")
    direction_column.selectbox(
        f"Level {level} adjustment direction",
        options=("Add", "Deduct"),
        key=direction_key,
        label_visibility="collapsed",
    )
    apply_column.button(
        "Apply",
        key=f"vabanque_engine_v2_full_round_level{level}_adjustment_apply",
        on_click=_apply_bulk_probability_adjustment,
        args=(level,),
    )


def _on_bulk_adjustment_amount_changed(
    changed_widget_key: str,
    paired_widget_key: str,
) -> None:
    st.session_state[paired_widget_key] = st.session_state[changed_widget_key]


def _apply_bulk_probability_adjustment(level: int) -> None:
    slider_key = _bulk_adjustment_key(level, "slider")
    input_key = _bulk_adjustment_key(level, "input")
    direction_key = _bulk_adjustment_key(level, "direction")
    amount = float(st.session_state[slider_key])
    adjustment = amount if st.session_state[direction_key] == "Add" else -amount
    probability_key_prefix = (
        _LEVEL2_PROBABILITY_KEY_PREFIX
        if level == 2
        else _LEVEL3_PROBABILITY_KEY_PREFIX
    )
    for index in range(1, ROUND_CATEGORY_COUNT + 1):
        key = f"{probability_key_prefix}_{index}"
        probability = float(st.session_state[key])
        st.session_state[key] = min(
            1.0,
            max(0.0, probability + adjustment),
        )
    st.session_state[slider_key] = 0.0
    st.session_state[input_key] = 0.0


def _bulk_adjustment_key(level: int, control: str) -> str:
    return f"{_BULK_ADJUSTMENT_KEY_PREFIX}_{level}_{control}"


def _round_input_error(
    mode: str,
    topics: tuple[str, ...],
    level1_count: int,
) -> str | None:
    if mode == "random" and level1_count < ROUND_CATEGORY_COUNT:
        return "At least six Level 1 categories are required."
    if mode != "suggested":
        return None
    normalized_topics = tuple(topic.strip().casefold() for topic in topics)
    if any(not topic for topic in normalized_topics):
        return "Enter all six category titles before generating the round."
    if any(">" in topic for topic in topics):
        return "Category titles cannot contain the hierarchy separator '>'."
    if len(set(normalized_topics)) != ROUND_CATEGORY_COUNT:
        return "Each of the six suggested category titles must be unique."
    return None


def _additional_input_error(
    topics: tuple[str, ...],
    results: tuple[object, ...],
) -> str | None:
    if any(not topic.strip() for topic in topics):
        return "Enter a title for each missing category."
    normalized_topics = tuple(topic.strip().casefold() for topic in topics)
    if any(">" in topic for topic in topics):
        return "Category titles cannot contain the hierarchy separator '>'."
    if len(set(normalized_topics)) != len(normalized_topics):
        return "Additional category titles must be unique."
    existing_categories = {
        result.category.rsplit(">", 1)[-1].strip().casefold()
        for result in results
    }
    if any(topic in existing_categories for topic in normalized_topics):
        return "An additional title must not duplicate a generated category."
    return None


def _has_round_attempt() -> bool:
    return (
        _ROUND_RESULTS_KEY in st.session_state
        or _ROUND_FAILURES_KEY in st.session_state
    )


def _run_round_generation(
    *,
    mode: str,
    domains: tuple[Domain, ...],
    topics: tuple[str, ...],
    level2_probabilities: tuple[float, ...],
    level3_probabilities: tuple[float, ...],
    reasoning_effort: str,
    max_output_tokens: int,
    type_settings_for_reasoning: Callable[[str], OpenAIChatSettings],
    question_settings_for_reasoning: Callable[[str], OpenAIChatSettings],
    progress_display,
    additional: bool = False,
) -> None:
    if not additional:
        _clear_round_results()
    previous_results = (
        tuple(st.session_state.get(_ROUND_RESULTS_KEY, ()))
        if additional
        else ()
    )
    previous_slots = (
        tuple(st.session_state.get(_ROUND_CATEGORY_SLOTS_KEY, ()))
        if additional
        else ()
    )
    if len(previous_slots) != len(previous_results):
        previous_slots = tuple(range(len(previous_results)))
    missing_slots = tuple(
        slot
        for slot in range(ROUND_CATEGORY_COUNT)
        if slot not in previous_slots
    )
    current_step = ["Preparing full-round generation"]

    def set_step(step: str) -> None:
        current_step[0] = step
        st.session_state[_ROUND_STEP_KEY] = step
        progress_display.info(step)

    try:
        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        type_settings = type_settings_for_reasoning(reasoning_effort)
        type_settings = replace(
            type_settings,
            max_output_tokens=max_output_tokens,
        )
        question_settings = question_settings_for_reasoning(
            reasoning_effort
        )
        question_settings = replace(
            question_settings,
            max_output_tokens=max_output_tokens,
        )
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)
        previous_questions_mode = st.session_state.get(
            question_generator_ui._PREVIOUS_QUESTIONS_MODE_KEY,
            DEFAULT_PREVIOUS_QUESTIONS_MODE,
        )
        if not isinstance(previous_questions_mode, str):
            previous_questions_mode = DEFAULT_PREVIOUS_QUESTIONS_MODE

        if mode == "random":
            previous_results = (
                st.session_state.get(_ROUND_RESULTS_KEY, ())
                if additional
                else ()
            )
            completed_root_names = {
                result.level_1_hierarchy.strip().casefold()
                for result in previous_results
            }
            excluded_root_ids = tuple(
                domain.domain_id
                for domain in domains
                if domain.hierarchy_level == 1
                and domain.domain_name.casefold() in completed_root_names
            )
            random_level2_probabilities = (
                tuple(
                    float(
                        st.session_state.get(
                            f"{_LEVEL2_PROBABILITY_KEY_PREFIX}_{index}",
                            1.0,
                        )
                    )
                    for index in range(1, ROUND_CATEGORY_COUNT + 1)
                )
                if additional
                else level2_probabilities
            )
            random_level3_probabilities = (
                tuple(
                    float(
                        st.session_state.get(
                            f"{_LEVEL3_PROBABILITY_KEY_PREFIX}_{index}",
                            1.0,
                        )
                    )
                    for index in range(1, ROUND_CATEGORY_COUNT + 1)
                )
                if additional
                else level3_probabilities
            )
            result = run_random_round(
                domains=domains,
                level2_probabilities=random_level2_probabilities,
                level3_probabilities=random_level3_probabilities,
                type_settings=type_settings,
                question_settings=question_settings,
                previous_questions_mode=previous_questions_mode,
                type_prompt_history_path=TYPE_ANSWER_PROMPT_HISTORY_PATH,
                question_prompt_history_directory=PROJECT_DIR / ".data",
                type_api_key=type_api_key,
                question_api_key=question_api_key,
                set_step=set_step,
                excluded_level1_ids=excluded_root_ids,
                category_count=(
                    ROUND_CATEGORY_COUNT - len(previous_results)
                ),
                slot_indices=(
                    missing_slots if additional else None
                ),
            )
        else:
            custom_settings = custom_category_ui.generation_settings(
                reasoning_effort
            )
            custom_settings = replace(
                custom_settings,
                max_output_tokens=max_output_tokens,
            )
            custom_category_api_key = require_api_key(
                custom_settings.model
            )
            result = run_suggested_round(
                domains=domains,
                topics=topics,
                custom_category_settings=custom_settings,
                type_settings=type_settings,
                question_settings=question_settings,
                previous_questions_mode=previous_questions_mode,
                type_prompt_history_path=TYPE_ANSWER_PROMPT_HISTORY_PATH,
                question_prompt_history_directory=PROJECT_DIR / ".data",
                custom_category_api_key=custom_category_api_key,
                type_api_key=type_api_key,
                question_api_key=question_api_key,
                set_step=set_step,
                topic_slot_indices=(
                    missing_slots if additional else None
                ),
            )
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_ROUND_ERROR_KEY] = (
            f"{current_step[0]} failed: {error}"
        )
        st.session_state.pop(_ROUND_STEP_KEY, None)
        progress_display.empty()
        return

    if additional:
        previous_failures = st.session_state.get(_ROUND_FAILURES_KEY, ())
        previous_warnings = st.session_state.get(_ROUND_WARNINGS_KEY, ())
        results_by_slot = dict(zip(previous_slots, previous_results))
        results_by_slot.update(
            zip(result.category_slots, result.categories)
        )
        category_slots = tuple(sorted(results_by_slot))
        st.session_state[_ROUND_RESULTS_KEY] = tuple(
            results_by_slot[slot] for slot in category_slots
        )
        st.session_state[_ROUND_CATEGORY_SLOTS_KEY] = category_slots
        st.session_state[_ROUND_FAILURES_KEY] = result.failures
        st.session_state[_ROUND_WARNINGS_KEY] = (
            *previous_warnings,
            *(
                f"{category} failed: {error}"
                for category, error in previous_failures
            ),
            *result.warnings,
        )
        st.session_state[_ROUND_RETRY_COUNT_KEY] = (
            int(st.session_state.get(_ROUND_RETRY_COUNT_KEY, 0)) + 1
        )
    else:
        category_slots = tuple(sorted(result.category_slots))
        results_by_slot = dict(
            zip(result.category_slots, result.categories)
        )
        st.session_state[_ROUND_RESULTS_KEY] = tuple(
            results_by_slot[slot] for slot in category_slots
        )
        st.session_state[_ROUND_CATEGORY_SLOTS_KEY] = category_slots
        st.session_state[_ROUND_FAILURES_KEY] = result.failures
        st.session_state[_ROUND_WARNINGS_KEY] = result.warnings
        st.session_state[_ROUND_RETRY_COUNT_KEY] = 0
    st.session_state[_ROUND_MISSING_TOPICS_KEY] = tuple(
        category
        for category, _error in st.session_state[_ROUND_FAILURES_KEY]
        if category != "Round"
    )
    st.session_state.pop(_ROUND_STEP_KEY, None)
    st.session_state.pop(_ROUND_ERROR_KEY, None)
    progress_display.empty()


def _render_round_results(
    render_usage_summary: Callable[[object], None],
) -> None:
    results = st.session_state.get(_ROUND_RESULTS_KEY, ())
    failures = st.session_state.get(_ROUND_FAILURES_KEY, ())
    if results or failures:
        st.info(
            f"{len(results)} out of {ROUND_CATEGORY_COUNT} "
            "categories generated."
        )

    for index, result in enumerate(results, start=1):
        with st.expander(f"{index}. {result.category}", expanded=False):
            st.caption(f"Level 1: {result.level_1_hierarchy}")
            render_forbidden_categories(
                result.forbidden_categories,
                title=(
                    f"Forbidden categories and answers for "
                    f"{result.category}"
                ),
            )
            for question_number, question in enumerate(
                result.questions,
                start=1,
            ):
                st.markdown(f"**Question {question_number}**")
                st.write(f"Clue: {question.clue}")
                st.write(f"Correct answer: {question.answer}")
            for warning in result.warnings:
                st.warning(warning)

    for category, error in failures:
        st.error(f"{category} failed: {error}")

    for warning in st.session_state.get(_ROUND_WARNINGS_KEY, ()):
        st.warning(warning)

    if results:
        token_usage = tuple(
            usage
            for result in results
            for usage in result.token_usage
        )
        render_usage_summary(token_usage)

    saved_status = st.session_state.get(_ROUND_SAVE_STATUS_KEY)
    if saved_status:
        st.success(saved_status)
    if len(results) == ROUND_CATEGORY_COUNT and not failures:
        if st.button(
            "Save Round",
            key="vabanque_engine_v2_full_round_save",
            type="primary",
            disabled=bool(saved_status),
        ):
            _save_current_round(results)
    save_error = st.session_state.get(_ROUND_SAVE_ERROR_KEY)
    if save_error:
        st.error(f"Could not save round: {save_error}")


def _save_current_round(results: tuple[object, ...]) -> None:
    try:
        categories = tuple(
            SavedRoundCategory(
                category=result.category,
                level_1_hierarchy=result.level_1_hierarchy,
                questions=result.questions,
                token_usage=result.token_usage,
                forbidden_categories=result.forbidden_categories,
            )
            for result in results
        )
        record_id = save_round(categories)
    except (OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_ROUND_SAVE_ERROR_KEY] = str(error)
        return

    st.session_state[_ROUND_SAVE_STATUS_KEY] = (
        f"Full round saved to Saved Rounds inventory as record {record_id}."
    )
    st.session_state.pop(_ROUND_SAVE_ERROR_KEY, None)


def _clear_round_results() -> None:
    for key in (
        _ROUND_RESULTS_KEY,
        _ROUND_CATEGORY_SLOTS_KEY,
        _ROUND_FAILURES_KEY,
        _ROUND_WARNINGS_KEY,
        _ROUND_MISSING_TOPICS_KEY,
        _ROUND_RETRY_COUNT_KEY,
        _ROUND_ERROR_KEY,
        _ROUND_STEP_KEY,
        _ROUND_SAVE_STATUS_KEY,
        _ROUND_SAVE_ERROR_KEY,
    ):
        st.session_state.pop(key, None)


def _clear_round_generator() -> None:
    _clear_round_results()
    st.session_state.pop(_ROUND_MODE_KEY, None)
    st.session_state.pop(_ROUND_REASONING_KEY, None)
    for index in range(1, ROUND_CATEGORY_COUNT + 1):
        st.session_state.pop(
            f"{_LEVEL2_PROBABILITY_KEY_PREFIX}_{index}",
            None,
        )
        st.session_state.pop(
            f"{_LEVEL3_PROBABILITY_KEY_PREFIX}_{index}",
            None,
        )
        st.session_state.pop(f"{_TOPIC_KEY_PREFIX}_{index}", None)
    for key in tuple(st.session_state.keys()):
        if key.startswith(f"{_ADDITIONAL_TOPIC_KEY_PREFIX}_"):
            st.session_state.pop(key, None)
    st.session_state.pop(_ROUND_MAX_OUTPUT_TOKENS_KEY, None)
    for level in (2, 3):
        for control in ("slider", "input", "direction"):
            st.session_state.pop(
                _bulk_adjustment_key(level, control),
                None,
            )


def _select_mode(mode: str) -> None:
    if mode not in {"random", "suggested"}:
        raise ValueError(f"Unknown full-round generation mode: {mode!r}.")
    st.session_state[_ROUND_MODE_KEY] = mode

