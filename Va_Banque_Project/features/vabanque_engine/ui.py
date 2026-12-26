from __future__ import annotations

import json
import sqlite3
from functools import partial
from pathlib import Path
from random import random
from time import perf_counter

import streamlit as st
from dotenv import load_dotenv

from features.free_chat.history import clear_prompt_history
from features.free_chat.history import record_prompt, save_prompt_response
from features.free_chat.ui import (
    OpenAIChatSettings,
    render as render_free_chat,
)
from features.study_assistant.context import build_context
from features.vabanque_engine.data import (
    Domain,
    QuestionType,
    children_by_parent,
    default_question_type_weights,
    load_domains,
    load_question_types,
)
from features.vabanque_engine.calibration_ladders import (
    CalibrationLadder,
    sample_calibration_ladders,
)
from features.vabanque_engine.question_flow import (
    QUESTION_COUNT,
    QuestionFlow,
    build_question_graph_dot,
    parse_generated_question,
)
from features.vabanque_engine.saved_categories import (
    load_saved_categories,
    save_category,
)
from features.vabanque_engine.saved_category_inventory import (
    render_sidebar as render_saved_category_inventory_sidebar,
)
from features.vabanque_engine.context_history import (
    CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH,
    ModelContextVersion,
    MODEL_CONTEXT_HISTORY_PATH,
    TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH,
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.answer_types import (
    AnswerTypeGroup,
    draw_answer_types,
    parse_answer_type_groups,
)
from features.vabanque_engine.generation import (
    GeneratedCategory,
    default_level1_weights,
    generate_categories,
    initial_weights,
    random_level1_weights,
    rebalance_weights,
)
from features.vabanque_engine.prompts import (
    ANSWER_TYPE_CONTEXT_UPDATE,
    AGENT_MESSAGE_TEMPLATES,
    CALIBRATION_LADDERS_PLACEHOLDER,
    CATEGORY_TWIST_CONTEXT_UPDATE,
    DEFAULT_QUESTION_GENERATION_CONTEXT,
    GENERATED_CATEGORY_PLACEHOLDER,
    LEGACY_DEFAULT_QUESTION_GENERATION_PROMPT,
    PREVIOUS_QUESTIONS_PLACEHOLDER,
    PREVIOUS_QUESTIONS_CONTEXT_REMINDER,
    QUESTION_GENERATION_CLUE_STYLE_CONTEXT_UPDATE,
    QUESTION_GENERATION_CONTEXT_UPDATE,
    TYPE_ANSWER_GENERATION_PROMPT_TEMPLATE,
    TYPE_OF_ANSWER_PLACEHOLDER,
)
from services.ai import (
    AI_API_ERRORS,
    PromptCacheMode,
    create_response,
    require_api_key,
    response_statistics,
)
from shared.config import PROJECT_DIR
from shared.openai_ui import (
    read_ai_settings,
    render_openai_settings,
    render_token_cost_summary,
    render_token_usage,
)


_CATEGORY_IDS_KEY = "vabanque_engine_level1_ids"
_CATEGORY_DEFAULT_WEIGHTS_KEY = (
    "vabanque_engine_level1_default_weights"
)
_WEIGHTS_KEY = "vabanque_engine_level1_weights"
_LEVEL2_PROBABILITIES_KEY = "vabanque_engine_level2_probabilities"
_LEVEL3_PROBABILITIES_KEY = "vabanque_engine_level3_probabilities"
_QUESTION_TYPE_IDS_KEY = "vabanque_engine_question_type_ids"
_QUESTION_TYPE_WEIGHTS_KEY = "vabanque_engine_question_type_weights"
_COUNT_KEY = "vabanque_engine_category_count"
_COUNT_VALUE_KEY = "vabanque_engine_category_count_value"
_RESULTS_KEY = "vabanque_engine_generated_categories"
_CATEGORY_TO_PROVIDE_KEY = "vabanque_engine_category_to_provide"
_PROVIDED_CATEGORY_KEY = "vabanque_engine_provided_category"
_PROVIDED_CATEGORY_CONTEXT_KEY = (
    "vabanque_engine_provided_category_context"
)
_PROVIDED_CATEGORY_TWIST_CONTEXT_KEY = (
    "vabanque_engine_provided_category_twist_context"
)
_PROVIDED_ANSWER_TYPES_KEY = "vabanque_engine_provided_answer_types"
_DRAWN_ANSWER_TYPES_KEY = "vabanque_engine_drawn_answer_types"
_DRAWN_ANSWER_TYPE_GROUPS_KEY = (
    "vabanque_engine_drawn_answer_type_groups"
)
_DRAWN_ANSWER_TYPE_DRAWS_KEY = (
    "vabanque_engine_drawn_answer_type_draws"
)
_PROVIDED_ANSWER_TYPE_GROUPS_KEY = (
    "vabanque_engine_provided_answer_type_groups"
)
_PROVIDED_ANSWER_TYPE_DRAWS_KEY = (
    "vabanque_engine_provided_answer_type_draws"
)
_TYPE_ANSWER_GENERATOR_PREFIX = "vabanque_type_answers_generator"
_TYPE_ANSWER_CATEGORY_CONTEXT_KEY = (
    "vabanque_engine_type_answer_category_context"
)
_TYPE_ANSWER_GENERATOR_ERROR_KEY = (
    "vabanque_engine_type_answer_generator_error"
)
_TYPE_ANSWER_GENERATED_RESPONSE_KEY = (
    "vabanque_engine_type_answer_generated_response"
)
_TYPE_ANSWER_ASSIGNMENT_STATUS_KEY = (
    "vabanque_engine_type_answer_assignment_status"
)
_CALIBRATION_LADDER_SAMPLES_KEY = (
    "vabanque_engine_calibration_ladder_samples"
)
_CALIBRATION_LADDER_ERROR_KEY = (
    "vabanque_engine_calibration_ladder_error"
)
_COUNT_DEFAULT_VERSION_KEY = "vabanque_engine_category_count_default_version"
_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY = (
    "vabanque_engine_descend_probability_default_version"
)
_AUTOMATIC_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY = (
    "vabanque_engine_automatic_descend_probability_default_version"
)
_AGENT_MESSAGE_TEMPLATE_VERSION_KEY = (
    "vabanque_engine_agent_message_template_version"
)
_QUESTION_GENERATOR_EXPANDED_KEY = (
    "vabanque_engine_question_generator_expanded_after_response"
)
_QUESTION_GRAPH_DOT_KEY = "vabanque_engine_question_graph_dot"
_QUESTION_GRAPH_ERROR_KEY = "vabanque_engine_question_graph_error"
_CATEGORY_SAVE_STATUS_KEY = "vabanque_engine_category_save_status"
_CATEGORY_SAVE_ERROR_KEY = "vabanque_engine_category_save_error"
_AUTOMATIC_POPULATION_LEVEL1_MODE_KEY = (
    "vabanque_engine_automatic_population_level1_mode"
)
_AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY = (
    "vabanque_engine_automatic_population_level2_probability"
)
_AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY = (
    "vabanque_engine_automatic_population_level3_probability"
)
_AUTOMATIC_POPULATION_STATUS_KEY = (
    "vabanque_engine_automatic_population_status"
)
_AUTOMATIC_POPULATION_ERROR_KEY = (
    "vabanque_engine_automatic_population_error"
)
_AUTOMATIC_POPULATION_STEP_KEY = (
    "vabanque_engine_automatic_population_step"
)
_AUTOMATIC_POPULATION_DURATION_KEY = (
    "vabanque_engine_automatic_population_duration"
)
_AUTOMATIC_POPULATION_SAVED_KEY = (
    "vabanque_engine_automatic_population_saved"
)
_AUTOMATIC_POPULATION_GRAPH_DOT_KEY = (
    "vabanque_engine_automatic_population_graph_dot"
)
_AUTOMATIC_POPULATION_SUPPRESS_QUESTION_EXPANSION_KEY = (
    "vabanque_engine_automatic_population_suppress_question_expansion"
)
_AUTOMATIC_POPULATION_WARNINGS_KEY = (
    "vabanque_engine_automatic_population_warnings"
)
_AUTOMATIC_POPULATION_TOKEN_USAGE_KEY = (
    "vabanque_engine_automatic_population_token_usage"
)
_AUTOMATIC_POPULATION_TRANSIENT_KEYS = (
    _AUTOMATIC_POPULATION_STATUS_KEY,
    _AUTOMATIC_POPULATION_ERROR_KEY,
    _AUTOMATIC_POPULATION_STEP_KEY,
    _AUTOMATIC_POPULATION_DURATION_KEY,
    _AUTOMATIC_POPULATION_SAVED_KEY,
    _AUTOMATIC_POPULATION_GRAPH_DOT_KEY,
    _AUTOMATIC_POPULATION_SUPPRESS_QUESTION_EXPANSION_KEY,
    _AUTOMATIC_POPULATION_WARNINGS_KEY,
    _AUTOMATIC_POPULATION_TOKEN_USAGE_KEY,
)
_COMMON_CONTEXT_DEFAULT_VERSION_KEY = (
    "vabanque_engine_common_context_default_version"
)
_COMMON_SETTINGS_KEY_PREFIX = "vabanque_question_generation_gpt"
_MODEL_CONTEXT_VALUE_KEY = (
    f"{_COMMON_SETTINGS_KEY_PREFIX}_model_context_value"
)
_MODEL_CONTEXT_RESTORE_PENDING_KEY = (
    "vabanque_engine_model_context_restore_pending"
)
_MODEL_CONTEXT_UPDATE_STATUS_KEY = (
    "vabanque_engine_model_context_update_status"
)
_MODEL_CONTEXT_HISTORY_ERROR_KEY = (
    "vabanque_engine_model_context_history_error"
)
_TYPE_ANSWER_SETTINGS_KEY_PREFIX = "vabanque_type_answers_generator_settings"
_TYPE_ANSWER_SEND_PENDING_KEY = (
    f"{_TYPE_ANSWER_GENERATOR_PREFIX}_send_message_pending"
)
_TYPE_ANSWER_CONTEXT_VALUE_KEY = (
    f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context_value"
)
_TYPE_ANSWER_CONTEXT_RESTORE_PENDING_KEY = (
    "vabanque_engine_type_answer_model_context_restore_pending"
)
_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY = (
    "vabanque_engine_type_answer_model_context_update_status"
)
_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY = (
    "vabanque_engine_type_answer_model_context_history_error"
)
_TYPE_ANSWER_DEFAULT_CONTEXT_KEY = (
    "vabanque_engine_type_answer_default_model_context"
)
_TYPE_ANSWER_CONTEXT_INITIALIZED_KEY = (
    "vabanque_engine_type_answer_context_initialized"
)
_TYPE_ANSWER_INSTRUCTIONS_INITIALIZED_KEY = (
    "vabanque_engine_type_answer_instructions_initialized"
)
_CATEGORY_TWEAKER_PREFIX = "vabanque_category_tweaker"
_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX = (
    "vabanque_category_tweaker_settings"
)
_CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY = (
    "vabanque_engine_category_tweaker_input_category_context"
)
_CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY = (
    "vabanque_engine_category_tweaker_final_category_context"
)
_CATEGORY_TO_TWISTER_SENT_KEY = (
    "vabanque_engine_category_to_twister_sent"
)
_TWISTED_CATEGORY_TO_QUESTION_GENERATOR_SENT_KEY = (
    "vabanque_engine_twisted_category_to_question_generator_sent"
)
_CATEGORY_TO_TYPE_ANSWER_GENERATOR_SENT_KEY = (
    "vabanque_engine_category_to_type_answer_generator_sent"
)
_CATEGORY_TWEAKER_GENERATOR_GUIDANCE_KEY = (
    "vabanque_engine_category_tweaker_generator_guidance"
)
_CATEGORY_TWEAKER_RESPONSE_KEY = (
    "vabanque_engine_category_tweaker_response"
)
_CATEGORY_TWEAKER_OUTCOME_KEY = "vabanque_engine_category_tweaker_outcome"
_CATEGORY_TWEAKER_ERROR_KEY = "vabanque_engine_category_tweaker_error"
_CATEGORY_TWEAKER_PROBABILITY_KEY = (
    "vabanque_engine_category_tweaker_probability"
)
_CATEGORY_TWEAKER_SEND_PENDING_KEY = (
    f"{_CATEGORY_TWEAKER_PREFIX}_send_message_pending"
)
_CATEGORY_TWEAKER_CONTEXT_VALUE_KEY = (
    f"{_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX}_model_context_value"
)
_CATEGORY_TWEAKER_CONTEXT_RESTORE_PENDING_KEY = (
    "vabanque_engine_category_tweaker_model_context_restore_pending"
)
_CATEGORY_TWEAKER_CONTEXT_UPDATE_STATUS_KEY = (
    "vabanque_engine_category_tweaker_model_context_update_status"
)
_CATEGORY_TWEAKER_CONTEXT_HISTORY_ERROR_KEY = (
    "vabanque_engine_category_tweaker_model_context_history_error"
)
_CATEGORY_TWEAKER_DEFAULT_CONTEXT_KEY = (
    "vabanque_engine_category_tweaker_default_model_context"
)
_CATEGORY_TWEAKER_CONTEXT_INITIALIZED_KEY = (
    "vabanque_engine_category_tweaker_context_initialized"
)
_PREVIOUS_DESCEND_PROBABILITY_DEFAULT = 0.5
_DEFAULT_DESCEND_PROBABILITY = 1.0


def render() -> None:
    st.title("Vabanque Engine v1")
    st.caption(
        "Set level-1 draw weights and the chance to continue to levels 2 and 3. "
        "Child categories are selected with equal probability."
    )

    domains = load_domains()
    level1_domains = tuple(
        domain for domain in domains if domain.hierarchy_level == 1
    )
    if not level1_domains:
        raise ValueError("The category database must contain level-1 domains.")

    children = children_by_parent(domains)
    _initialise_controls(level1_domains)
    weights = st.session_state[_WEIGHTS_KEY]
    max_count = sum(weight > 0 for weight in weights.values())
    st.session_state[_COUNT_KEY] = min(
        max(1, int(st.session_state[_COUNT_KEY])),
        max_count,
    )
    st.session_state[_COUNT_VALUE_KEY] = st.session_state[_COUNT_KEY]

    with st.expander("Phase 1 Generation", expanded=False):
        st.subheader("Category probabilities")
        column_widths = (1.5, 2, 2, 2)
        headings = st.columns(column_widths, gap="large")
        headings[0].markdown("**Level 1 category**")
        headings[1].markdown("**Level 1: category weight**")
        headings[2].markdown("**Level 2: chance to descend**")
        headings[3].markdown("**Level 3: chance to descend**")

        adjustment_columns = st.columns(column_widths, gap="large")
        with adjustment_columns[1]:
            st.button(
                "Distribute equally",
                key="vabanque_engine_distribute_level1_equally",
                on_click=_distribute_level1_equally,
                args=(tuple(domain.domain_id for domain in level1_domains),),
            )
        with adjustment_columns[2]:
            _render_bulk_adjustment(2)
        with adjustment_columns[3]:
            _render_bulk_adjustment(3)

        for domain in level1_domains:
            row = st.columns(column_widths, gap="large")
            with row[0]:
                st.markdown(f"**{domain.domain_name}**")
            with row[1]:
                _render_probability_control(domain, 1)
            with row[2]:
                _render_probability_control(
                    domain,
                    2,
                    disabled=not any(
                        child.hierarchy_level == 2
                        for child in children.get(domain.domain_id, ())
                    ),
                )
            with row[3]:
                has_level3 = any(
                    grandchild.hierarchy_level == 3
                    for child in children.get(domain.domain_id, ())
                    for grandchild in children.get(child.domain_id, ())
                )
                _render_probability_control(
                    domain,
                    3,
                    disabled=not has_level3,
                )

        weights = st.session_state[_WEIGHTS_KEY]
        st.caption(
            f"Level-1 weights total: {sum(weights.values()):.6f}. "
            f"Unique categories available: "
            f"{sum(weight > 0 for weight in weights.values())}."
        )

    st.subheader("Generate categories")
    st.number_input(
        "Number of categories",
        min_value=1,
        max_value=max_count,
        step=1,
        key=_COUNT_KEY,
        on_change=_save_category_count,
        help=(
            "A level-1 category can appear only once. The maximum updates "
            "when a category's weight is set to 0."
        ),
    )
    if st.button("Generate categories", type="primary"):
        _reset_generator_workflow()
        st.session_state[_RESULTS_KEY] = generate_categories(
            domains,
            weights,
            st.session_state[_LEVEL2_PROBABILITIES_KEY],
            st.session_state[_LEVEL3_PROBABILITIES_KEY],
            int(st.session_state[_COUNT_KEY]),
        )

    generated_categories = st.session_state.get(_RESULTS_KEY, ())
    if generated_categories:
        _render_generated_categories(
            generated_categories,
        )

    with st.expander("Phase 2 Generation", expanded=False):
        question_types = load_question_types()
        _initialise_question_type_controls(question_types)
        question_type_ids = tuple(
            question_type.type_id for question_type in question_types
        )
        st.button(
            "Distribute equally",
            key="vabanque_engine_distribute_question_types_equally",
            on_click=_distribute_question_types_equally,
            args=(question_type_ids,),
        )
        st.caption(
            "Default weights come from effective_weight_pct and are restored "
            "for each new app session."
        )
        _render_question_type_weights(question_types)

    _render_category_tweaker()
    _render_type_answer_generator()
    calibration_error = st.session_state.pop(
        _CALIBRATION_LADDER_ERROR_KEY,
        None,
    )
    if calibration_error:
        st.error(calibration_error)

    with st.expander(
        "Question Generator GPT",
        expanded=_has_question_agent_conversation(),
    ):
        _initialise_question_generation_defaults()
        st.caption(
            "Model settings, model context, and chatbot instructions are "
            "shared by all five question-generation agents."
        )
        (
            model,
            max_output_tokens,
            reasoning_effort,
            verbosity,
            instructions,
            context_message,
            _,
        ) = render_openai_settings(
            key_prefix=_COMMON_SETTINGS_KEY_PREFIX,
            default_instructions="",
            default_context=DEFAULT_QUESTION_GENERATION_CONTEXT,
            render_chat=lambda _: None,
            default_max_output_tokens=1200,
            default_prompt_cache_mode="implicit",
            context_instructions_stacked=True,
            on_model_context_change=_remember_model_context,
            on_update_model_context=_update_model_context_version,
        )
        _render_model_context_update_status()
        ai = read_ai_settings(
            _COMMON_SETTINGS_KEY_PREFIX,
            default_prompt_cache_mode="implicit",
        )
        question_generation_settings = OpenAIChatSettings(
            model=model,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            verbosity=verbosity,
            prompt_cache_mode=ai.prompt_cache_mode,
            instructions=instructions,
            context_message=context_message,
            thinking_enabled=ai.thinking_enabled,
            history_turns=ai.history_turns,
        )
        _render_question_generation_engines(question_generation_settings)

    _render_saved_category_inventory()
    if not (
        st.session_state.get(_AUTOMATIC_POPULATION_STATUS_KEY)
        or st.session_state.get(_AUTOMATIC_POPULATION_ERROR_KEY)
    ):
        _render_question_flow_controls()
    _render_automatic_population(domains, level1_domains)


def _render_question_generation_engines(
    settings: OpenAIChatSettings,
) -> None:
    question_columns = st.columns(5, gap="small")
    for question_number, column in enumerate(question_columns, start=1):
        key_prefix = _question_key_prefix(question_number)
        history_filename = (
            "vabanque_question_generation_prompts.json"
            if question_number == 1
            else f"vabanque_question_{question_number}_of_5_prompts.json"
        )
        history_path = PROJECT_DIR / ".data" / history_filename
        with column:
            render_free_chat(
                title=f"Question {question_number}/5",
                key_prefix=key_prefix,
                default_prompt=_agent_message_for_question(question_number),
                default_context="",
                default_instructions="",
                history_path=history_path,
                history_title=f"Question {question_number}/5",
                settings=settings,
                compact_title=True,
                clear_conversation_label=(
                    "Clear conversation and questions history"
                ),
                show_user_messages=False,
                on_clear_conversation=partial(
                    _clear_question_agent_history,
                    question_number,
                    history_path,
                ),
                on_send_to_next=(
                    partial(_send_questions_to_next_bot, question_number)
                    if question_number < len(AGENT_MESSAGE_TEMPLATES)
                    else None
                ),
                on_response=_mark_question_generator_as_expanded,
            )
            if question_number == len(question_columns):
                _render_model_context_versions(
                    expander_title="Questions Generator Context Versions",
                    history_key_prefix=(
                        "vabanque_questions_generator_model_context_version"
                    ),
                )


def _render_question_flow_controls() -> None:
    if (
        _latest_question_response(QUESTION_COUNT) is not None
        and not st.session_state.get(_AUTOMATIC_POPULATION_SAVED_KEY, False)
    ):
        if st.button(
            "Save Category",
            key="vabanque_engine_save_category",
            type="primary",
        ):
            try:
                flow = _current_question_flow()
                record_id = save_category(
                    flow.category,
                    flow.level_1_hierarchy,
                    flow.questions,
                    token_usage=tuple(
                        _collect_category_token_usage_records()
                    ),
                )
            except (OSError, sqlite3.Error, ValueError) as error:
                st.session_state[_CATEGORY_SAVE_ERROR_KEY] = str(error)
            else:
                st.session_state[_CATEGORY_SAVE_STATUS_KEY] = (
                    f"Category saved as record {record_id}."
                )
                st.session_state.pop(_CATEGORY_SAVE_ERROR_KEY, None)

        save_error = st.session_state.pop(_CATEGORY_SAVE_ERROR_KEY, None)
        if save_error:
            st.error(f"Could not save category: {save_error}")
        save_status = st.session_state.get(_CATEGORY_SAVE_STATUS_KEY)
        if save_status:
            st.success(save_status)

    with st.expander(
        "Question graph",
        expanded=bool(st.session_state.get(_QUESTION_GRAPH_DOT_KEY)),
    ):
        if st.button(
            "Generate question flow",
            key="vabanque_engine_generate_question_flow",
            type="primary",
        ):
            try:
                graph = build_question_graph_dot(_current_question_flow())
            except ValueError as error:
                st.session_state.pop(_QUESTION_GRAPH_DOT_KEY, None)
                st.session_state[_QUESTION_GRAPH_ERROR_KEY] = str(error)
            else:
                st.session_state[_QUESTION_GRAPH_DOT_KEY] = graph
                st.session_state.pop(_QUESTION_GRAPH_ERROR_KEY, None)

        graph_error = st.session_state.pop(_QUESTION_GRAPH_ERROR_KEY, None)
        if graph_error:
            st.error(f"Could not generate question flow: {graph_error}")
        graph = st.session_state.get(_QUESTION_GRAPH_DOT_KEY)
        if graph:
            st.graphviz_chart(graph, width="stretch")
            _render_category_token_summary()

def _render_automatic_population(
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
) -> None:
    if (
        st.session_state.get(
            _AUTOMATIC_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY
        )
        != 1
    ):
        for key in (
            _AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY,
            _AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY,
        ):
            if st.session_state.get(
                key,
                _PREVIOUS_DESCEND_PROBABILITY_DEFAULT,
            ) == _PREVIOUS_DESCEND_PROBABILITY_DEFAULT:
                st.session_state[key] = _DEFAULT_DESCEND_PROBABILITY
        st.session_state[
            _AUTOMATIC_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY
        ] = 1

    labels = {
        "current": "Current manual Level 1 settings",
        "equal": "All equal weights",
        "default": "Default weights (waga)",
        "random": "Random weights for each run",
    }
    with st.expander(
        "Automatic Population",
        expanded=bool(
            st.session_state.get(_AUTOMATIC_POPULATION_STATUS_KEY)
            or st.session_state.get(_AUTOMATIC_POPULATION_ERROR_KEY)
        ),
    ):
        st.selectbox(
            "Level 1 category weighting",
            options=tuple(labels),
            format_func=labels.__getitem__,
            key=_AUTOMATIC_POPULATION_LEVEL1_MODE_KEY,
        )
        st.slider(
            "Level 2 descent probability",
            min_value=0.0,
            max_value=1.0,
            value=_DEFAULT_DESCEND_PROBABILITY,
            step=0.01,
            key=_AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY,
        )
        st.slider(
            "Level 3 descent probability",
            min_value=0.0,
            max_value=1.0,
            value=_DEFAULT_DESCEND_PROBABILITY,
            step=0.01,
            key=_AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY,
        )

        progress_display = st.empty()
        if st.button(
            "Generate Category",
            key="vabanque_engine_automatic_population_generate",
            type="primary",
        ):
            _run_automatic_population(
                domains,
                level1_domains,
                progress_display,
            )
            if (
                st.session_state.get(_AUTOMATIC_POPULATION_STATUS_KEY)
                or st.session_state.get(_AUTOMATIC_POPULATION_ERROR_KEY)
            ):
                st.rerun()

        status = st.session_state.get(_AUTOMATIC_POPULATION_STATUS_KEY)
        if status:
            st.success(status)
        error = st.session_state.get(_AUTOMATIC_POPULATION_ERROR_KEY)
        if error:
            st.error(error)
        for warning in st.session_state.get(
            _AUTOMATIC_POPULATION_WARNINGS_KEY,
            (),
        ):
            st.warning(warning)
        graph = st.session_state.get(
            _AUTOMATIC_POPULATION_GRAPH_DOT_KEY
        )
        if graph:
            st.graphviz_chart(graph, width="stretch")
            usage_records = st.session_state.get(
                _AUTOMATIC_POPULATION_TOKEN_USAGE_KEY,
                [],
            )
            _render_category_token_summary(usage_records)
        duration = st.session_state.get(_AUTOMATIC_POPULATION_DURATION_KEY)
        if isinstance(duration, (int, float)):
            st.caption(
                f"Processing time: {_format_processing_duration(duration)}"
            )

    st.button(
        "Clear generator",
        key="vabanque_engine_clear_generator",
        on_click=_reset_generator_workflow,
    )


def _render_saved_category_inventory() -> None:
    render_saved_category_inventory_sidebar(load_saved_categories)


def _run_automatic_population(
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
    progress_display,
) -> None:
    started_at = perf_counter()
    for key in _AUTOMATIC_POPULATION_TRANSIENT_KEYS:
        st.session_state.pop(key, None)
    warnings: list[str] = []
    usage_records: list[dict[str, object]] = []
    st.session_state[_AUTOMATIC_POPULATION_TOKEN_USAGE_KEY] = usage_records

    def set_step(step: str) -> None:
        st.session_state[_AUTOMATIC_POPULATION_STEP_KEY] = step
        progress_display.info(step)

    try:
        set_step("Generating Category...")
        level1_weights = _automatic_level1_weights(level1_domains)
        domain_ids = tuple(domain.domain_id for domain in level1_domains)
        level2_probability = float(
            st.session_state.get(
                _AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY,
                _DEFAULT_DESCEND_PROBABILITY,
            )
        )
        level3_probability = float(
            st.session_state.get(
                _AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY,
                _DEFAULT_DESCEND_PROBABILITY,
            )
        )
        generated_category = generate_categories(
            domains,
            level1_weights,
            {
                domain_id: level2_probability
                for domain_id in domain_ids
            },
            {
                domain_id: level3_probability
                for domain_id in domain_ids
            },
            1,
        )[0]
        category = generated_category.path[-1].domain_name
        level_1_hierarchy = generated_category.level1.domain_name

        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        type_settings = _automatic_chat_settings(
            _TYPE_ANSWER_SETTINGS_KEY_PREFIX,
            st.session_state.get(_TYPE_ANSWER_DEFAULT_CONTEXT_KEY, ""),
        )
        question_settings = _automatic_chat_settings(
            _COMMON_SETTINGS_KEY_PREFIX,
            DEFAULT_QUESTION_GENERATION_CONTEXT,
            default_prompt_cache_mode="implicit",
        )
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)

        set_step("Generating Types of Questions...")
        type_response = _run_automatic_chat_request(
            prompt=_type_answer_generation_prompt(category),
            settings=type_settings,
            history_path=(
                PROJECT_DIR
                / ".data"
                / "vabanque_type_of_answers_generator_prompts.json"
            ),
            history_title="Type of Answers generator",
            api_key=type_api_key,
            warnings=warnings,
            usage_records=usage_records,
        )
        groups = parse_answer_type_groups(type_response)

        set_step("Drawing types of answers...")
        draws = draw_answer_types(groups, QUESTION_COUNT)
        answer_types = tuple(answer_type for _, answer_type in draws)
        set_step("Drawing calibration ladders...")
        calibration_ladders = {
            question_number: sample_calibration_ladders(level_1_hierarchy)
            for question_number in range(1, QUESTION_COUNT + 1)
        }

        question_responses: list[str] = []
        previous_questions: list[object] = []
        for question_number in range(1, QUESTION_COUNT + 1):
            set_step(f"Generating Question {question_number}...")
            history_filename = (
                "vabanque_question_generation_prompts.json"
                if question_number == 1
                else (
                    f"vabanque_question_{question_number}_of_5_prompts.json"
                )
            )
            question_response = _run_automatic_chat_request(
                prompt=_build_question_agent_message(
                    question_number,
                    generated_category=category,
                    answer_type=answer_types[question_number - 1],
                    previous_questions=previous_questions,
                    calibration_ladders=calibration_ladders[
                        question_number
                    ],
                    twist_constraints=None,
                ),
                settings=question_settings,
                history_path=PROJECT_DIR / ".data" / history_filename,
                history_title=f"Question {question_number}/5",
                api_key=question_api_key,
                warnings=warnings,
                usage_records=usage_records,
            )
            question_responses.append(question_response)
            if question_number < QUESTION_COUNT:
                previous_questions = _append_question_response(
                    previous_questions,
                    question_response,
                )

        set_step("Generating question graph and saving category...")
        questions = tuple(
            parse_generated_question(response, question_number)
            for question_number, response in enumerate(
                question_responses,
                start=1,
            )
        )
        flow = QuestionFlow(
            original_category=category,
            level_1_hierarchy=level_1_hierarchy,
            category=category,
            tweaker_performed=False,
            question_type_groups=groups,
            answer_types=answer_types,
            questions=questions,
        )
        graph = build_question_graph_dot(flow)
        record_id = save_category(
            flow.category,
            flow.level_1_hierarchy,
            flow.questions,
            token_usage=tuple(usage_records),
        )
        st.session_state[_AUTOMATIC_POPULATION_GRAPH_DOT_KEY] = graph
        st.session_state[_AUTOMATIC_POPULATION_SAVED_KEY] = True
        st.session_state[
            _AUTOMATIC_POPULATION_SUPPRESS_QUESTION_EXPANSION_KEY
        ] = True
        st.session_state[_AUTOMATIC_POPULATION_STATUS_KEY] = (
            f"Category successfully generated and saved to inventory "
            f"(record {record_id}): {flow.category}"
        )
        st.session_state[_AUTOMATIC_POPULATION_DURATION_KEY] = (
            perf_counter() - started_at
        )
        st.session_state[_AUTOMATIC_POPULATION_WARNINGS_KEY] = tuple(warnings)
        st.session_state.pop(_AUTOMATIC_POPULATION_ERROR_KEY, None)
        st.session_state.pop(_AUTOMATIC_POPULATION_STEP_KEY, None)
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        step = st.session_state.get(
            _AUTOMATIC_POPULATION_STEP_KEY,
            "Automatic Population",
        )
        st.session_state[_AUTOMATIC_POPULATION_ERROR_KEY] = (
            f"{step} failed: {error}"
        )
        st.session_state.pop(_AUTOMATIC_POPULATION_STATUS_KEY, None)
        st.session_state.pop(_AUTOMATIC_POPULATION_SAVED_KEY, None)
        st.session_state.pop(_AUTOMATIC_POPULATION_DURATION_KEY, None)
        st.session_state.pop(_AUTOMATIC_POPULATION_GRAPH_DOT_KEY, None)
        st.session_state[
            _AUTOMATIC_POPULATION_SUPPRESS_QUESTION_EXPANSION_KEY
        ] = True
        progress_display.empty()


def _automatic_level1_weights(
    level1_domains: tuple[Domain, ...],
) -> dict[str, float]:
    domain_ids = tuple(domain.domain_id for domain in level1_domains)
    mode = st.session_state.get(
        _AUTOMATIC_POPULATION_LEVEL1_MODE_KEY,
        "current",
    )
    if mode == "current":
        weights = st.session_state.get(_WEIGHTS_KEY)
        if not isinstance(weights, dict):
            raise ValueError("Current manual Level 1 weights are unavailable.")
        return weights.copy()
    if mode == "equal":
        return initial_weights(domain_ids)
    if mode == "default":
        return default_level1_weights(level1_domains)
    if mode == "random":
        return random_level1_weights(domain_ids)
    raise ValueError(f"Unknown Level 1 weighting mode: {mode!r}.")


def _automatic_chat_settings(
    settings_prefix: str,
    default_context: str,
    *,
    default_prompt_cache_mode: PromptCacheMode = "explicit",
) -> OpenAIChatSettings:
    ai = read_ai_settings(
        settings_prefix,
        default_prompt_cache_mode=default_prompt_cache_mode,
    )
    return OpenAIChatSettings(
        model=ai.model,
        max_output_tokens=ai.max_output_tokens,
        reasoning_effort=ai.reasoning_effort,
        verbosity=ai.verbosity,
        prompt_cache_mode=ai.prompt_cache_mode,
        instructions=st.session_state.get(
            f"{settings_prefix}_instructions",
            "",
        ),
        context_message=st.session_state.get(
            f"{settings_prefix}_model_context",
            default_context,
        ),
        thinking_enabled=ai.thinking_enabled,
        history_turns=ai.history_turns,
    )


def _run_automatic_chat_request(
    *,
    prompt: str,
    settings: OpenAIChatSettings,
    history_path: Path,
    history_title: str,
    api_key: str,
    warnings: list[str],
    usage_records: list[dict[str, object]],
) -> str:
    prompt_record = record_prompt(prompt, history_path)

    input_messages = []
    if settings.context_message.strip():
        input_messages.append(
            {"role": "user", "content": settings.context_message}
        )
    input_messages.extend(build_context([], prompt))
    response = create_response(
        api_key=api_key,
        model=settings.model,
        instructions=settings.instructions.strip(),
        input=input_messages,
        max_output_tokens=settings.max_output_tokens,
        reasoning_effort=settings.reasoning_effort,
        verbosity=settings.verbosity,
        thinking_enabled=settings.thinking_enabled,
        prompt_cache_mode=settings.prompt_cache_mode,
    )
    usage = {
        "model": settings.model,
        **response_statistics(response),
        "output_token_limit": settings.max_output_tokens,
    }
    usage_records.append(usage)
    st.session_state[_AUTOMATIC_POPULATION_TOKEN_USAGE_KEY] = usage_records
    if usage["status"] != "completed":
        raise ValueError(
            f"Model response status: {usage['status']}; "
            f"reason: {usage['incomplete_reason'] or 'unavailable'}."
        )

    answer = response.output_text.strip()
    if not answer:
        raise ValueError("Model returned an empty response.")

    try:
        save_prompt_response(prompt_record.prompt_id, answer, history_path)
    except (OSError, ValueError) as error:
        warnings.append(
            f"{history_title} response was generated, but its prompt history "
            f"could not be updated: {error}"
        )
    return answer


def _format_processing_duration(duration: float) -> str:
    whole_seconds = max(0, int(duration))
    hours, remainder = divmod(whole_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def _current_question_flow() -> QuestionFlow:
    original_context = st.session_state.get(
        _CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY
    )
    provided_context = st.session_state.get(_PROVIDED_CATEGORY_CONTEXT_KEY)
    if (
        not isinstance(original_context, tuple)
        or len(original_context) != 2
        or not isinstance(provided_context, tuple)
        or len(provided_context) != 2
        or any(
            not isinstance(value, str) or not value.strip()
            for value in (*original_context, *provided_context)
        )
    ):
        raise ValueError(
            "Generate and send a category through the Category Tweaker "
            "before building its question flow."
        )

    questions = []
    for question_number in range(1, QUESTION_COUNT + 1):
        response = _latest_question_response(question_number)
        if response is None:
            raise ValueError(
                f"Question {question_number}/5 has no GPT response yet."
            )
        questions.append(
            parse_generated_question(response, question_number)
        )

    tweaker_performed = (
        st.session_state.get(_CATEGORY_TWEAKER_OUTCOME_KEY) == "twisted"
    )
    if tweaker_performed:
        question_type_groups: tuple[AnswerTypeGroup, ...] = ()
        answer_types = None
    else:
        raw_groups = st.session_state.get(_PROVIDED_ANSWER_TYPE_GROUPS_KEY)
        raw_answer_types = st.session_state.get(_PROVIDED_ANSWER_TYPES_KEY)
        if (
            not isinstance(raw_groups, tuple)
            or not raw_groups
            or any(
                not isinstance(group, AnswerTypeGroup)
                for group in raw_groups
            )
        ):
            raise ValueError(
                "Generated question-type groups are unavailable."
            )
        if (
            not isinstance(raw_answer_types, (tuple, list))
            or len(raw_answer_types) != QUESTION_COUNT
            or any(
                not isinstance(answer_type, str) or not answer_type.strip()
                for answer_type in raw_answer_types
            )
        ):
            raise ValueError("Five drawn answer types are required.")
        question_type_groups = raw_groups
        answer_types = tuple(raw_answer_types)

    return QuestionFlow(
        original_category=original_context[0],
        level_1_hierarchy=provided_context[1],
        category=provided_context[0],
        tweaker_performed=tweaker_performed,
        question_type_groups=question_type_groups,
        answer_types=answer_types,
        questions=tuple(questions),
    )


def _latest_question_response(question_number: int) -> str | None:
    messages = st.session_state.get(
        f"{_question_key_prefix(question_number)}_messages",
        (),
    )
    if not isinstance(messages, (list, tuple)):
        return None
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
    return None


def _reset_generator_workflow() -> None:
    for key in (_RESULTS_KEY, _CATEGORY_TO_PROVIDE_KEY):
        st.session_state.pop(key, None)

    for key in _AUTOMATIC_POPULATION_TRANSIENT_KEYS:
        st.session_state.pop(key, None)

    for question_number in range(1, QUESTION_COUNT + 1):
        key_prefix = _question_key_prefix(question_number)
        for suffix in (
            "messages",
            "error",
            "send_message_pending",
            "send_to_next_pending",
            "reset_prompt_pending",
        ):
            st.session_state.pop(f"{key_prefix}_{suffix}", None)
        st.session_state.pop(
            _previous_questions_state_key(question_number),
            None,
        )

    for key in (
        _QUESTION_GENERATOR_EXPANDED_KEY,
        _QUESTION_GRAPH_DOT_KEY,
        _QUESTION_GRAPH_ERROR_KEY,
        _CATEGORY_SAVE_STATUS_KEY,
        _CATEGORY_SAVE_ERROR_KEY,
    ):
        st.session_state.pop(key, None)

    _reset_category_tweaker_stage()
    _reset_answer_type_stage()


def _has_question_agent_conversation() -> bool:
    if (
        st.session_state.get(_AUTOMATIC_POPULATION_STATUS_KEY)
        or st.session_state.get(_AUTOMATIC_POPULATION_ERROR_KEY)
    ):
        return False
    if st.session_state.pop(
        _AUTOMATIC_POPULATION_SUPPRESS_QUESTION_EXPANSION_KEY,
        False,
    ):
        return False
    return st.session_state.get(
        _QUESTION_GENERATOR_EXPANDED_KEY,
        False,
    ) or any(
        st.session_state.get(
            f"{_question_key_prefix(question_number)}_messages"
        )
        for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1)
    )


def _mark_question_generator_as_expanded(_: str) -> None:
    st.session_state[_QUESTION_GENERATOR_EXPANDED_KEY] = True


def _initialise_question_generation_defaults() -> None:
    context_key = f"{_COMMON_SETTINGS_KEY_PREFIX}_model_context"
    context_was_present = context_key in st.session_state
    existing_context = st.session_state.get(context_key, "")
    pending_context = st.session_state.pop(
        _MODEL_CONTEXT_RESTORE_PENDING_KEY,
        None,
    )
    if pending_context is not None:
        existing_context = pending_context
        context_was_present = True
        st.session_state[context_key] = pending_context
        st.session_state[_MODEL_CONTEXT_VALUE_KEY] = pending_context
        st.session_state[_COMMON_CONTEXT_DEFAULT_VERSION_KEY] = 7
        st.session_state[
            f"{_COMMON_SETTINGS_KEY_PREFIX}_context_expanded"
        ] = True

    context_version = st.session_state.get(
        _COMMON_CONTEXT_DEFAULT_VERSION_KEY,
        0,
    )
    if context_version < 7:
        if not existing_context.strip():
            existing_context = DEFAULT_QUESTION_GENERATION_CONTEXT
            st.session_state[context_key] = existing_context
        else:
            additions = []
            if (
                context_version < 2
                and DEFAULT_QUESTION_GENERATION_CONTEXT not in existing_context
                and QUESTION_GENERATION_CONTEXT_UPDATE not in existing_context
            ):
                additions.append(QUESTION_GENERATION_CONTEXT_UPDATE)
            if PREVIOUS_QUESTIONS_CONTEXT_REMINDER not in existing_context:
                additions.append(PREVIOUS_QUESTIONS_CONTEXT_REMINDER)
            if ANSWER_TYPE_CONTEXT_UPDATE not in existing_context:
                additions.append(ANSWER_TYPE_CONTEXT_UPDATE)
            if (
                "Dodatkowa zasada i zakazy twistu kategorii"
                not in existing_context
            ):
                additions.append(CATEGORY_TWIST_CONTEXT_UPDATE)
            if "Forma i długość wskazówki" not in existing_context:
                additions.append(
                    QUESTION_GENERATION_CLUE_STYLE_CONTEXT_UPDATE
                )
            if additions:
                existing_context = (
                    f"{existing_context.rstrip()}\n\n"
                    + "\n\n".join(additions)
                )
                st.session_state[context_key] = existing_context
        if _MODEL_CONTEXT_VALUE_KEY in st.session_state:
            st.session_state[_MODEL_CONTEXT_VALUE_KEY] = existing_context
        st.session_state[_COMMON_CONTEXT_DEFAULT_VERSION_KEY] = 7

    if _MODEL_CONTEXT_VALUE_KEY not in st.session_state:
        try:
            history = load_model_context_history()
            if not history.versions:
                active_context = (
                    existing_context
                    if context_was_present and existing_context.strip()
                    else DEFAULT_QUESTION_GENERATION_CONTEXT
                )
                add_model_context_version(active_context)
            elif context_was_present and existing_context.strip():
                active_context = existing_context
                if active_context != history.versions[-1].content:
                    add_model_context_version(active_context)
            else:
                active_context = history.versions[-1].content
            st.session_state[_MODEL_CONTEXT_VALUE_KEY] = active_context
        except (OSError, ValueError) as error:
            st.session_state[_MODEL_CONTEXT_HISTORY_ERROR_KEY] = str(error)
            active_context = (
                existing_context
                if context_was_present and isinstance(existing_context, str)
                else DEFAULT_QUESTION_GENERATION_CONTEXT
            )
            st.session_state[_MODEL_CONTEXT_VALUE_KEY] = active_context

    if not context_was_present:
        st.session_state[context_key] = st.session_state[
            _MODEL_CONTEXT_VALUE_KEY
        ]

    if st.session_state.get(_AGENT_MESSAGE_TEMPLATE_VERSION_KEY) != 6:
        for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
            draft_key = f"{_question_key_prefix(question_number)}_input_draft"
            existing_draft = st.session_state.get(draft_key)
            if (
                existing_draft is None
                or existing_draft
                == LEGACY_DEFAULT_QUESTION_GENERATION_PROMPT
                or (
                    "Twórz wyłącznie pytania o trudności" in existing_draft
                    and "Skala odniesienia" not in existing_draft
                )
            ):
                st.session_state[draft_key] = _agent_message_for_question(
                    question_number
                )
            else:
                updated_draft = existing_draft
                if (
                    question_number == 1
                    and "Poprzednie Pytania:" in updated_draft
                ):
                    updated_draft = updated_draft.split(
                        "Poprzednie Pytania:",
                        maxsplit=1,
                    )[0].rstrip()
                if (
                    question_number > 1
                    and "Poprzednie Pytania:" not in updated_draft
                ):
                    draft_lines = updated_draft.splitlines()
                    category_line_index = next(
                        (
                            index
                            for index, line in enumerate(draft_lines)
                            if line.startswith("Kategoria:")
                        ),
                        None,
                    )
                    if category_line_index is not None:
                        draft_lines.insert(
                            category_line_index + 1,
                            "Poprzednie Pytania: "
                            + _previous_questions_text(question_number),
                        )
                        updated_draft = "\n".join(draft_lines)
                if "Dodatkowa zasada:" not in updated_draft:
                    updated_draft = _ensure_type_of_answer_field(updated_draft)
                st.session_state[draft_key] = updated_draft
        st.session_state[_AGENT_MESSAGE_TEMPLATE_VERSION_KEY] = 6


def _remember_model_context() -> None:
    context_key = f"{_COMMON_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_MODEL_CONTEXT_VALUE_KEY] = st.session_state.get(
        context_key,
        "",
    )


def _initialise_category_tweaker_model_context() -> None:
    context_key = f"{_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX}_model_context"
    context_was_present = context_key in st.session_state
    existing_context = st.session_state.get(context_key, "")
    if not isinstance(existing_context, str):
        existing_context = ""

    pending_context = st.session_state.pop(
        _CATEGORY_TWEAKER_CONTEXT_RESTORE_PENDING_KEY,
        None,
    )
    try:
        history = load_model_context_history(
            CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH
        )
        if not history.versions:
            raise ValueError("No Category Tweaker Model Context versions are saved.")
        default_context = next(
            (
                version.content
                for version in history.versions
                if version.content.strip()
            ),
            history.versions[0].content,
        )
        st.session_state[_CATEGORY_TWEAKER_DEFAULT_CONTEXT_KEY] = (
            default_context
        )

        if pending_context is not None:
            active_context = pending_context
            st.session_state[
                f"{_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX}_context_expanded"
            ] = True
            st.session_state[_CATEGORY_TWEAKER_CONTEXT_INITIALIZED_KEY] = True
        elif not st.session_state.get(
            _CATEGORY_TWEAKER_CONTEXT_INITIALIZED_KEY
        ):
            active_context = history.versions[-1].content
            st.session_state[_CATEGORY_TWEAKER_CONTEXT_INITIALIZED_KEY] = True
        elif not context_was_present:
            active_context = st.session_state.get(
                _CATEGORY_TWEAKER_CONTEXT_VALUE_KEY,
                history.versions[-1].content,
            )
        elif _CATEGORY_TWEAKER_CONTEXT_VALUE_KEY not in st.session_state:
            active_context = existing_context
            if active_context != history.versions[-1].content:
                add_model_context_version(
                    active_context,
                    CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH,
                )
        else:
            active_context = st.session_state[
                _CATEGORY_TWEAKER_CONTEXT_VALUE_KEY
            ]

        st.session_state[context_key] = active_context
        st.session_state[_CATEGORY_TWEAKER_CONTEXT_VALUE_KEY] = active_context
        st.session_state.pop(
            _CATEGORY_TWEAKER_CONTEXT_HISTORY_ERROR_KEY,
            None,
        )
    except (OSError, ValueError) as error:
        st.session_state[_CATEGORY_TWEAKER_CONTEXT_HISTORY_ERROR_KEY] = str(
            error
        )
        st.session_state.setdefault(context_key, existing_context)
        st.session_state.setdefault(
            _CATEGORY_TWEAKER_CONTEXT_VALUE_KEY,
            existing_context,
        )
        st.session_state.setdefault(
            _CATEGORY_TWEAKER_DEFAULT_CONTEXT_KEY,
            existing_context,
        )


def _initialise_type_answer_model_context() -> None:
    context_key = f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    context_was_present = context_key in st.session_state
    existing_context = st.session_state.get(context_key, "")
    if not isinstance(existing_context, str):
        existing_context = ""
    instructions_key = f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_instructions"
    if not st.session_state.get(_TYPE_ANSWER_INSTRUCTIONS_INITIALIZED_KEY):
        st.session_state[instructions_key] = ""
        st.session_state[_TYPE_ANSWER_INSTRUCTIONS_INITIALIZED_KEY] = True

    pending_context = st.session_state.pop(
        _TYPE_ANSWER_CONTEXT_RESTORE_PENDING_KEY,
        None,
    )
    try:
        history = load_model_context_history(
            TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH
        )
        if not history.versions:
            raise ValueError(
                "No Type of Answers Model Context versions are saved."
            )
        default_context = next(
            (
                version.content
                for version in history.versions
                if version.content.strip()
            ),
            history.versions[0].content,
        )
        st.session_state[_TYPE_ANSWER_DEFAULT_CONTEXT_KEY] = default_context

        if pending_context is not None:
            active_context = pending_context
            st.session_state[
                f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_context_expanded"
            ] = True
            st.session_state[_TYPE_ANSWER_CONTEXT_INITIALIZED_KEY] = True
        elif not st.session_state.get(_TYPE_ANSWER_CONTEXT_INITIALIZED_KEY):
            active_context = history.versions[-1].content
            st.session_state[_TYPE_ANSWER_CONTEXT_INITIALIZED_KEY] = True
        elif not context_was_present:
            active_context = st.session_state.get(
                _TYPE_ANSWER_CONTEXT_VALUE_KEY,
                history.versions[-1].content,
            )
        elif _TYPE_ANSWER_CONTEXT_VALUE_KEY not in st.session_state:
            active_context = existing_context
            if active_context != history.versions[-1].content:
                add_model_context_version(
                    active_context,
                    TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH,
                )
        else:
            active_context = st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY]

        st.session_state[context_key] = active_context
        st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = active_context
        st.session_state.pop(_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY, None)
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY] = str(error)
        st.session_state.setdefault(context_key, existing_context)
        st.session_state.setdefault(_TYPE_ANSWER_CONTEXT_VALUE_KEY, existing_context)
        st.session_state.setdefault(_TYPE_ANSWER_DEFAULT_CONTEXT_KEY, existing_context)


def _remember_type_answer_model_context() -> None:
    context_key = f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = st.session_state.get(
        context_key,
        "",
    )


def _remember_category_tweaker_model_context() -> None:
    context_key = f"{_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_CATEGORY_TWEAKER_CONTEXT_VALUE_KEY] = (
        st.session_state.get(context_key, "")
    )


def _update_category_tweaker_model_context_version() -> None:
    content = st.session_state.get(
        f"{_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX}_model_context"
    )
    if not isinstance(content, str):
        st.session_state[_CATEGORY_TWEAKER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Category Tweaker Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(
            content,
            CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_CATEGORY_TWEAKER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            f"Could not save Category Tweaker Model Context version: {error}",
        )
        return

    st.session_state[_CATEGORY_TWEAKER_CONTEXT_VALUE_KEY] = content
    st.session_state.pop(_CATEGORY_TWEAKER_CONTEXT_HISTORY_ERROR_KEY, None)
    if was_created:
        message = f"Saved Category Tweaker Model Context version {version.version}."
    else:
        message = (
            "This Category Tweaker Model Context is already saved as "
            f"version {version.version}."
        )
    st.session_state[_CATEGORY_TWEAKER_CONTEXT_UPDATE_STATUS_KEY] = (
        "success",
        message,
    )


def _render_category_tweaker_model_context_update_status() -> None:
    history_error = st.session_state.get(
        _CATEGORY_TWEAKER_CONTEXT_HISTORY_ERROR_KEY
    )
    if history_error:
        st.error(
            "Could not load Category Tweaker Model Context version history: "
            f"{history_error}"
        )

    status = st.session_state.pop(
        _CATEGORY_TWEAKER_CONTEXT_UPDATE_STATUS_KEY,
        None,
    )
    if status is None:
        return
    status_type, message = status
    if status_type == "error":
        st.error(message)
    else:
        st.success(message)


def _update_type_answer_model_context_version() -> None:
    content = st.session_state.get(
        f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    )
    if not isinstance(content, str):
        st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Type of Answers Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(
            content,
            TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            f"Could not save Type of Answers Model Context version: {error}",
        )
        return

    st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = content
    st.session_state.pop(_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY, None)
    if was_created:
        message = (
            f"Saved Type of Answers Model Context version {version.version}."
        )
    else:
        message = (
            "This Type of Answers Model Context is already saved as "
            f"version {version.version}."
        )
    st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
        "success",
        message,
    )


def _render_type_answer_model_context_update_status() -> None:
    history_error = st.session_state.get(
        _TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY
    )
    if history_error:
        st.error(
            "Could not load Type of Answers Model Context version history: "
            f"{history_error}"
        )

    status = st.session_state.pop(
        _TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY,
        None,
    )
    if status is None:
        return
    status_type, message = status
    if status_type == "error":
        st.error(message)
    else:
        st.success(message)


def _update_model_context_version() -> None:
    content = st.session_state.get(
        f"{_COMMON_SETTINGS_KEY_PREFIX}_model_context"
    )
    if not isinstance(content, str):
        st.session_state[_MODEL_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(content)
    except (OSError, ValueError) as error:
        st.session_state[_MODEL_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            f"Could not save Model Context version: {error}",
        )
        return

    st.session_state[_MODEL_CONTEXT_VALUE_KEY] = content
    st.session_state.pop(_MODEL_CONTEXT_HISTORY_ERROR_KEY, None)
    if was_created:
        message = f"Saved Model Context version {version.version}."
    else:
        message = (
            f"This Model Context is already saved as version "
            f"{version.version}."
        )
    st.session_state[_MODEL_CONTEXT_UPDATE_STATUS_KEY] = (
        "success",
        message,
    )


def _render_model_context_update_status() -> None:
    history_error = st.session_state.get(_MODEL_CONTEXT_HISTORY_ERROR_KEY)
    if history_error:
        st.error(f"Could not load Model Context version history: {history_error}")

    status = st.session_state.pop(_MODEL_CONTEXT_UPDATE_STATUS_KEY, None)
    if status is None:
        return
    status_type, message = status
    if status_type == "error":
        st.error(message)
    else:
        st.success(message)


def _render_model_context_versions(
    *,
    history_path: Path = MODEL_CONTEXT_HISTORY_PATH,
    expander_title: str = "Model Context versions",
    history_key_prefix: str = "vabanque_model_context_version",
    restore_key_prefix: str = "vabanque_restore_model_context_version",
    restore_pending_key: str = _MODEL_CONTEXT_RESTORE_PENDING_KEY,
    context_name: str = "shared question-generation context",
) -> None:
    with st.sidebar.expander(expander_title, expanded=False):
        try:
            history = load_model_context_history(history_path)
        except (OSError, ValueError) as error:
            st.error(f"Could not load Model Context versions: {error}")
            return

        if not history.versions:
            st.caption("No Model Context versions saved yet.")
            return

        for version in reversed(history.versions):
            saved_at = version.updated_at[:19].replace("T", " ")
            if st.button(
                f"Version {version.version} · {saved_at} UTC",
                key=f"{history_key_prefix}_{version.version}",
                use_container_width=True,
            ):
                _show_model_context_version(
                    version,
                    context_name,
                    restore_pending_key,
                    history_key_prefix,
                    restore_key_prefix,
                )


@st.dialog("Model Context version", width="large")
def _show_model_context_version(
    version: ModelContextVersion,
    context_name: str,
    restore_pending_key: str,
    history_key_prefix: str,
    restore_key_prefix: str,
) -> None:
    st.caption(f"Version {version.version} · {version.updated_at} UTC")
    st.text_area(
        "Saved Model Context",
        value=version.content,
        height=400,
        disabled=True,
        key=f"{history_key_prefix}_content_{version.version}",
    )
    st.caption(
        f"Restore this version to the {context_name} Model Context, then "
        "select “Update model Context” to save it as the current version."
    )
    st.button(
        "Restore this version",
        key=f"{restore_key_prefix}_{version.version}",
        on_click=_queue_model_context_restore,
        args=(version.content, restore_pending_key),
        use_container_width=True,
    )


def _queue_model_context_restore(
    content: str,
    restore_pending_key: str = _MODEL_CONTEXT_RESTORE_PENDING_KEY,
) -> None:
    st.session_state[restore_pending_key] = content
    st.rerun()


def _question_key_prefix(question_number: int) -> str:
    if question_number == 1:
        return "vabanque_question_generation_gpt"
    return f"vabanque_question_generation_gpt_{question_number}"


def _agent_message_for_question(question_number: int) -> str:
    twist_guidance = st.session_state.get(
        _PROVIDED_CATEGORY_TWIST_CONTEXT_KEY
    )
    twist_constraints = None
    if isinstance(twist_guidance, dict):
        twist_constraints = (
            f"Dodatkowa zasada: {twist_guidance['zasada']}\n"
            "Zakazy: "
            + json.dumps(
                twist_guidance["zakazy"],
                ensure_ascii=False,
            )
        )
    answer_types = st.session_state.get(_PROVIDED_ANSWER_TYPES_KEY, ())
    answer_type = (
        answer_types[question_number - 1]
        if len(answer_types) >= question_number
        else None
    )
    samples = st.session_state.get(_CALIBRATION_LADDER_SAMPLES_KEY, {})
    return _build_question_agent_message(
        question_number,
        generated_category=st.session_state.get(_PROVIDED_CATEGORY_KEY),
        answer_type=answer_type,
        previous_questions=st.session_state.get(
            _previous_questions_state_key(question_number),
            (),
        ),
        calibration_ladders=samples.get(question_number),
        twist_constraints=twist_constraints,
    )


def _build_question_agent_message(
    question_number: int,
    *,
    generated_category: str | None,
    answer_type: str | None,
    previous_questions: list[object] | tuple[object, ...],
    calibration_ladders: tuple[CalibrationLadder, ...] | None,
    twist_constraints: str | None,
) -> str:
    template = AGENT_MESSAGE_TEMPLATES[question_number - 1]
    if generated_category:
        template = template.replace(
            GENERATED_CATEGORY_PLACEHOLDER,
            generated_category,
        )
    template = template.replace(
        PREVIOUS_QUESTIONS_PLACEHOLDER,
        _format_previous_questions(previous_questions),
    )
    ladder_text = (
        CALIBRATION_LADDERS_PLACEHOLDER
        if calibration_ladders is None
        else json.dumps(
            [ladder.as_prompt_value() for ladder in calibration_ladders],
            ensure_ascii=False,
            indent=2,
        )
    )
    template = template.replace(
        CALIBRATION_LADDERS_PLACEHOLDER,
        ladder_text,
    )
    if twist_constraints is not None:
        return template.replace(
            f"Typ Odpowiedzi: {TYPE_OF_ANSWER_PLACEHOLDER}",
            twist_constraints,
        )
    if answer_type is not None:
        template = template.replace(
            TYPE_OF_ANSWER_PLACEHOLDER,
            answer_type,
        )
    return template


def _ensure_type_of_answer_field(prompt: str) -> str:
    if "Typ Odpowiedzi:" in prompt:
        return prompt

    field = f"Typ Odpowiedzi: {TYPE_OF_ANSWER_PLACEHOLDER}"
    marker = "\n\nTwórz wyłącznie pytania"
    if marker in prompt:
        return prompt.replace(marker, f"\n{field}{marker}", 1)
    return f"{prompt.rstrip()}\n{field}"


def _previous_questions_text(question_number: int) -> str:
    previous_questions = st.session_state.get(
        _previous_questions_state_key(question_number),
        (),
    )
    return _format_previous_questions(previous_questions)


def _format_previous_questions(
    previous_questions: list[object] | tuple[object, ...],
) -> str:
    if not previous_questions:
        return PREVIOUS_QUESTIONS_PLACEHOLDER
    return json.dumps(previous_questions, ensure_ascii=False, indent=2)


def _prepare_calibration_ladders(level_1_hierarchy: str) -> bool:
    try:
        samples = {
            question_number: sample_calibration_ladders(level_1_hierarchy)
            for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1)
        }
    except (FileNotFoundError, ValueError, sqlite3.Error) as error:
        st.session_state[_CALIBRATION_LADDER_ERROR_KEY] = (
            f"Could not load calibration ladders: {error}"
        )
        return False

    st.session_state[_CALIBRATION_LADDER_SAMPLES_KEY] = samples
    st.session_state.pop(_CALIBRATION_LADDER_ERROR_KEY, None)
    return True


def _send_twisted_category_to_question_generators(
    category_context: tuple[str, str],
) -> None:
    twist_guidance = st.session_state.get(
        _CATEGORY_TWEAKER_GENERATOR_GUIDANCE_KEY
    )
    if (
        not isinstance(category_context, tuple)
        or len(category_context) != 2
        or not isinstance(twist_guidance, dict)
    ):
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "A successful category twist is required before sending it to "
            "the Question Generator GPT."
        )
        return

    _reset_answer_type_stage()
    if not _prepare_calibration_ladders(category_context[1]):
        return
    st.session_state[_PROVIDED_CATEGORY_KEY] = category_context[0]
    st.session_state[_PROVIDED_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state[_PROVIDED_CATEGORY_TWIST_CONTEXT_KEY] = twist_guidance
    for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
        draft_key = f"{_question_key_prefix(question_number)}_input_draft"
        st.session_state[draft_key] = _agent_message_for_question(
            question_number
        )
    st.session_state[
        _TWISTED_CATEGORY_TO_QUESTION_GENERATOR_SENT_KEY
    ] = True


def _send_category_to_type_answer_generator(
    category_context: tuple[str, str],
) -> None:
    _reset_answer_type_stage()
    st.session_state[_TYPE_ANSWER_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state[
        f"{_TYPE_ANSWER_GENERATOR_PREFIX}_input_draft"
    ] = _type_answer_generation_prompt(category_context[0])
    st.session_state[_CATEGORY_TO_TYPE_ANSWER_GENERATOR_SENT_KEY] = True


def _reset_answer_type_stage() -> None:
    for key in (
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY,
        _PROVIDED_CATEGORY_KEY,
        _PROVIDED_CATEGORY_CONTEXT_KEY,
        _PROVIDED_CATEGORY_TWIST_CONTEXT_KEY,
        _PROVIDED_ANSWER_TYPES_KEY,
        _DRAWN_ANSWER_TYPES_KEY,
        _DRAWN_ANSWER_TYPE_GROUPS_KEY,
        _DRAWN_ANSWER_TYPE_DRAWS_KEY,
        _TYPE_ANSWER_GENERATED_RESPONSE_KEY,
        _PROVIDED_ANSWER_TYPE_GROUPS_KEY,
        _PROVIDED_ANSWER_TYPE_DRAWS_KEY,
        _TYPE_ANSWER_GENERATOR_ERROR_KEY,
        _TYPE_ANSWER_ASSIGNMENT_STATUS_KEY,
        _CATEGORY_TO_TYPE_ANSWER_GENERATOR_SENT_KEY,
        _CALIBRATION_LADDER_SAMPLES_KEY,
        _CALIBRATION_LADDER_ERROR_KEY,
    ):
        st.session_state.pop(key, None)
    st.session_state[f"{_TYPE_ANSWER_GENERATOR_PREFIX}_messages"] = []
    st.session_state.pop(_TYPE_ANSWER_SEND_PENDING_KEY, None)
    st.session_state.pop(
        f"{_TYPE_ANSWER_GENERATOR_PREFIX}_input_draft",
        None,
    )
    st.session_state.pop(
        f"{_TYPE_ANSWER_GENERATOR_PREFIX}_reset_prompt_pending",
        None,
    )
    for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
        draft_key = f"{_question_key_prefix(question_number)}_input_draft"
        st.session_state[draft_key] = _agent_message_for_question(
            question_number
        )


def _reset_category_tweaker_stage() -> None:
    _clear_category_tweaker_result()
    st.session_state.pop(_CATEGORY_TO_TWISTER_SENT_KEY, None)
    st.session_state.pop(
        _TWISTED_CATEGORY_TO_QUESTION_GENERATOR_SENT_KEY,
        None,
    )
    st.session_state.pop(_CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY, None)
    st.session_state[f"{_CATEGORY_TWEAKER_PREFIX}_messages"] = []
    st.session_state.pop(_CATEGORY_TWEAKER_SEND_PENDING_KEY, None)
    st.session_state.pop(
        f"{_CATEGORY_TWEAKER_PREFIX}_input_draft",
        None,
    )
    st.session_state.pop(
        f"{_CATEGORY_TWEAKER_PREFIX}_reset_prompt_pending",
        None,
    )


def _type_answer_generation_prompt(
    generated_category: str | None,
) -> str:
    category_value = (
        generated_category
        if generated_category is not None
        else GENERATED_CATEGORY_PLACEHOLDER
    )
    return TYPE_ANSWER_GENERATION_PROMPT_TEMPLATE.replace(
        GENERATED_CATEGORY_PLACEHOLDER,
        category_value,
    )


def _category_tweaker_prompt(
    category_context: tuple[str, str] | None,
) -> str:
    if category_context is None:
        return GENERATED_CATEGORY_PLACEHOLDER
    return category_context[0]


def _send_category_to_category_tweaker(
    category_context: tuple[str, str],
) -> None:
    _reset_category_tweaker_stage()
    _reset_answer_type_stage()
    st.session_state[_CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY] = (
        category_context
    )
    st.session_state[
        f"{_CATEGORY_TWEAKER_PREFIX}_input_draft"
    ] = category_context[0]
    st.session_state[_CATEGORY_TO_TWISTER_SENT_KEY] = True


def _render_category_tweaker() -> None:
    category_context = st.session_state.get(
        _CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY
    )
    _initialise_category_tweaker_model_context()
    with st.expander("Category Tweaker", expanded=False):
        st.slider(
            "Probability of applying a category twist",
            min_value=0.0,
            max_value=1.0,
            value=0.0,
            step=0.01,
            format="%.2f",
            key=_CATEGORY_TWEAKER_PROBABILITY_KEY,
            help=(
                "At 0, keep the original category; at 1, always request a "
                "twist from the GPT."
            ),
        )
        if category_context is None:
            st.caption(
                "The generated category will be available after you send it "
                "to the twister."
            )
        else:
            st.caption(f"Category to evaluate: {category_context[0]}")

        (
            model,
            max_output_tokens,
            reasoning_effort,
            verbosity,
            instructions,
            context_message,
            _,
        ) = render_openai_settings(
            key_prefix=_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX,
            default_instructions="",
            default_context=st.session_state[
                _CATEGORY_TWEAKER_DEFAULT_CONTEXT_KEY
            ],
            render_chat=lambda _: None,
            default_max_output_tokens=1200,
            context_instructions_stacked=True,
            on_model_context_change=_remember_category_tweaker_model_context,
            on_update_model_context=(
                _update_category_tweaker_model_context_version
            ),
        )
        _render_category_tweaker_model_context_update_status()
        ai = read_ai_settings(_CATEGORY_TWEAKER_SETTINGS_KEY_PREFIX)
        settings = OpenAIChatSettings(
            model=model,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            verbosity=verbosity,
            prompt_cache_mode=ai.prompt_cache_mode,
            instructions=instructions,
            context_message=context_message,
            thinking_enabled=ai.thinking_enabled,
            history_turns=ai.history_turns,
        )
        render_free_chat(
            title="Category Tweaker",
            key_prefix=_CATEGORY_TWEAKER_PREFIX,
            default_prompt=_category_tweaker_prompt(category_context),
            default_context="",
            default_instructions="",
            history_path=(
                PROJECT_DIR
                / ".data"
                / "vabanque_category_tweaker_prompts.json"
            ),
            history_title="Category Tweaker",
            settings=settings,
            show_title=False,
            show_send_button=False,
            show_messages=False,
            on_response=_apply_category_twist_response,
            on_clear_conversation=_clear_category_tweaker_result,
        )

    st.button(
        "Perform twist",
        key="vabanque_engine_perform_category_twist",
        type="primary",
        on_click=_perform_category_twist,
        disabled=category_context is None,
    )
    outcome = st.session_state.get(_CATEGORY_TWEAKER_OUTCOME_KEY)
    final_category_context = st.session_state.get(
        _CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY
    )
    if outcome == "twisted":
        response = st.session_state.get(_CATEGORY_TWEAKER_RESPONSE_KEY)
        if response:
            st.markdown("**Category Tweaker GPT response**")
            st.code(response, language="json")
        _render_conversation_token_summaries(_CATEGORY_TWEAKER_PREFIX)

    error = st.session_state.pop(_CATEGORY_TWEAKER_ERROR_KEY, None)
    if error:
        st.error(error)
    if outcome == "no_twist" and final_category_context is not None:
        st.info("Twister was not performed.")
        send_column, status_column = st.columns(2)
        with send_column:
            st.button(
                "Send category to Type of Answers Generator GPT",
                key="vabanque_engine_send_category_to_type_answers_generator",
                type="primary",
                on_click=_send_category_to_type_answer_generator,
                args=(final_category_context,),
            )
        with status_column:
            if st.session_state.get(
                _CATEGORY_TO_TYPE_ANSWER_GENERATOR_SENT_KEY
            ):
                st.success("Sent successfully.")
    elif outcome == "twisted" and final_category_context is not None:
        st.success(
            "Twist was performed. The new category is: "
            f"{final_category_context[0]}"
        )
        send_column, status_column = st.columns(2)
        with send_column:
            st.button(
                "Send category to Question Generator GPT",
                key=(
                    "vabanque_engine_send_twisted_category_to_question_"
                    "generators"
                ),
                type="primary",
                on_click=_send_twisted_category_to_question_generators,
                args=(final_category_context,),
            )
        with status_column:
            if st.session_state.get(
                _TWISTED_CATEGORY_TO_QUESTION_GENERATOR_SENT_KEY
            ):
                st.success("Sent successfully.")

    _render_model_context_versions(
        history_path=CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH,
        expander_title="Category Tweaker Context Versions",
        history_key_prefix="vabanque_category_tweaker_model_context_version",
        restore_key_prefix=(
            "vabanque_restore_category_tweaker_model_context_version"
        ),
        restore_pending_key=_CATEGORY_TWEAKER_CONTEXT_RESTORE_PENDING_KEY,
        context_name="Category Tweaker",
    )


def _perform_category_twist() -> None:
    category_context = st.session_state.get(
        _CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY
    )
    if not isinstance(category_context, tuple) or len(category_context) != 2:
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "Send a generated category to the Category Tweaker first."
        )
        return

    probability = st.session_state.get(
        _CATEGORY_TWEAKER_PROBABILITY_KEY,
        0.0,
    )
    if (
        isinstance(probability, bool)
        or not isinstance(probability, (int, float))
        or not 0 <= probability <= 1
    ):
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "Twist probability must be between 0 and 1."
        )
        return

    _clear_category_tweaker_result()
    twist_selected = random() < probability
    if not twist_selected:
        st.session_state[_CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY] = (
            category_context
        )
        st.session_state[_CATEGORY_TWEAKER_OUTCOME_KEY] = "no_twist"
        return

    st.session_state[_CATEGORY_TWEAKER_SEND_PENDING_KEY] = True


def _apply_category_twist_response(content: str) -> None:
    st.session_state[_CATEGORY_TWEAKER_RESPONSE_KEY] = content
    category_context = st.session_state.get(
        _CATEGORY_TWEAKER_INPUT_CATEGORY_CONTEXT_KEY
    )
    if not isinstance(category_context, tuple) or len(category_context) != 2:
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "Send a generated category to the Category Tweaker first."
        )
        return

    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            f"The Category Tweaker response is not valid JSON: {error}"
        )
        return
    if not isinstance(payload, dict):
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "The Category Tweaker response must be a JSON object."
        )
        return

    status = payload.get("status")
    if status == "bez_twistu":
        st.session_state[_CATEGORY_TWEAKER_GENERATOR_GUIDANCE_KEY] = None
        st.session_state[_CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY] = (
            category_context
        )
        st.session_state[_CATEGORY_TWEAKER_OUTCOME_KEY] = "no_twist"
        return
    if status != "ok":
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "Category Tweaker status must be 'ok' or 'bez_twistu'."
        )
        return

    category = payload.get("kategoria")
    guidance = payload.get("dla_generatora")
    if not isinstance(category, str) or not category.strip():
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "A successful twist must contain a non-empty kategoria."
        )
        return
    if (
        not isinstance(guidance, dict)
        or not isinstance(guidance.get("zasada"), str)
        or not guidance["zasada"].strip()
        or not isinstance(guidance.get("zakazy"), list)
        or any(
            not isinstance(restriction, str) or not restriction.strip()
            for restriction in guidance["zakazy"]
        )
    ):
        st.session_state[_CATEGORY_TWEAKER_ERROR_KEY] = (
            "A successful twist must contain dla_generatora.zasada and a "
            "list of non-empty dla_generatora.zakazy."
        )
        return

    st.session_state[_CATEGORY_TWEAKER_GENERATOR_GUIDANCE_KEY] = guidance
    st.session_state[_CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY] = (
        category.strip(),
        category_context[1],
    )
    st.session_state[_CATEGORY_TWEAKER_OUTCOME_KEY] = "twisted"


def _clear_category_tweaker_result() -> None:
    for key in (
        _CATEGORY_TWEAKER_FINAL_CATEGORY_CONTEXT_KEY,
        _CATEGORY_TWEAKER_GENERATOR_GUIDANCE_KEY,
        _CATEGORY_TWEAKER_RESPONSE_KEY,
        _CATEGORY_TWEAKER_OUTCOME_KEY,
        _CATEGORY_TWEAKER_ERROR_KEY,
    ):
        st.session_state.pop(key, None)
    st.session_state.pop(_CATEGORY_TWEAKER_SEND_PENDING_KEY, None)


def _render_type_answer_generator() -> None:
    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    _initialise_type_answer_model_context()
    with st.expander("Type of Answers Generator GPT", expanded=False):
        if category_context is None:
            st.caption(
                "The category prompt will be filled after categories are "
                "generated and sent to this GPT."
            )
        else:
            st.caption(
                f"Category: {category_context[0]}. "
                "This GPT has its own context, instructions, and model settings."
            )
        (
            model,
            max_output_tokens,
            reasoning_effort,
            verbosity,
            instructions,
            context_message,
            _,
        ) = render_openai_settings(
            key_prefix=_TYPE_ANSWER_SETTINGS_KEY_PREFIX,
            default_instructions="",
            default_context=st.session_state[
                _TYPE_ANSWER_DEFAULT_CONTEXT_KEY
            ],
            render_chat=lambda _: None,
            default_max_output_tokens=1200,
            context_instructions_stacked=True,
            on_model_context_change=_remember_type_answer_model_context,
            on_update_model_context=_update_type_answer_model_context_version,
        )
        _render_type_answer_model_context_update_status()
        ai = read_ai_settings(_TYPE_ANSWER_SETTINGS_KEY_PREFIX)
        settings = OpenAIChatSettings(
            model=model,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            verbosity=verbosity,
            prompt_cache_mode=ai.prompt_cache_mode,
            instructions=instructions,
            context_message=context_message,
            thinking_enabled=ai.thinking_enabled,
            history_turns=ai.history_turns,
        )
        render_free_chat(
            title="Type of Answers Generator GPT",
            key_prefix=_TYPE_ANSWER_GENERATOR_PREFIX,
            default_prompt=_type_answer_generation_prompt(
                category_context[0] if category_context is not None else None
            ),
            default_context="",
            default_instructions="",
            history_path=(
                PROJECT_DIR
                / ".data"
                / "vabanque_type_of_answers_generator_prompts.json"
            ),
            history_title="Type of Answers generator",
            settings=settings,
            show_title=False,
            show_send_button=False,
            show_messages=False,
            on_response=_store_generated_answer_type_pool,
            on_clear_conversation=_clear_drawn_answer_types,
        )

    st.button(
        "Generate types of answers by GPT",
        key="vabanque_engine_generate_types",
        type="primary",
        on_click=_request_type_answer_generation,
        disabled=category_context is None,
        help=(
            "Send the category prompt to the Type of Answers GPT and generate "
            "the answer-type groups."
        ),
    )
    generated_response = st.session_state.get(
        _TYPE_ANSWER_GENERATED_RESPONSE_KEY
    )
    if generated_response:
        st.markdown("**Generated types of answers**")
        st.code(generated_response, language="json")

    _render_conversation_token_summaries(_TYPE_ANSWER_GENERATOR_PREFIX)

    generated_groups = st.session_state.get(_DRAWN_ANSWER_TYPE_GROUPS_KEY)
    if generated_response and generated_groups:
        st.button(
            "Draw 5 types of answers",
            key="vabanque_engine_draw_types",
            type="primary",
            on_click=_draw_generated_answer_types,
        )

    _render_drawn_answer_types()

    if st.session_state.get(_DRAWN_ANSWER_TYPE_DRAWS_KEY):
        st.button(
            "Send types to Question Generator GPT",
            key="vabanque_engine_send_types_to_question_generators",
            type="primary",
            on_click=_send_drawn_types_to_question_generators,
        )

    _render_model_context_versions(
        history_path=TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH,
        expander_title="Type of Answers Generator Context Versions",
        history_key_prefix="vabanque_type_answer_model_context_version",
        restore_key_prefix=(
            "vabanque_restore_type_answer_model_context_version"
        ),
        restore_pending_key=_TYPE_ANSWER_CONTEXT_RESTORE_PENDING_KEY,
        context_name="Type of Answers generator",
    )


def _render_conversation_token_summaries(key_prefix: str) -> None:
    messages = st.session_state.get(
        f"{key_prefix}_messages",
        (),
    )
    if not isinstance(messages, (list, tuple)):
        return

    prompt_number = 0
    usage_records = []
    for message in messages:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "user":
            prompt_number += 1
        usage = message.get("usage")
        if isinstance(usage, dict):
            usage_records.append((prompt_number, usage))

    if not usage_records:
        return

    st.markdown("**Token usage by prompt**")
    for prompt_number, usage in usage_records:
        output_token_limit = usage.get("output_token_limit")
        if not isinstance(output_token_limit, int):
            continue
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")
        reasoning_tokens = usage.get("reasoning_tokens")
        st.caption(f"Prompt {prompt_number}")
        render_token_usage(
            input_tokens=(
                input_tokens if isinstance(input_tokens, int) else None
            ),
            output_tokens=(
                output_tokens if isinstance(output_tokens, int) else None
            ),
            output_token_limit=output_token_limit,
            reasoning_tokens=(
                reasoning_tokens
                if isinstance(reasoning_tokens, int)
                else None
            ),
            model=(
                usage.get("model")
                if isinstance(usage.get("model"), str)
                else None
            ),
            cached_input_tokens=usage.get("cached_input_tokens"),
            cache_write_tokens=usage.get("cache_write_tokens"),
        )


def _render_category_token_summary(
    usage_records: list[dict[str, object]] | None = None,
) -> None:
    if usage_records is None:
        usage_records = _collect_category_token_usage_records()

    if not usage_records:
        st.caption("Token usage unavailable: no usage data was recorded.")
        return

    def total_for(field: str) -> int | None:
        values = [usage.get(field) for usage in usage_records]
        if any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            for value in values
        ):
            return None
        return sum(values)

    input_tokens = total_for("input_tokens")
    output_tokens = total_for("output_tokens")
    reasoning_tokens = total_for("reasoning_tokens")
    total_tokens = (
        input_tokens + output_tokens
        if input_tokens is not None and output_tokens is not None
        else None
    )

    def display(value: int | None) -> str:
        return str(value) if value is not None else "unavailable"

    st.markdown("**Token usage for this category**")
    st.metric("Total tokens (input + output)", display(total_tokens))
    st.caption(
        f"Input: {display(input_tokens)} · "
        f"Output: {display(output_tokens)} · "
        f"Reasoning: {display(reasoning_tokens)} "
        f"(included in output) · "
        f"Usage entries: {len(usage_records)}"
    )
    render_token_cost_summary(usage_records)


def _collect_category_token_usage_records() -> list[dict[str, object]]:
    key_prefixes = (
        _CATEGORY_TWEAKER_PREFIX,
        _TYPE_ANSWER_GENERATOR_PREFIX,
        *(
            _question_key_prefix(question_number)
            for question_number in range(1, QUESTION_COUNT + 1)
        ),
    )
    usage_records: list[dict[str, object]] = []
    for key_prefix in key_prefixes:
        messages = st.session_state.get(f"{key_prefix}_messages", ())
        if not isinstance(messages, (list, tuple)):
            continue
        for message in messages:
            if not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if isinstance(usage, dict):
                usage_records.append(usage)
    return usage_records


def _render_drawn_answer_types() -> None:
    error = st.session_state.pop(_TYPE_ANSWER_GENERATOR_ERROR_KEY, None)
    if error:
        st.error(error)

    status = st.session_state.pop(_TYPE_ANSWER_ASSIGNMENT_STATUS_KEY, None)
    if status:
        st.success(status)

    draws = st.session_state.get(_DRAWN_ANSWER_TYPE_DRAWS_KEY)
    groups = st.session_state.get(_DRAWN_ANSWER_TYPE_GROUPS_KEY)
    if groups:
        st.markdown("**Generated answer-type groups**")
        for group in groups:
            st.caption(
                f"{group.name} · {group.probability:.1%}: "
                f"{', '.join(group.types)}"
            )
    if draws:
        st.markdown("**Types drawn for Question 1/5–5/5**")
        for index, (group_name, answer_type) in enumerate(draws, start=1):
            st.caption(
                f"Question {index}/5: {group_name} → {answer_type}"
            )


def _request_type_answer_generation() -> None:
    if _TYPE_ANSWER_CATEGORY_CONTEXT_KEY not in st.session_state:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            "Generate a category and send it to the Type of Answers GPT first."
        )
        return

    _clear_drawn_answer_types()
    st.session_state.pop(_TYPE_ANSWER_GENERATOR_ERROR_KEY, None)
    st.session_state[_TYPE_ANSWER_SEND_PENDING_KEY] = True


def _store_generated_answer_type_pool(content: str) -> None:
    st.session_state[_TYPE_ANSWER_GENERATED_RESPONSE_KEY] = content
    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    if category_context is None:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            "Generate a category and send it to the Type of Answers GPT first."
        )
        return
    try:
        groups = parse_answer_type_groups(content)
    except ValueError as error:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            f"Could not use the generated answer-type groups: {error}"
        )
        return

    st.session_state[_DRAWN_ANSWER_TYPE_GROUPS_KEY] = groups
    st.session_state.pop(_TYPE_ANSWER_GENERATOR_ERROR_KEY, None)


def _draw_generated_answer_types() -> None:
    groups = st.session_state.get(_DRAWN_ANSWER_TYPE_GROUPS_KEY)
    if not groups:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            "Generate a valid answer-type pool before drawing types."
        )
        return

    try:
        draws = draw_answer_types(groups, len(AGENT_MESSAGE_TEMPLATES))
    except ValueError as error:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            f"Could not draw answer types: {error}"
        )
        return

    st.session_state[_DRAWN_ANSWER_TYPE_DRAWS_KEY] = draws
    st.session_state[_DRAWN_ANSWER_TYPES_KEY] = tuple(
        answer_type for _, answer_type in draws
    )
    st.session_state.pop(_TYPE_ANSWER_GENERATOR_ERROR_KEY, None)


def _clear_drawn_answer_types() -> None:
    for key in (
        _TYPE_ANSWER_GENERATED_RESPONSE_KEY,
        _DRAWN_ANSWER_TYPES_KEY,
        _DRAWN_ANSWER_TYPE_GROUPS_KEY,
        _DRAWN_ANSWER_TYPE_DRAWS_KEY,
        _TYPE_ANSWER_ASSIGNMENT_STATUS_KEY,
        _TYPE_ANSWER_GENERATOR_ERROR_KEY,
    ):
        st.session_state.pop(key, None)


def _send_drawn_types_to_question_generators() -> None:
    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    groups = st.session_state.get(_DRAWN_ANSWER_TYPE_GROUPS_KEY)
    draws = st.session_state.get(_DRAWN_ANSWER_TYPE_DRAWS_KEY)
    answer_types = st.session_state.get(_DRAWN_ANSWER_TYPES_KEY)
    if category_context is None or not groups or not draws or not answer_types:
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            "Draw the five answer types before sending them to the question "
            "generators."
        )
        return
    if len(answer_types) != len(AGENT_MESSAGE_TEMPLATES):
        st.session_state[_TYPE_ANSWER_GENERATOR_ERROR_KEY] = (
            "The draw must contain exactly five answer types."
        )
        return

    if not _prepare_calibration_ladders(category_context[1]):
        return
    st.session_state[_PROVIDED_CATEGORY_KEY] = category_context[0]
    st.session_state[_PROVIDED_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state[_PROVIDED_ANSWER_TYPES_KEY] = answer_types
    st.session_state[_PROVIDED_ANSWER_TYPE_GROUPS_KEY] = groups
    st.session_state[_PROVIDED_ANSWER_TYPE_DRAWS_KEY] = draws
    for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
        draft_key = f"{_question_key_prefix(question_number)}_input_draft"
        st.session_state[draft_key] = _agent_message_for_question(
            question_number
        )
    st.session_state[_TYPE_ANSWER_ASSIGNMENT_STATUS_KEY] = (
        "Five answer types were sent to Questions 1/5–5/5."
    )


def _previous_questions_state_key(question_number: int) -> str:
    return f"vabanque_agent_{question_number}_previous_questions"


def _clear_question_agent_history(
    question_number: int,
    history_path: Path,
) -> None:
    clear_prompt_history(history_path)
    key_prefix = _question_key_prefix(question_number)
    st.session_state.pop(_previous_questions_state_key(question_number), None)
    st.session_state.pop(_QUESTION_GENERATOR_EXPANDED_KEY, None)
    st.session_state[f"{key_prefix}_reset_prompt_pending"] = True
    st.session_state.pop(f"{key_prefix}_error", None)


def _send_questions_to_next_bot(
    question_number: int,
) -> None:
    if question_number >= len(AGENT_MESSAGE_TEMPLATES):
        return

    messages = st.session_state.get(
        f"{_question_key_prefix(question_number)}_messages",
        (),
    )
    previous_questions = list(
        st.session_state.get(
            _previous_questions_state_key(question_number),
            (),
        )
    )
    new_question_count = 0
    for message in messages:
        if message.get("role") != "assistant":
            continue
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        previous_questions = _append_question_response(
            previous_questions,
            content,
        )
        new_question_count += 1

    if not new_question_count:
        return

    next_question_number = question_number + 1
    st.session_state[
        _previous_questions_state_key(next_question_number)
    ] = previous_questions
    next_key_prefix = _question_key_prefix(next_question_number)
    next_draft_key = f"{next_key_prefix}_input_draft"
    st.session_state[next_draft_key] = _agent_message_for_question(
        next_question_number
    )
    st.session_state[f"{next_key_prefix}_send_to_next_pending"] = True


def _append_question_response(
    previous_questions: list[object],
    content: str,
) -> list[object]:
    try:
        parsed_output = json.loads(content)
    except json.JSONDecodeError:
        parsed_output = content
    if isinstance(parsed_output, list):
        previous_questions.extend(parsed_output)
    else:
        previous_questions.append(parsed_output)
    return previous_questions


def _save_category_count() -> None:
    st.session_state[_COUNT_VALUE_KEY] = int(st.session_state[_COUNT_KEY])


def _initialise_controls(level1_domains: tuple[Domain, ...]) -> None:
    domain_ids = tuple(domain.domain_id for domain in level1_domains)
    default_weight_signature = tuple(
        (domain.domain_id, domain.waga) for domain in level1_domains
    )
    reset_defaults = (
        st.session_state.get(_CATEGORY_IDS_KEY) != domain_ids
        or st.session_state.get(_CATEGORY_DEFAULT_WEIGHTS_KEY)
        != default_weight_signature
        or _WEIGHTS_KEY not in st.session_state
    )
    if reset_defaults:
        st.session_state[_CATEGORY_IDS_KEY] = domain_ids
        st.session_state[_CATEGORY_DEFAULT_WEIGHTS_KEY] = (
            default_weight_signature
        )
        st.session_state[_WEIGHTS_KEY] = default_level1_weights(level1_domains)
        st.session_state[_LEVEL2_PROBABILITIES_KEY] = {
            domain_id: _DEFAULT_DESCEND_PROBABILITY for domain_id in domain_ids
        }
        st.session_state[_LEVEL3_PROBABILITIES_KEY] = {
            domain_id: _DEFAULT_DESCEND_PROBABILITY for domain_id in domain_ids
        }
        st.session_state[_COUNT_KEY] = min(1, len(domain_ids))
        st.session_state[_RESULTS_KEY] = ()

    if (
        st.session_state.get(_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY) != 1
    ):
        for level, probability_key in (
            (2, _LEVEL2_PROBABILITIES_KEY),
            (3, _LEVEL3_PROBABILITIES_KEY),
        ):
            probabilities = st.session_state.get(probability_key, {})
            if not isinstance(probabilities, dict):
                probabilities = {}
            for domain_id in domain_ids:
                probability = probabilities.get(
                    domain_id,
                    _DEFAULT_DESCEND_PROBABILITY,
                )
                if probability == _PREVIOUS_DESCEND_PROBABILITY_DEFAULT:
                    probability = _DEFAULT_DESCEND_PROBABILITY
                probabilities[domain_id] = probability
                for suffix in ("slider", "input"):
                    key = _control_key(domain_id, level, suffix)
                    if key not in st.session_state:
                        st.session_state[key] = probability
                    elif (
                        st.session_state[key]
                        == _PREVIOUS_DESCEND_PROBABILITY_DEFAULT
                    ):
                        st.session_state[key] = probability
            st.session_state[probability_key] = probabilities
        st.session_state[_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY] = 1

    if st.session_state.get(_COUNT_DEFAULT_VERSION_KEY) != 1:
        st.session_state[_COUNT_KEY] = min(1, len(domain_ids))
        st.session_state[_COUNT_DEFAULT_VERSION_KEY] = 1

    if _COUNT_VALUE_KEY not in st.session_state:
        st.session_state[_COUNT_VALUE_KEY] = int(
            st.session_state.get(_COUNT_KEY, 1)
        )
    if _COUNT_KEY not in st.session_state:
        st.session_state[_COUNT_KEY] = int(
            st.session_state[_COUNT_VALUE_KEY]
        )

    for level in (2, 3):
        direction_key = _bulk_adjustment_key(level, "direction")
        if direction_key not in st.session_state:
            st.session_state[direction_key] = "Add"
        for suffix in ("slider", "input"):
            key = _bulk_adjustment_key(level, suffix)
            if key not in st.session_state:
                st.session_state[key] = 0.0

    for domain_id in domain_ids:
        for level, value in (
            (1, st.session_state[_WEIGHTS_KEY][domain_id]),
            (
                2,
                st.session_state[_LEVEL2_PROBABILITIES_KEY][domain_id],
            ),
            (
                3,
                st.session_state[_LEVEL3_PROBABILITIES_KEY][domain_id],
            ),
        ):
            for suffix in ("slider", "input"):
                key = _control_key(domain_id, level, suffix)
                if reset_defaults or key not in st.session_state:
                    st.session_state[key] = value


def _initialise_question_type_controls(
    question_types: tuple[QuestionType, ...],
) -> None:
    type_ids = tuple(question_type.type_id for question_type in question_types)
    if st.session_state.get(_QUESTION_TYPE_IDS_KEY) != type_ids:
        st.session_state[_QUESTION_TYPE_IDS_KEY] = type_ids
        st.session_state[_QUESTION_TYPE_WEIGHTS_KEY] = (
            default_question_type_weights(question_types)
        )
        for type_id, weight in st.session_state[
            _QUESTION_TYPE_WEIGHTS_KEY
        ].items():
            st.session_state[_question_type_widget_key(type_id)] = weight * 100
        return

    for type_id, weight in st.session_state[
        _QUESTION_TYPE_WEIGHTS_KEY
    ].items():
        key = _question_type_widget_key(type_id)
        if key not in st.session_state:
            st.session_state[key] = weight * 100


def _render_question_type_weights(
    question_types: tuple[QuestionType, ...],
) -> None:
    families: dict[str, list[QuestionType]] = {}
    for question_type in question_types:
        families.setdefault(question_type.family_id, []).append(question_type)

    columns = st.columns(10, gap="small")
    for family_index, (family_id, items) in enumerate(families.items()):
        with columns[family_index % len(columns)]:
            st.markdown(
                f"**Family {family_id} "
                f"({items[0].family_weight_pct:.2f}%)**"
            )
            for question_type in items:
                widget_key = _question_type_widget_key(question_type.type_id)
                st.caption(
                    f"{question_type.type_id} · {question_type.type_name} "
                    f"({st.session_state[widget_key]:.2f}%)"
                )
                st.slider(
                    f"{question_type.type_id}: {question_type.type_name}",
                    min_value=0.0,
                    max_value=100.0,
                    step=0.01,
                    format="%.2f%%",
                    key=widget_key,
                    on_change=_on_question_type_weight_changed,
                    args=(question_type.type_id, widget_key),
                    help=question_type.mechanism_description,
                    label_visibility="collapsed",
                )


def _distribute_question_types_equally(type_ids: tuple[str, ...]) -> None:
    weights = initial_weights(type_ids)
    st.session_state[_QUESTION_TYPE_WEIGHTS_KEY] = weights
    for type_id, weight in weights.items():
        st.session_state[_question_type_widget_key(type_id)] = weight * 100


def _on_question_type_weight_changed(
    type_id: str,
    widget_key: str,
) -> None:
    weights = rebalance_weights(
        st.session_state[_QUESTION_TYPE_WEIGHTS_KEY],
        type_id,
        float(st.session_state[widget_key]) / 100,
    )
    st.session_state[_QUESTION_TYPE_WEIGHTS_KEY] = weights
    for changed_type_id, weight in weights.items():
        st.session_state[_question_type_widget_key(changed_type_id)] = weight * 100


def _question_type_widget_key(type_id: str) -> str:
    return f"vabanque_engine_question_type_{type_id}_weight"


def _render_probability_control(
    domain: Domain,
    level: int,
    *,
    disabled: bool = False,
) -> None:
    slider_key = _control_key(domain.domain_id, level, "slider")
    input_key = _control_key(domain.domain_id, level, "input")
    callback = _on_level1_weight_changed if level == 1 else _on_descend_probability_changed
    if level == 1:
        slider_callback_args = (domain.domain_id, slider_key)
        input_callback_args = (domain.domain_id, input_key)
    else:
        slider_callback_args = (domain.domain_id, level, slider_key)
        input_callback_args = (domain.domain_id, level, input_key)
    step = 0.000001 if level == 1 else 0.01
    number_format = "%.6f" if level == 1 else "%.2f"
    label = f"{domain.domain_name}, level {level}"
    slider_column, input_column = st.columns((3, 1))
    with slider_column:
        st.slider(
            label,
            min_value=0.0,
            max_value=1.0,
            step=step,
            format=number_format,
            key=slider_key,
            on_change=callback,
            args=slider_callback_args,
            disabled=disabled,
            label_visibility="collapsed",
        )
    with input_column:
        st.number_input(
            label,
            min_value=0.0,
            max_value=1.0,
            step=step,
            format=number_format,
            key=input_key,
            on_change=callback,
            args=input_callback_args,
            disabled=disabled,
            label_visibility="collapsed",
            help="Provide input from 0 to 1.",
        )


def _on_level1_weight_changed(
    domain_id: str,
    changed_widget_key: str,
) -> None:
    weights = rebalance_weights(
        st.session_state[_WEIGHTS_KEY],
        domain_id,
        float(st.session_state[changed_widget_key]),
    )
    st.session_state[_WEIGHTS_KEY] = weights
    for changed_domain_id, weight in weights.items():
        st.session_state[_control_key(changed_domain_id, 1, "slider")] = weight
        st.session_state[_control_key(changed_domain_id, 1, "input")] = weight


def _distribute_level1_equally(domain_ids: tuple[str, ...]) -> None:
    weights = initial_weights(domain_ids)
    st.session_state[_WEIGHTS_KEY] = weights
    for domain_id, weight in weights.items():
        st.session_state[_control_key(domain_id, 1, "slider")] = weight
        st.session_state[_control_key(domain_id, 1, "input")] = weight


def _on_descend_probability_changed(
    domain_id: str,
    level: int,
    changed_widget_key: str,
) -> None:
    state_key = (
        _LEVEL2_PROBABILITIES_KEY if level == 2 else _LEVEL3_PROBABILITIES_KEY
    )
    probabilities = st.session_state[state_key].copy()
    value = float(st.session_state[changed_widget_key])
    probabilities[domain_id] = value
    st.session_state[state_key] = probabilities
    paired_suffix = "input" if changed_widget_key.endswith("_slider") else "slider"
    paired_widget_key = _control_key(domain_id, level, paired_suffix)
    st.session_state[paired_widget_key] = value


def _render_bulk_adjustment(level: int) -> None:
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
        key=f"vabanque_engine_apply_level{level}_adjustment",
        on_click=_apply_bulk_probability_adjustment,
        args=(level,),
    )


def _on_bulk_adjustment_amount_changed(
    changed_widget_key: str,
    paired_widget_key: str,
) -> None:
    st.session_state[paired_widget_key] = st.session_state[changed_widget_key]


def _bulk_adjustment_key(level: int, control: str) -> str:
    return f"vabanque_engine_level{level}_bulk_{control}"


def _apply_bulk_probability_adjustment(level: int) -> None:
    if level == 2:
        state_key = _LEVEL2_PROBABILITIES_KEY
    else:
        state_key = _LEVEL3_PROBABILITIES_KEY

    slider_key = _bulk_adjustment_key(level, "slider")
    input_key = _bulk_adjustment_key(level, "input")
    direction_key = _bulk_adjustment_key(level, "direction")
    amount = float(st.session_state[slider_key])
    adjustment = amount if st.session_state[direction_key] == "Add" else -amount
    probabilities = {}
    for domain_id, probability in st.session_state[state_key].items():
        adjusted_probability = min(1.0, max(0.0, probability + adjustment))
        probabilities[domain_id] = adjusted_probability
        st.session_state[_control_key(domain_id, level, "slider")] = (
            adjusted_probability
        )
        st.session_state[_control_key(domain_id, level, "input")] = (
            adjusted_probability
        )
    st.session_state[state_key] = probabilities
    st.session_state[slider_key] = 0.0
    st.session_state[input_key] = 0.0


def _control_key(domain_id: str, level: int, suffix: str) -> str:
    return f"vabanque_engine_level{level}_{domain_id}_{suffix}"


def _render_generated_categories(
    categories: tuple[GeneratedCategory, ...],
) -> None:
    st.subheader("Generated category draw")
    for index, category in enumerate(categories, start=1):
        category_name = category.path[-1].domain_name
        st.write(f"{index}. {category_name}")

    if len(categories) > 1:
        selected_index = st.selectbox(
            "Category to send to Category Tweaker",
            options=tuple(range(len(categories))),
            format_func=lambda index: (
                f"{index + 1}. "
                f"{categories[index].path[-1].domain_name}"
            ),
            key=_CATEGORY_TO_PROVIDE_KEY,
        )
    else:
        selected_index = 0

    selected_category = categories[selected_index]
    category_context = (
        selected_category.path[-1].domain_name,
        selected_category.level1.domain_name,
    )
    send_column, status_column = st.columns(2)
    with send_column:
        st.button(
            "Send category to twister",
            key="vabanque_engine_send_category_to_twister",
            type="primary",
            on_click=_send_category_to_category_tweaker,
            args=(category_context,),
        )
    with status_column:
        if st.session_state.get(_CATEGORY_TO_TWISTER_SENT_KEY):
            st.success("Sent successfully.")
