from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from features.free_chat.ui import (
    OpenAIChatSettings,
    render as render_free_chat,
)
from features.vabanque_engine.data import Domain, children_by_parent
from features.vabanque_engine.generation import random_level1_weights
from features.vabanque_engine.question_flow import (
    QUESTION_COUNT,
    parse_generated_question,
)
from features.vabanque_engine.saved_categories import save_category
from features.vabanque_engine.forbidden_categories_ui import (
    render_forbidden_categories,
)
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerTypeGroup,
    draw_answer_types,
    parse_generated_answer_type_pool,
    serialize_answer_type_groups,
)
from features.vabanque_engine_v2 import question_generator_ui
from features.vabanque_engine_v2 import custom_category_ui
from features.vabanque_engine_v2 import round_generation_ui
from features.vabanque_engine_v2.automatic_population import (
    AutomaticPopulationResult,
    run_automatic_population,
)
from features.vabanque_engine.context_history import (
    ModelContextVersion,
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.generation import (
    GeneratedCategory,
    default_level1_weights,
    generate_categories,
    initial_weights,
    rebalance_weights,
)
from features.vabanque_engine_v2.data import (
    AnswerTypePromptContext,
    load_answer_type_prompt_context,
    load_domains,
)
from features.vabanque_engine_v2.config import (
    DEFAULT_PREVIOUS_QUESTIONS_MODE,
    QUESTION_REPETITIONS_PER_AGENT,
    TYPE_DATABASE_PATH,
    TYPE_ANSWER_GENERATION_LOG_PATH,
    TYPE_ANSWER_PROMPT_HISTORY_PATH,
)
from features.vabanque_engine_v2.type_generation_log import (
    append_type_generation_log,
)
from features.vabanque_engine_v2.question_generator_ui import (
    clear_generator_state,
    initialize_max_output_token_defaults,
    queue_types_for_question_generator,
    render as render_question_generator,
    render_forbidden_answer_step,
)
from features.vabanque_engine_v2.question_flow import (
    QuestionFlow as V2QuestionFlow,
    build_question_graph_dot as build_v2_question_graph_dot,
)
from features.vabanque_engine_v2.types_database import (
    load_type_database_entry,
    save_type_database_entry,
)
from services.ai import AI_API_ERRORS, require_api_key
from shared.config import PROJECT_DIR
from shared.openai_ui import (
    read_ai_settings,
    render_openai_settings,
    render_token_cost_summary,
    render_token_usage,
)


_CATEGORY_IDS_KEY = "vabanque_engine_v2_level1_ids"
_CATEGORY_DEFAULT_WEIGHTS_KEY = (
    "vabanque_engine_v2_level1_default_weights"
)
_WEIGHTS_KEY = "vabanque_engine_v2_level1_weights"
_LEVEL2_PROBABILITIES_KEY = "vabanque_engine_v2_level2_probabilities"
_LEVEL3_PROBABILITIES_KEY = "vabanque_engine_v2_level3_probabilities"
_COUNT_KEY = "vabanque_engine_v2_category_count"
_COUNT_VALUE_KEY = "vabanque_engine_v2_category_count_value"
_COUNT_DEFAULT_VERSION_KEY = "vabanque_engine_v2_category_count_default_version"
_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY = (
    "vabanque_engine_v2_descend_probability_default_version"
)
_RESULTS_KEY = "vabanque_engine_v2_generated_categories"
_PHASE1_EXPANDED_KEY = "vabanque_engine_v2_phase1_expanded"
_PREVIOUS_DESCEND_PROBABILITY_DEFAULT = 0.5
_DEFAULT_DESCEND_PROBABILITY = 1.0
_TYPE_ANSWER_SETTINGS_KEY_PREFIX = (
    "vabanque_engine_v2_type_answer_generator"
)
_TYPE_ANSWER_KEY_PREFIX = "vabanque_engine_v2_type_answer_gpt"
_TYPE_ANSWER_CATEGORY_CONTEXT_KEY = (
    "vabanque_engine_v2_type_answer_category_context"
)
_TYPE_ANSWER_MAIN_CATEGORY_ID_KEY = (
    "vabanque_engine_v2_type_answer_main_category_id"
)
_TYPE_ANSWER_GENERATED_RESPONSE_KEY = (
    "vabanque_engine_v2_type_answer_generated_response"
)
_TYPE_ANSWER_LEGACY_RESPONSE_KEY = (
    "vabanque_engine_v2_type_answer_legacy_response"
)
_TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY = (
    "vabanque_engine_v2_type_answer_generation_in_progress"
)
_TYPE_ANSWER_EXPANDED_KEY = "vabanque_engine_v2_type_answer_expanded"
_TYPE_ANSWER_GROUPS_KEY = "vabanque_engine_v2_type_answer_groups"
_TYPE_ANSWER_DRAWS_KEY = "vabanque_engine_v2_type_answer_draws"
_TYPE_ANSWER_ERROR_KEY = "vabanque_engine_v2_type_answer_error"
_TYPE_ANSWER_LOG_ERROR_KEY = (
    "vabanque_engine_v2_type_answer_log_error"
)
_TYPE_ANSWER_SENT_STATUS_KEY = (
    "vabanque_engine_v2_type_answer_sent_status"
)
_CATEGORY_INITIAL_TOKEN_USAGE_KEY = (
    "vabanque_engine_v2_category_initial_token_usage"
)
_TYPE_ANSWER_GENERATION_ATTEMPTS_KEY = (
    "vabanque_engine_v2_type_answer_generation_attempts"
)
_TYPE_ANSWER_STATUS_KEY = (
    "vabanque_engine_v2_type_answer_status"
)
_TYPE_ANSWER_CONTEXT_VALUE_KEY = (
    "vabanque_engine_v2_type_answer_context_value"
)
_TYPE_ANSWER_CONTEXT_INITIALIZED_KEY = (
    "vabanque_engine_v2_type_answer_context_initialized"
)
_TYPE_ANSWER_DEFAULT_CONTEXT_KEY = (
    "vabanque_engine_v2_type_answer_default_context"
)
_TYPE_ANSWER_HISTORY_RESTORE_PENDING_KEY = (
    "vabanque_engine_v2_type_answer_history_restore_pending"
)
_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY = (
    "vabanque_engine_v2_type_answer_context_history_error"
)
_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY = (
    "vabanque_engine_v2_type_answer_context_update_status"
)
_TYPE_ANSWER_PROMPT_TEMPLATE = (
    "Kategoria: {{category_name}}\n"
    "Hierarchia: {{domain_path}}\n"
    "Poziom 1: {{level1_hierarchy}}\n"
    "Wylosowany poziom: {{hierarchy_level}}\n"
    "Ocena kategorii: {{ocena}}\n"
    "Rozkład klas odpowiedzi: {{rozklad}}"
)
_TYPE_ANSWER_CONTEXT_PATH = PROJECT_DIR.parent / "prompt_b.txt"
_TYPE_ANSWER_CONTEXT_HISTORY_PATH = Path(__file__).with_name(
    "type_answer_model_context_versions.json"
)
_TYPE_ANSWER_PROMPT_HISTORY_PATH = TYPE_ANSWER_PROMPT_HISTORY_PATH
_TYPE_DATABASE_PATH = TYPE_DATABASE_PATH
_AUTOMATIC_LEVEL1_MODE_KEY = (
    "vabanque_engine_v2_automatic_population_level1_mode"
)
_AUTOMATIC_LEVEL2_PROBABILITY_KEY = (
    "vabanque_engine_v2_automatic_population_level2_probability"
)
_AUTOMATIC_LEVEL3_PROBABILITY_KEY = (
    "vabanque_engine_v2_automatic_population_level3_probability"
)
_AUTOMATIC_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY = (
    "vabanque_engine_v2_automatic_descend_probability_default_version"
)
_AUTOMATIC_REASONING_EFFORT_KEY = (
    "vabanque_engine_v2_automatic_population_reasoning_effort"
)
_AUTOMATIC_STATUS_KEY = "vabanque_engine_v2_automatic_population_status"
_AUTOMATIC_ERROR_KEY = "vabanque_engine_v2_automatic_population_error"
_AUTOMATIC_STEP_KEY = "vabanque_engine_v2_automatic_population_step"
_AUTOMATIC_GRAPH_KEY = "vabanque_engine_v2_automatic_population_graph"
_AUTOMATIC_FORBIDDEN_CATEGORIES_KEY = (
    "vabanque_engine_v2_automatic_population_forbidden_categories"
)
_AUTOMATIC_USAGE_KEY = "vabanque_engine_v2_automatic_population_usage"
_AUTOMATIC_DURATION_KEY = "vabanque_engine_v2_automatic_population_duration"
_AUTOMATIC_WARNINGS_KEY = "vabanque_engine_v2_automatic_population_warnings"
_AUTOMATIC_TRANSIENT_KEYS = (
    _AUTOMATIC_STATUS_KEY,
    _AUTOMATIC_ERROR_KEY,
    _AUTOMATIC_STEP_KEY,
    _AUTOMATIC_GRAPH_KEY,
    _AUTOMATIC_FORBIDDEN_CATEGORIES_KEY,
    _AUTOMATIC_USAGE_KEY,
    _AUTOMATIC_DURATION_KEY,
    _AUTOMATIC_WARNINGS_KEY,
)
_BATCH_SELECTION_KEY = "vabanque_engine_v2_batch_level1_selection"
_BATCH_LEVEL2_PROBABILITY_KEY_PREFIX = (
    "vabanque_engine_v2_batch_level2_probability"
)
_BATCH_LEVEL3_PROBABILITY_KEY_PREFIX = (
    "vabanque_engine_v2_batch_level3_probability"
)
_BATCH_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY = (
    "vabanque_engine_v2_batch_descend_probability_default_version"
)
_BATCH_REASONING_EFFORT_KEY = (
    "vabanque_engine_v2_batch_reasoning_effort"
)
_BATCH_RESULTS_KEY = "vabanque_engine_v2_batch_results"
_BATCH_FAILURES_KEY = "vabanque_engine_v2_batch_failures"
_BATCH_ERROR_KEY = "vabanque_engine_v2_batch_error"
_BATCH_STEP_KEY = "vabanque_engine_v2_batch_step"
_REASONING_EFFORT_OPTIONS = ("low", "medium", "high")
_QUESTION_FLOW_GRAPH_KEY = "vabanque_engine_v2_question_flow_graph"
_QUESTION_FLOW_ERROR_KEY = "vabanque_engine_v2_question_flow_error"
_CATEGORY_SAVE_STATUS_KEY = "vabanque_engine_v2_category_save_status"
_CATEGORY_SAVE_ERROR_KEY = "vabanque_engine_v2_category_save_error"


def render() -> None:
    st.title("Vabanque Engine v2")
    st.caption(
        "Set level-1 draw weights and the chance to continue to levels 2 and 3. "
        "Child categories are selected with equal probability."
    )
    try:
        domains = load_domains()
    except (FileNotFoundError, OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load Vabanque Engine v2 categories: {error}")
        return

    level1_domains = tuple(
        domain for domain in domains if domain.hierarchy_level == 1
    )
    if not level1_domains:
        st.error("The V2 category database has no level-1 categories.")
        return

    children = children_by_parent(domains)
    _initialise_controls(level1_domains)
    weights = st.session_state[_WEIGHTS_KEY]
    max_count = sum(weight > 0 for weight in weights.values())
    st.session_state[_COUNT_KEY] = min(
        max(1, int(st.session_state[_COUNT_KEY])),
        max_count,
    )
    st.session_state[_COUNT_VALUE_KEY] = st.session_state[_COUNT_KEY]

    with st.expander(
        "Phase 1 Generation",
        expanded=bool(st.session_state.get(_PHASE1_EXPANDED_KEY, False)),
    ):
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
                key="vabanque_engine_v2_distribute_level1_equally",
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
        if st.button(
            "Generate categories",
            key="vabanque_engine_v2_generate_categories",
            type="primary",
            on_click=_prepare_phase1_generation,
        ):
            st.session_state[_RESULTS_KEY] = generate_categories(
                domains,
                weights,
                st.session_state[_LEVEL2_PROBABILITIES_KEY],
                st.session_state[_LEVEL3_PROBABILITIES_KEY],
                int(st.session_state[_COUNT_KEY]),
            )

        _render_generated_categories(
            st.session_state.get(_RESULTS_KEY, ())
        )

    sent_category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    if not isinstance(sent_category_context, AnswerTypePromptContext):
        sent_category_context = None
    sent_status = st.session_state.get(_TYPE_ANSWER_SENT_STATUS_KEY)
    if not isinstance(sent_status, str):
        sent_status = None

    custom_category_ui.render(
        domains,
        on_new_category=_reset_for_custom_category_generation,
        sent_category_context=sent_category_context,
        sent_status=sent_status,
        on_send_to_type_answer=(
            _send_custom_category_to_type_answer_generator
        ),
    )

    _render_type_answer_generator()
    render_forbidden_answer_step()
    render_question_generator()
    if not (
        st.session_state.get(_AUTOMATIC_STATUS_KEY)
        or st.session_state.get(_AUTOMATIC_ERROR_KEY)
    ):
        _render_question_flow_controls(domains)
    _render_automatic_population(domains, level1_domains)
    _render_batch_population(domains, level1_domains)
    round_generation_ui.render(
        domains,
        level1_domains,
        type_settings_for_reasoning=_automatic_type_settings,
        question_settings_for_reasoning=_automatic_question_settings,
        render_usage_summary=_render_token_usage_summary,
    )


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
        st.session_state[_COUNT_KEY] = int(st.session_state[_COUNT_VALUE_KEY])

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
            (2, st.session_state[_LEVEL2_PROBABILITIES_KEY][domain_id]),
            (3, st.session_state[_LEVEL3_PROBABILITIES_KEY][domain_id]),
        ):
            for suffix in ("slider", "input"):
                key = _control_key(domain_id, level, suffix)
                if reset_defaults or key not in st.session_state:
                    st.session_state[key] = value


def _render_probability_control(
    domain: Domain,
    level: int,
    *,
    disabled: bool = False,
) -> None:
    slider_key = _control_key(domain.domain_id, level, "slider")
    input_key = _control_key(domain.domain_id, level, "input")
    callback = (
        _on_level1_weight_changed
        if level == 1
        else _on_descend_probability_changed
    )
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
    st.session_state[
        _control_key(domain_id, level, paired_suffix)
    ] = value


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
        key=f"vabanque_engine_v2_apply_level{level}_adjustment",
        on_click=_apply_bulk_probability_adjustment,
        args=(level,),
    )


def _on_bulk_adjustment_amount_changed(
    changed_widget_key: str,
    paired_widget_key: str,
) -> None:
    st.session_state[paired_widget_key] = st.session_state[changed_widget_key]


def _apply_bulk_probability_adjustment(level: int) -> None:
    state_key = (
        _LEVEL2_PROBABILITIES_KEY if level == 2 else _LEVEL3_PROBABILITIES_KEY
    )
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


def _render_generated_categories(
    categories: tuple[GeneratedCategory, ...],
) -> None:
    if not categories:
        return
    st.subheader("Generated category draw")
    for index, category in enumerate(categories, start=1):
        path = " > ".join(domain.domain_name for domain in category.path)
        st.write(f"{index}. {path}")

    selected_category_index = 0
    if len(categories) > 1:
        category_options = tuple(
            " > ".join(domain.domain_name for domain in category.path)
            for category in categories
        )
        selection_key = "vabanque_engine_v2_type_answer_category_selection"
        selected_index = st.session_state.get(selection_key, 0)
        if not isinstance(selected_index, int) or not (
            0 <= selected_index < len(categories)
        ):
            st.session_state[selection_key] = 0
        selected_category_index = st.selectbox(
            "Category to send to Type of Answers Generator GPT",
            options=range(len(categories)),
            format_func=lambda index: category_options[index],
            key=selection_key,
        )

    selected_category = categories[selected_category_index]
    try:
        prompt_context = load_answer_type_prompt_context(
            selected_category.path[-1].domain_id
        )
    except (FileNotFoundError, OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not prepare the Type of Answers prompt: {error}")
        return

    st.button(
        "Send Category to Type of Answers Generator GPT and "
        "Forbidden Questions",
        key="vabanque_engine_v2_send_category_to_type_answer_generator",
        type="primary",
        on_click=_send_phase1_category_to_type_answer_generator,
        args=(
            prompt_context,
            selected_category.path[0].domain_id,
        ),
    )
    if (
        st.session_state.get(_TYPE_ANSWER_CATEGORY_CONTEXT_KEY)
        == prompt_context
    ):
        sent_status = st.session_state.get(_TYPE_ANSWER_SENT_STATUS_KEY)
        if isinstance(sent_status, str):
            st.success(sent_status)


def _send_phase1_category_to_type_answer_generator(
    prompt_context: AnswerTypePromptContext,
    main_category_id: str,
) -> None:
    st.session_state[_PHASE1_EXPANDED_KEY] = True
    _send_category_to_type_answer_generator(
        prompt_context,
        main_category_id,
    )


def _send_custom_category_to_type_answer_generator(
    prompt_context: AnswerTypePromptContext,
    main_category_id: str,
) -> None:
    _send_category_to_type_answer_generator(
        prompt_context,
        main_category_id,
        initial_token_usage=(
            custom_category_ui.collect_token_usage_records()
        ),
    )


def _send_category_to_type_answer_generator(
    prompt_context: AnswerTypePromptContext,
    main_category_id: str,
    *,
    initial_token_usage: tuple[dict[str, object], ...] = (),
) -> None:
    _reset_type_answer_stage()
    clear_generator_state(clear_similarity=False)
    _clear_question_flow_results()
    _clear_automatic_population_results()
    question_generator_ui.set_similarity_category_path(
        prompt_context.domain_path,
        force_reload=True,
    )
    st.session_state[_CATEGORY_INITIAL_TOKEN_USAGE_KEY] = tuple(
        initial_token_usage
    )
    st.session_state[_TYPE_ANSWER_CATEGORY_CONTEXT_KEY] = prompt_context
    st.session_state[_TYPE_ANSWER_MAIN_CATEGORY_ID_KEY] = main_category_id
    st.session_state[f"{_TYPE_ANSWER_KEY_PREFIX}_input_draft"] = (
        _type_answer_generation_prompt(prompt_context)
    )
    try:
        entry = load_type_database_entry(
            prompt_context.domain_id,
            _TYPE_DATABASE_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            f"Could not load saved answer types: {error}"
        )
        return
    if entry is not None:
        st.session_state[_TYPE_ANSWER_GROUPS_KEY] = entry.groups
        st.session_state[_TYPE_ANSWER_GENERATED_RESPONSE_KEY] = (
            serialize_answer_type_groups(
                entry.groups,
                category_brief=entry.category_brief,
                avoid=entry.avoid,
            )
        )
        st.session_state[_TYPE_ANSWER_LEGACY_RESPONSE_KEY] = (
            not entry.category_brief
            or not entry.avoid
            or any(
                not answer_type.answer_shape
                for group in entry.groups
                for answer_type in group.types
            )
        )
    st.session_state[_TYPE_ANSWER_SENT_STATUS_KEY] = (
        "Category was successfully sent to the Type of Answers Generator GPT: "
        f"{prompt_context.domain_path}."
    )


def _type_answer_generation_prompt(
    prompt_context: AnswerTypePromptContext | None,
) -> str:
    values = {
        "category_name": (
            prompt_context.category_name
            if prompt_context is not None
            else "{{category_name}}"
        ),
        "domain_path": (
            prompt_context.domain_path if prompt_context is not None
            else "{{domain_path}}"
        ),
        "level1_hierarchy": (
            prompt_context.level1_hierarchy
            if prompt_context is not None
            else "{{level1_hierarchy}}"
        ),
        "hierarchy_level": (
            str(prompt_context.hierarchy_level)
            if prompt_context is not None
            else "{{hierarchy_level}}"
        ),
        "ocena": (
            prompt_context.ocena if prompt_context is not None else "{{ocena}}"
        ),
        "rozklad": (
            prompt_context.rozklad
            if prompt_context is not None
            else "{{rozklad}}"
        ),
    }
    prompt = _TYPE_ANSWER_PROMPT_TEMPLATE
    for key, value in values.items():
        prompt = prompt.replace("{{" + key + "}}", value)
    return prompt


def _reset_type_answer_stage() -> None:
    for key in (
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY,
        _TYPE_ANSWER_MAIN_CATEGORY_ID_KEY,
        _TYPE_ANSWER_GENERATED_RESPONSE_KEY,
        _TYPE_ANSWER_LEGACY_RESPONSE_KEY,
        _TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY,
        _TYPE_ANSWER_GROUPS_KEY,
        _TYPE_ANSWER_DRAWS_KEY,
        _TYPE_ANSWER_ERROR_KEY,
        _TYPE_ANSWER_LOG_ERROR_KEY,
        _TYPE_ANSWER_SENT_STATUS_KEY,
        _CATEGORY_INITIAL_TOKEN_USAGE_KEY,
        _TYPE_ANSWER_GENERATION_ATTEMPTS_KEY,
        _TYPE_ANSWER_STATUS_KEY,
        _TYPE_ANSWER_EXPANDED_KEY,
        f"{_TYPE_ANSWER_KEY_PREFIX}_input_draft",
        f"{_TYPE_ANSWER_KEY_PREFIX}_send_message_pending",
        f"{_TYPE_ANSWER_KEY_PREFIX}_reset_prompt_pending",
    ):
        st.session_state.pop(key, None)
    st.session_state[f"{_TYPE_ANSWER_KEY_PREFIX}_messages"] = []


def _clear_question_flow_results() -> None:
    for key in (
        _QUESTION_FLOW_GRAPH_KEY,
        _QUESTION_FLOW_ERROR_KEY,
        _CATEGORY_SAVE_STATUS_KEY,
        _CATEGORY_SAVE_ERROR_KEY,
    ):
        st.session_state.pop(key, None)


def _clear_automatic_population_results() -> None:
    for key in _AUTOMATIC_TRANSIENT_KEYS:
        st.session_state.pop(key, None)


def _collect_category_token_usage_records() -> tuple[dict[str, object], ...]:
    usage_records: list[dict[str, object]] = []
    initial_usage = st.session_state.get(
        _CATEGORY_INITIAL_TOKEN_USAGE_KEY,
        (),
    )
    if isinstance(initial_usage, (list, tuple)):
        usage_records.extend(
            usage
            for usage in initial_usage
            if isinstance(usage, dict)
        )

    messages = st.session_state.get(
        f"{_TYPE_ANSWER_KEY_PREFIX}_messages",
        (),
    )
    if isinstance(messages, (list, tuple)):
        usage_records.extend(
            message["usage"]
            for message in messages
            if isinstance(message, dict)
            and isinstance(message.get("usage"), dict)
        )
    usage_records.extend(
        question_generator_ui.collect_token_usage_records()
    )
    return tuple(usage_records)


def _reset_new_category_flow() -> None:
    _reset_type_answer_stage()
    clear_generator_state()
    _clear_question_flow_results()
    _clear_automatic_population_results()
    st.session_state["vabanque_engine_v2_type_answer_category_selection"] = 0


def _prepare_phase1_generation() -> None:
    _reset_new_category_flow()
    st.session_state.pop(_RESULTS_KEY, None)
    st.session_state[_PHASE1_EXPANDED_KEY] = True


def _reset_for_custom_category_generation() -> None:
    _reset_new_category_flow()
    st.session_state.pop(_RESULTS_KEY, None)


def _clear_v2_generator() -> None:
    st.session_state.pop(_RESULTS_KEY, None)
    st.session_state.pop(
        "vabanque_engine_v2_type_answer_category_selection",
        None,
    )
    _reset_type_answer_stage()
    clear_generator_state()
    _clear_question_flow_results()
    _clear_automatic_population_results()
    _clear_batch_population_results()


def _render_question_flow_controls(
    domains: tuple[Domain, ...],
) -> None:
    last_agent_messages = st.session_state.get(
        f"{question_generator_ui._agent_key_prefix(QUESTION_COUNT)}_messages",
        (),
    )
    last_agent_completed = int(
        st.session_state.get(
            question_generator_ui._REPETITIONS_COMPLETED_KEY_PREFIX
            + f"_{QUESTION_COUNT}",
            0,
        )
    ) >= QUESTION_REPETITIONS_PER_AGENT
    latest_message = (
        last_agent_messages[-1]
        if isinstance(last_agent_messages, (list, tuple))
        and last_agent_messages
        else None
    )
    has_last_agent_response = (
        isinstance(latest_message, dict)
        and latest_message.get("role") == "assistant"
        and isinstance(latest_message.get("content"), str)
        and bool(latest_message["content"].strip())
    )
    if last_agent_completed and has_last_agent_response:
        if st.button(
            "Save Category",
            key="vabanque_engine_v2_save_category",
            type="primary",
        ):
            try:
                flow = _current_question_flow(domains)
                record_id = save_category(
                    flow.category_name,
                    flow.level_1_hierarchy,
                    flow.questions,
                    token_usage=_collect_category_token_usage_records(),
                    forbidden_categories=(
                        question_generator_ui.collect_forbidden_categories()
                    ),
                )
            except (OSError, sqlite3.Error, ValueError) as error:
                st.session_state[_CATEGORY_SAVE_ERROR_KEY] = str(error)
            else:
                st.session_state[_CATEGORY_SAVE_STATUS_KEY] = (
                    f"Category saved to the shared inventory as record "
                    f"{record_id}."
                )
                st.session_state.pop(_CATEGORY_SAVE_ERROR_KEY, None)

    save_error = st.session_state.get(_CATEGORY_SAVE_ERROR_KEY)
    if save_error:
        st.error(f"Could not save category: {save_error}")
    save_status = st.session_state.get(_CATEGORY_SAVE_STATUS_KEY)
    if save_status:
        st.success(save_status)

    with st.expander(
        "Question graph",
        expanded=bool(st.session_state.get(_QUESTION_FLOW_GRAPH_KEY)),
    ):
        if st.button(
            "Generate question flow",
            key="vabanque_engine_v2_generate_question_flow",
            type="primary",
        ):
            try:
                graph = build_v2_question_graph_dot(
                    _current_question_flow(domains)
                )
            except ValueError as error:
                st.session_state.pop(_QUESTION_FLOW_GRAPH_KEY, None)
                st.session_state[_QUESTION_FLOW_ERROR_KEY] = str(error)
            else:
                st.session_state[_QUESTION_FLOW_GRAPH_KEY] = graph
                st.session_state.pop(_QUESTION_FLOW_ERROR_KEY, None)

        graph_error = st.session_state.get(_QUESTION_FLOW_ERROR_KEY)
        if graph_error:
            st.error(f"Could not generate question flow: {graph_error}")
        graph = st.session_state.get(_QUESTION_FLOW_GRAPH_KEY)
        if graph:
            st.graphviz_chart(graph, width="stretch")
            _render_question_token_summary()


def _current_question_flow(
    domains: tuple[Domain, ...],
) -> V2QuestionFlow:
    context = st.session_state.get(
        question_generator_ui._CATEGORY_CONTEXT_KEY
    )
    main_category_id = st.session_state.get(
        question_generator_ui._MAIN_CATEGORY_ID_KEY
    )
    groups = st.session_state.get(question_generator_ui._TYPE_GROUPS_KEY)
    draws = st.session_state.get(question_generator_ui._TYPE_DRAWS_KEY)
    if (
        not isinstance(context, AnswerTypePromptContext)
        or not isinstance(main_category_id, str)
        or not isinstance(groups, (tuple, list))
        or not groups
        or any(
            not isinstance(group, GeneratedAnswerTypeGroup)
            for group in groups
        )
        or not isinstance(draws, (tuple, list))
        or len(draws) != QUESTION_COUNT
        or any(not isinstance(draw, DrawnAnswerType) for draw in draws)
    ):
        raise ValueError(
            "Send five valid answer types to the question agents first."
        )

    main_category = next(
        (
            domain
            for domain in domains
            if domain.domain_id == main_category_id
            and domain.hierarchy_level == 1
        ),
        None,
    )
    if main_category is None:
        raise ValueError(
            "The level-1 hierarchy for this category is unavailable."
        )

    questions = []
    for question_number in range(1, QUESTION_COUNT + 1):
        completed = int(
            st.session_state.get(
                question_generator_ui._REPETITIONS_COMPLETED_KEY_PREFIX
                + f"_{question_number}",
                0,
            )
        )
        if completed < QUESTION_REPETITIONS_PER_AGENT:
            raise ValueError(
                f"Question {question_number}/5 has not finished generating."
            )
        response = _latest_question_agent_response(question_number)
        if response is None:
            raise ValueError(
                f"Question {question_number}/5 has no GPT response yet."
            )
        questions.append(
            parse_generated_question(response, question_number)
        )

    return V2QuestionFlow(
        category=context.domain_path,
        level_1_hierarchy=main_category.domain_name,
        answer_type_groups=tuple(groups),
        draws=tuple(draws),
        questions=tuple(questions),
    )


def _latest_question_agent_response(
    question_number: int,
) -> str | None:
    messages = st.session_state.get(
        f"{question_generator_ui._agent_key_prefix(question_number)}_messages",
        (),
    )
    if (
        not isinstance(messages, (list, tuple))
        or not messages
        or not isinstance(messages[-1], dict)
        or messages[-1].get("role") != "assistant"
    ):
        return None
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content
    return None


def _render_question_token_summary() -> None:
    prefixes = (
        _TYPE_ANSWER_KEY_PREFIX,
        *(
            question_generator_ui._agent_key_prefix(question_number)
            for question_number in range(1, QUESTION_COUNT + 1)
        ),
    )
    usage_records: list[dict[str, object]] = []
    for prefix in prefixes:
        messages = st.session_state.get(f"{prefix}_messages", ())
        if not isinstance(messages, (list, tuple)):
            continue
        usage_records.extend(
            message["usage"]
            for message in messages
            if isinstance(message, dict)
            and isinstance(message.get("usage"), dict)
        )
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
        f"Reasoning: {display(reasoning_tokens)} (included in output) · "
        f"Usage entries: {len(usage_records)}"
    )
    render_token_cost_summary(usage_records)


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
            _AUTOMATIC_LEVEL2_PROBABILITY_KEY,
            _AUTOMATIC_LEVEL3_PROBABILITY_KEY,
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
            st.session_state.get(_AUTOMATIC_STATUS_KEY)
            or st.session_state.get(_AUTOMATIC_ERROR_KEY)
        ),
    ):
        st.selectbox(
            "Level 1 category weighting",
            options=tuple(labels),
            format_func=labels.__getitem__,
            key=_AUTOMATIC_LEVEL1_MODE_KEY,
        )
        st.selectbox(
            "Model reasoning level",
            options=_REASONING_EFFORT_OPTIONS,
            index=0,
            key=_AUTOMATIC_REASONING_EFFORT_KEY,
        )
        st.slider(
            "Level 2 descent probability",
            min_value=0.0,
            max_value=1.0,
            value=_DEFAULT_DESCEND_PROBABILITY,
            step=0.01,
            key=_AUTOMATIC_LEVEL2_PROBABILITY_KEY,
        )
        st.slider(
            "Level 3 descent probability",
            min_value=0.0,
            max_value=1.0,
            value=_DEFAULT_DESCEND_PROBABILITY,
            step=0.01,
            key=_AUTOMATIC_LEVEL3_PROBABILITY_KEY,
        )

        progress_display = st.empty()
        if st.button(
            "Generate Category",
            key="vabanque_engine_v2_automatic_population_generate",
            type="primary",
        ):
            _run_v2_automatic_population(
                domains,
                level1_domains,
                progress_display,
            )
            if (
                st.session_state.get(_AUTOMATIC_STATUS_KEY)
                or st.session_state.get(_AUTOMATIC_ERROR_KEY)
            ):
                st.rerun()

        status = st.session_state.get(_AUTOMATIC_STATUS_KEY)
        if status:
            st.success(status)
        error = st.session_state.get(_AUTOMATIC_ERROR_KEY)
        if error:
            st.error(error)
        for warning in st.session_state.get(_AUTOMATIC_WARNINGS_KEY, ()):
            st.warning(warning)

        graph = st.session_state.get(_AUTOMATIC_GRAPH_KEY)
        if graph:
            st.graphviz_chart(graph, width="stretch")
            render_forbidden_categories(
                st.session_state.get(
                    _AUTOMATIC_FORBIDDEN_CATEGORIES_KEY,
                    (),
                ),
                title="Forbidden categories and answers applied",
            )
            _render_token_usage_summary(
                st.session_state.get(_AUTOMATIC_USAGE_KEY, ())
            )
        duration = st.session_state.get(_AUTOMATIC_DURATION_KEY)
        if isinstance(duration, (int, float)):
            st.caption(
                f"Processing time: {_format_processing_duration(duration)}"
            )

    st.button(
        "Clear generator",
        key="vabanque_engine_v2_clear_generator",
        on_click=_clear_v2_generator,
    )


def _render_batch_population(
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
) -> None:
    if (
        st.session_state.get(
            _BATCH_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY
        )
        != 1
    ):
        for domain in level1_domains:
            for key_prefix in (
                _BATCH_LEVEL2_PROBABILITY_KEY_PREFIX,
                _BATCH_LEVEL3_PROBABILITY_KEY_PREFIX,
            ):
                key = f"{key_prefix}_{domain.domain_id}"
                if st.session_state.get(
                    key,
                    _PREVIOUS_DESCEND_PROBABILITY_DEFAULT,
                ) == _PREVIOUS_DESCEND_PROBABILITY_DEFAULT:
                    st.session_state[key] = _DEFAULT_DESCEND_PROBABILITY
        st.session_state[
            _BATCH_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY
        ] = 1

    level1_by_id = {
        domain.domain_id: domain for domain in level1_domains
    }
    level1_names = {
        domain_id: domain.domain_name
        for domain_id, domain in level1_by_id.items()
    }
    children = children_by_parent(domains)
    with st.expander(
        "Generate Multiple Categories",
        expanded=bool(
            st.session_state.get(_BATCH_RESULTS_KEY)
            or st.session_state.get(_BATCH_FAILURES_KEY)
            or st.session_state.get(_BATCH_ERROR_KEY)
        ),
    ):
        st.selectbox(
            "Model reasoning level",
            options=_REASONING_EFFORT_OPTIONS,
            index=0,
            key=_BATCH_REASONING_EFFORT_KEY,
        )
        selected_ids = st.multiselect(
            "Level 1 hierarchies",
            options=tuple(level1_by_id),
            format_func=lambda domain_id: level1_names.get(
                domain_id,
                str(domain_id),
            ),
            key=_BATCH_SELECTION_KEY,
        )
        selected_domains = tuple(
            level1_by_id[domain_id]
            for domain_id in selected_ids
            if domain_id in level1_by_id
        )

        probabilities: dict[str, tuple[float, float]] = {}
        for domain in selected_domains:
            with st.container(border=True):
                st.markdown(f"**{domain.domain_name}**")
                level2_domains = tuple(
                    child
                    for child in children.get(domain.domain_id, ())
                    if child.hierarchy_level == 2
                )
                has_level3 = any(
                    grandchild.hierarchy_level == 3
                    for child in level2_domains
                    for grandchild in children.get(child.domain_id, ())
                )
                level2_key = (
                    f"{_BATCH_LEVEL2_PROBABILITY_KEY_PREFIX}_"
                    f"{domain.domain_id}"
                )
                level3_key = (
                    f"{_BATCH_LEVEL3_PROBABILITY_KEY_PREFIX}_"
                    f"{domain.domain_id}"
                )
                if level2_key not in st.session_state:
                    st.session_state[level2_key] = (
                        _DEFAULT_DESCEND_PROBABILITY
                    )
                if level3_key not in st.session_state:
                    st.session_state[level3_key] = (
                        _DEFAULT_DESCEND_PROBABILITY
                    )
                controls = st.columns(2)
                with controls[0]:
                    level2_probability = st.slider(
                        f"{domain.domain_name}: Level 2 descent probability",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.01,
                        key=level2_key,
                        disabled=not level2_domains,
                    )
                with controls[1]:
                    level3_probability = st.slider(
                        f"{domain.domain_name}: Level 3 descent probability",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.01,
                        key=level3_key,
                        disabled=not has_level3,
                    )
                probabilities[domain.domain_id] = (
                    level2_probability,
                    level3_probability,
                )

        progress_display = st.empty()
        if st.button(
            "Generate selected categories",
            key="vabanque_engine_v2_batch_generate",
            type="primary",
            disabled=not selected_domains,
        ):
            _run_v2_batch_population(
                domains=domains,
                level1_domains=level1_domains,
                selected_domains=selected_domains,
                probabilities=probabilities,
                progress_display=progress_display,
            )
            if (
                st.session_state.get(_BATCH_RESULTS_KEY) is not None
                or st.session_state.get(_BATCH_FAILURES_KEY) is not None
                or st.session_state.get(_BATCH_ERROR_KEY)
            ):
                st.rerun()

        setup_error = st.session_state.get(_BATCH_ERROR_KEY)
        if setup_error:
            st.error(setup_error)
        results = st.session_state.get(_BATCH_RESULTS_KEY, ())
        failures = st.session_state.get(_BATCH_FAILURES_KEY, ())
        if results or failures:
            st.info(
                f"Batch complete: {len(results)} of "
                f"{len(results) + len(failures)} categories saved."
            )
        for result in results:
            st.success(
                f"{result.level_1_hierarchy}: saved category "
                f"'{result.category}' (record {result.record_id})."
            )
            render_forbidden_categories(
                result.forbidden_categories,
                title=(
                    f"Forbidden categories and answers for "
                    f"{result.category}"
                ),
            )
            st.caption(
                f"Processing time: "
                f"{_format_processing_duration(result.duration_seconds)}"
            )
            for warning in result.warnings:
                st.warning(f"{result.level_1_hierarchy}: {warning}")
        for hierarchy, error in failures:
            st.error(f"{hierarchy} failed: {error}")


def _run_v2_batch_population(
    *,
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
    selected_domains: tuple[Domain, ...],
    probabilities: dict[str, tuple[float, float]],
    progress_display,
) -> None:
    _clear_batch_population_results()
    st.session_state[question_generator_ui._expanded_key()] = False

    try:
        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        reasoning_effort = _selected_reasoning_effort(
            _BATCH_REASONING_EFFORT_KEY
        )
        type_settings = _automatic_type_settings(reasoning_effort)
        question_settings = _automatic_question_settings(reasoning_effort)
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)
        previous_questions_mode = st.session_state.get(
            question_generator_ui._PREVIOUS_QUESTIONS_MODE_KEY,
            DEFAULT_PREVIOUS_QUESTIONS_MODE,
        )
        if not isinstance(previous_questions_mode, str):
            previous_questions_mode = DEFAULT_PREVIOUS_QUESTIONS_MODE
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_BATCH_ERROR_KEY] = (
            f"Batch setup failed: {error}"
        )
        progress_display.empty()
        return

    results: list[AutomaticPopulationResult] = []
    failures: list[tuple[str, str]] = []
    all_level1_ids = {domain.domain_id for domain in level1_domains}
    for index, selected_domain in enumerate(selected_domains, start=1):
        hierarchy = selected_domain.domain_path
        if selected_domain.domain_id not in all_level1_ids:
            failures.append((hierarchy, "The selected hierarchy is not Level 1."))
            continue
        probabilities_for_domain = probabilities.get(
            selected_domain.domain_id
        )
        if probabilities_for_domain is None:
            failures.append((hierarchy, "Descent probabilities are unavailable."))
            continue
        current_step = ["Generating Category"]

        def set_step(step: str) -> None:
            current_step[0] = step
            progress_message = (
                f"Category {index}/{len(selected_domains)} "
                f"({selected_domain.domain_name}): {step}"
            )
            st.session_state[_BATCH_STEP_KEY] = progress_message
            progress_display.info(progress_message)

        level1_weights = {
            domain.domain_id: float(
                domain.domain_id == selected_domain.domain_id
            )
            for domain in level1_domains
        }
        try:
            result = run_automatic_population(
                domains=domains,
                level1_weights=level1_weights,
                level2_probability=probabilities_for_domain[0],
                level3_probability=probabilities_for_domain[1],
                type_settings=type_settings,
                question_settings=question_settings,
                previous_questions_mode=previous_questions_mode,
                type_prompt_history_path=_TYPE_ANSWER_PROMPT_HISTORY_PATH,
                question_prompt_history_directory=PROJECT_DIR / ".data",
                type_api_key=type_api_key,
                question_api_key=question_api_key,
                set_step=set_step,
            )
        except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
            failures.append(
                (hierarchy, f"{current_step[0]} failed: {error}")
            )
        else:
            results.append(result)

    st.session_state[_BATCH_RESULTS_KEY] = tuple(results)
    st.session_state[_BATCH_FAILURES_KEY] = tuple(failures)
    st.session_state.pop(_BATCH_STEP_KEY, None)
    progress_display.empty()


def _clear_batch_population_results() -> None:
    for key in (
        _BATCH_RESULTS_KEY,
        _BATCH_FAILURES_KEY,
        _BATCH_ERROR_KEY,
        _BATCH_STEP_KEY,
    ):
        st.session_state.pop(key, None)


def _run_v2_automatic_population(
    domains: tuple[Domain, ...],
    level1_domains: tuple[Domain, ...],
    progress_display,
) -> None:
    _clear_automatic_population_results()
    current_step = ["Automatic Population"]
    st.session_state[question_generator_ui._expanded_key()] = False

    def set_step(step: str) -> None:
        current_step[0] = step
        st.session_state[_AUTOMATIC_STEP_KEY] = step
        progress_display.info(step)

    try:
        set_step("Generating Category...")
        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        reasoning_effort = _selected_reasoning_effort(
            _AUTOMATIC_REASONING_EFFORT_KEY
        )
        type_settings = _automatic_type_settings(reasoning_effort)
        question_settings = _automatic_question_settings(reasoning_effort)
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)
        previous_questions_mode = st.session_state.get(
            question_generator_ui._PREVIOUS_QUESTIONS_MODE_KEY,
            DEFAULT_PREVIOUS_QUESTIONS_MODE,
        )
        if not isinstance(previous_questions_mode, str):
            previous_questions_mode = DEFAULT_PREVIOUS_QUESTIONS_MODE

        result = run_automatic_population(
            domains=domains,
            level1_weights=_automatic_level1_weights(level1_domains),
            level2_probability=float(
                st.session_state[_AUTOMATIC_LEVEL2_PROBABILITY_KEY]
            ),
            level3_probability=float(
                st.session_state[_AUTOMATIC_LEVEL3_PROBABILITY_KEY]
            ),
            type_settings=type_settings,
            question_settings=question_settings,
            previous_questions_mode=previous_questions_mode,
            type_prompt_history_path=_TYPE_ANSWER_PROMPT_HISTORY_PATH,
            question_prompt_history_directory=PROJECT_DIR / ".data",
            type_api_key=type_api_key,
            question_api_key=question_api_key,
            set_step=set_step,
        )
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_AUTOMATIC_ERROR_KEY] = (
            f"{current_step[0]} failed: {error}"
        )
        st.session_state.pop(_AUTOMATIC_STATUS_KEY, None)
        progress_display.empty()
        return

    _store_automatic_population_result(result)
    progress_display.empty()


def _store_automatic_population_result(
    result: AutomaticPopulationResult,
) -> None:
    st.session_state[_AUTOMATIC_STATUS_KEY] = (
        "Category successfully generated and saved to the shared inventory "
        f"(record {result.record_id}): {result.category}"
    )
    st.session_state[_AUTOMATIC_GRAPH_KEY] = result.graph_dot
    st.session_state[_AUTOMATIC_FORBIDDEN_CATEGORIES_KEY] = (
        result.forbidden_categories
    )
    st.session_state[_AUTOMATIC_USAGE_KEY] = result.token_usage
    st.session_state[_AUTOMATIC_DURATION_KEY] = result.duration_seconds
    st.session_state[_AUTOMATIC_WARNINGS_KEY] = result.warnings
    st.session_state.pop(_AUTOMATIC_ERROR_KEY, None)
    st.session_state.pop(_AUTOMATIC_STEP_KEY, None)


def _automatic_level1_weights(
    level1_domains: tuple[Domain, ...],
) -> dict[str, float]:
    domain_ids = tuple(domain.domain_id for domain in level1_domains)
    mode = st.session_state.get(_AUTOMATIC_LEVEL1_MODE_KEY, "current")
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


def _selected_reasoning_effort(key: str) -> str:
    value = st.session_state.get(key, "low")
    if not isinstance(value, str) or value not in _REASONING_EFFORT_OPTIONS:
        raise ValueError(f"Invalid model reasoning level: {value!r}.")
    return value


def _automatic_type_settings(
    reasoning_effort: str,
) -> OpenAIChatSettings:
    prefix = _TYPE_ANSWER_SETTINGS_KEY_PREFIX
    ai = read_ai_settings(prefix)
    return OpenAIChatSettings(
        model=ai.model,
        max_output_tokens=ai.max_output_tokens,
        reasoning_effort=reasoning_effort,
        verbosity=ai.verbosity,
        prompt_cache_mode=ai.prompt_cache_mode,
        instructions=st.session_state.get(f"{prefix}_instructions", ""),
        context_message=st.session_state.get(
            f"{prefix}_model_context",
            st.session_state.get(_TYPE_ANSWER_DEFAULT_CONTEXT_KEY, ""),
        ),
        thinking_enabled=ai.thinking_enabled,
        history_turns=ai.history_turns,
    )


def _automatic_question_settings(
    reasoning_effort: str,
) -> OpenAIChatSettings:
    prefix = question_generator_ui._SETTINGS_KEY_PREFIX
    ai = read_ai_settings(
        prefix,
        default_prompt_cache_mode="implicit",
    )
    model_context = st.session_state.get(
        f"{prefix}_model_context",
        st.session_state.get(question_generator_ui._DEFAULT_CONTEXT_KEY, ""),
    )
    extra_instructions = st.session_state.get(
        f"{prefix}_instructions",
        "",
    )
    instructions = "\n\n".join(
        value.strip()
        for value in (model_context, extra_instructions)
        if isinstance(value, str) and value.strip()
    )
    return OpenAIChatSettings(
        model=ai.model,
        max_output_tokens=ai.max_output_tokens,
        reasoning_effort=reasoning_effort,
        verbosity=ai.verbosity,
        prompt_cache_mode=ai.prompt_cache_mode,
        instructions=instructions,
        context_message="",
        thinking_enabled=ai.thinking_enabled,
        history_turns=ai.history_turns,
    )


def generation_settings_for_round(
    reasoning_effort: str,
    max_output_tokens: int,
) -> tuple[OpenAIChatSettings, OpenAIChatSettings]:
    _initialise_type_answer_model_context()
    question_generator_ui._initialise_model_context()

    type_settings = replace(
        _automatic_type_settings(reasoning_effort),
        max_output_tokens=max_output_tokens,
    )
    question_settings = replace(
        _automatic_question_settings(reasoning_effort),
        max_output_tokens=max_output_tokens,
    )
    if not type_settings.context_message.strip():
        raise ValueError(
            "The V2 Type of Answers Model Context is empty. Restore or enter "
            "a non-empty context before generating a category."
        )
    question_context = st.session_state.get(
        f"{question_generator_ui._SETTINGS_KEY_PREFIX}_model_context",
        "",
    )
    if not isinstance(question_context, str) or not question_context.strip():
        raise ValueError(
            "The V2 Question Generator Model Context is empty. Restore or "
            "enter a non-empty context before generating a category."
        )
    return type_settings, question_settings


def generation_previous_questions_mode() -> str:
    mode = st.session_state.get(
        question_generator_ui._PREVIOUS_QUESTIONS_MODE_KEY,
        DEFAULT_PREVIOUS_QUESTIONS_MODE,
    )
    if not isinstance(mode, str):
        return DEFAULT_PREVIOUS_QUESTIONS_MODE
    return mode


def _render_token_usage_summary(
    usage_records: object,
) -> None:
    if not isinstance(usage_records, (list, tuple)) or not usage_records:
        st.caption("Token usage unavailable: no usage data was recorded.")
        return
    valid_records = [
        usage for usage in usage_records if isinstance(usage, dict)
    ]

    def total_for(field: str) -> int | None:
        values = [usage.get(field) for usage in valid_records]
        if not values or any(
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

    st.markdown("**Token usage for this automatic run**")
    st.metric("Total tokens (input + output)", display(total_tokens))
    st.caption(
        f"Input: {display(input_tokens)} · "
        f"Output: {display(output_tokens)} · "
        f"Reasoning: {display(reasoning_tokens)} (included in output) · "
        f"Usage entries: {len(valid_records)}"
    )
    render_token_cost_summary(valid_records)


def _format_processing_duration(duration: float) -> str:
    whole_seconds = max(0, int(duration))
    hours, remainder = divmod(whole_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


def _render_type_answer_generator() -> None:
    initialize_max_output_token_defaults(_TYPE_ANSWER_SETTINGS_KEY_PREFIX)
    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    _initialise_type_answer_model_context()

    with st.expander(
        "Type of Answers Generator GPT",
        expanded=bool(
            st.session_state.get(_TYPE_ANSWER_EXPANDED_KEY, False)
        ),
    ):
        log_error = st.session_state.get(_TYPE_ANSWER_LOG_ERROR_KEY)
        if log_error:
            st.warning(log_error)
        type_status = st.session_state.get(_TYPE_ANSWER_STATUS_KEY)
        if type_status is not None:
            status_type, message = type_status
            if status_type == "error":
                st.error(message)
            elif status_type == "warning":
                st.warning(message)
            else:
                st.success(message)
        if category_context is None:
            st.caption(
                "Generate and send a category above to fill the prompt for "
                "this GPT."
            )
        else:
            st.caption(
                f"Category: {category_context.domain_path}. "
                "This GPT has its own context and model settings."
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
            default_context=st.session_state.get(
                _TYPE_ANSWER_DEFAULT_CONTEXT_KEY,
                "",
            ),
            render_chat=lambda _: None,
            default_max_output_tokens=1500,
            default_anthropic_max_output_tokens=1500,
            on_model_context_change=_remember_type_answer_model_context,
            on_update_model_context=_update_type_answer_model_context_version,
        )
        _render_type_answer_context_update_status()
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
        if st.session_state.get(f"{_TYPE_ANSWER_KEY_PREFIX}_error"):
            st.session_state[_TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY] = False
        render_free_chat(
            title="Type of Answers Generator GPT",
            key_prefix=_TYPE_ANSWER_KEY_PREFIX,
            default_prompt=_type_answer_generation_prompt(category_context),
            default_context="",
            default_instructions="",
            history_path=_TYPE_ANSWER_PROMPT_HISTORY_PATH,
            history_title="V2 Type of Answers generator",
            settings=settings,
            show_title=False,
            show_send_button=False,
            show_messages=False,
            on_response=_store_generated_answer_type_pool,
            on_clear_conversation=_clear_drawn_answer_types,
        )

        default_context = st.session_state.get(
            _TYPE_ANSWER_DEFAULT_CONTEXT_KEY,
            "",
        )
        st.button(
            "Generate types of answers by GPT",
            key="vabanque_engine_v2_generate_types",
            type="primary",
            on_click=_request_type_answer_generation,
            disabled=category_context is None or not default_context.strip(),
            help=(
                "Send the category prompt to the V2 Type of Answers GPT and "
                "generate answer-type groups."
            ),
        )
        generation_in_progress = st.session_state.get(
            _TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY,
            False,
        )
        if generation_in_progress:
            st.info("Generating answer types...")
        generated_response = st.session_state.get(
            _TYPE_ANSWER_GENERATED_RESPONSE_KEY
        )
        if (
            isinstance(generated_response, str)
            and generated_response.strip()
            and not generation_in_progress
        ):
            st.markdown("**Generated answer-types response**")
            st.code(generated_response, language="json")
            st.info(
                "Draw five types and send them to the question agents."
            )

        _render_type_answer_token_summaries()

        if (
            isinstance(generated_response, str)
            and generated_response.strip()
            and not generation_in_progress
        ):
            st.button(
                "Draw types and send",
                key="vabanque_engine_v2_draw_and_send_types",
                type="primary",
                on_click=_draw_and_send_types,
            )

        _render_drawn_answer_types()
    _render_type_answer_context_versions()


def _initialise_type_answer_model_context() -> None:
    context_key = f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    context_was_present = context_key in st.session_state
    existing_context = st.session_state.get(context_key, "")
    if not isinstance(existing_context, str):
        existing_context = ""

    pending_context = st.session_state.pop(
        _TYPE_ANSWER_HISTORY_RESTORE_PENDING_KEY,
        None,
    )
    try:
        default_context = _TYPE_ANSWER_CONTEXT_PATH.read_text(
            encoding="utf-8"
        )
        if not default_context.strip():
            raise ValueError(
                f"The default Type of Answers context is empty: "
                f"{_TYPE_ANSWER_CONTEXT_PATH}"
            )

        history = load_model_context_history(
            _TYPE_ANSWER_CONTEXT_HISTORY_PATH
        )
        if not history.versions:
            add_model_context_version(
                default_context,
                _TYPE_ANSWER_CONTEXT_HISTORY_PATH,
            )
            history = load_model_context_history(
                _TYPE_ANSWER_CONTEXT_HISTORY_PATH
            )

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
                    _TYPE_ANSWER_CONTEXT_HISTORY_PATH,
                )
        else:
            active_context = st.session_state[
                _TYPE_ANSWER_CONTEXT_VALUE_KEY
            ]

        st.session_state[_TYPE_ANSWER_DEFAULT_CONTEXT_KEY] = default_context
        st.session_state[context_key] = active_context
        st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = active_context
        st.session_state.pop(_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY, None)
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY] = str(error)
        st.session_state.setdefault(context_key, existing_context)
        st.session_state.setdefault(
            _TYPE_ANSWER_CONTEXT_VALUE_KEY,
            existing_context,
        )
        st.session_state.setdefault(
            _TYPE_ANSWER_DEFAULT_CONTEXT_KEY,
            existing_context,
        )


def _remember_type_answer_model_context() -> None:
    context_key = f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = st.session_state.get(
        context_key,
        "",
    )


def _update_type_answer_model_context_version() -> None:
    content = st.session_state.get(
        f"{_TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    )
    if not isinstance(content, str):
        st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(
            content,
            _TYPE_ANSWER_CONTEXT_HISTORY_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            f"Could not save Model Context version: {error}",
        )
        return

    st.session_state[_TYPE_ANSWER_CONTEXT_VALUE_KEY] = content
    st.session_state.pop(_TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY, None)
    message = (
        f"Saved Model Context version {version.version}."
        if was_created
        else f"This Model Context is already saved as version {version.version}."
    )
    st.session_state[_TYPE_ANSWER_CONTEXT_UPDATE_STATUS_KEY] = (
        "success",
        message,
    )


def _render_type_answer_context_update_status() -> None:
    history_error = st.session_state.get(
        _TYPE_ANSWER_CONTEXT_HISTORY_ERROR_KEY
    )
    if history_error:
        st.error(f"Could not load Model Context version history: {history_error}")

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


def _render_type_answer_context_versions() -> None:
    with st.sidebar.expander(
        "Type of Answers Generator Context Versions (v2)",
        expanded=False,
    ):
        try:
            history = load_model_context_history(
                _TYPE_ANSWER_CONTEXT_HISTORY_PATH
            )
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
                key=(
                    "vabanque_engine_v2_type_answer_context_version_"
                    f"{version.version}"
                ),
                use_container_width=True,
            ):
                _show_type_answer_context_version(version)


@st.dialog("V2 Model Context version", width="large")
def _show_type_answer_context_version(
    version: ModelContextVersion,
) -> None:
    st.caption(f"Version {version.version} · {version.updated_at} UTC")
    st.text_area(
        "Saved Model Context",
        value=version.content,
        height=400,
        disabled=True,
        key=(
            "vabanque_engine_v2_type_answer_context_version_content_"
            f"{version.version}"
        ),
    )
    st.caption(
        "Restore this version to the V2 Type of Answers generator Model "
        "Context. Save it as a new version with “Update model Context”."
    )
    st.button(
        "Restore this version",
        key=(
            "vabanque_engine_v2_restore_type_answer_context_version_"
            f"{version.version}"
        ),
        on_click=_queue_type_answer_context_restore,
        args=(version.content,),
        use_container_width=True,
    )


def _queue_type_answer_context_restore(content: str) -> None:
    st.session_state[_TYPE_ANSWER_HISTORY_RESTORE_PENDING_KEY] = content
    st.rerun()


def _request_type_answer_generation() -> None:
    if not isinstance(
        st.session_state.get(_TYPE_ANSWER_CATEGORY_CONTEXT_KEY),
        AnswerTypePromptContext,
    ):
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            "Generate a category and send it to the Type of Answers GPT first."
        )
        return
    _clear_drawn_answer_types()
    _clear_question_flow_results()
    _clear_automatic_population_results()
    st.session_state[_TYPE_ANSWER_EXPANDED_KEY] = True
    st.session_state[_TYPE_ANSWER_LEGACY_RESPONSE_KEY] = False
    st.session_state[_TYPE_ANSWER_GENERATION_ATTEMPTS_KEY] = 0
    st.session_state[_TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY] = True
    st.session_state.pop(_TYPE_ANSWER_STATUS_KEY, None)
    st.session_state.pop(_TYPE_ANSWER_LOG_ERROR_KEY, None)
    st.session_state.pop(_TYPE_ANSWER_ERROR_KEY, None)
    st.session_state[f"{_TYPE_ANSWER_KEY_PREFIX}_send_message_pending"] = True


def _store_generated_answer_type_pool(content: str) -> None:
    st.session_state[_TYPE_ANSWER_GENERATED_RESPONSE_KEY] = content
    st.session_state[_TYPE_ANSWER_LEGACY_RESPONSE_KEY] = False
    st.session_state[_TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY] = False
    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    if not isinstance(category_context, AnswerTypePromptContext):
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            "Generate a category and send it to the Type of Answers GPT first."
        )
        return
    attempt = int(
        st.session_state.get(_TYPE_ANSWER_GENERATION_ATTEMPTS_KEY, 0)
    ) + 1
    st.session_state[_TYPE_ANSWER_GENERATION_ATTEMPTS_KEY] = attempt
    try:
        append_type_generation_log(
            category_context.domain_id,
            category_context.domain_path,
            attempt,
            content,
            TYPE_ANSWER_GENERATION_LOG_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_LOG_ERROR_KEY] = (
            f"The model response is available, but its analysis could not be "
            f"logged: {error}"
        )


def _draw_and_send_types() -> None:
    response = st.session_state.get(_TYPE_ANSWER_GENERATED_RESPONSE_KEY)
    if not isinstance(response, str) or not response.strip():
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            "Generate an answer-type response before drawing types."
        )
        return
    try:
        pool = parse_generated_answer_type_pool(
            response,
            require_context_fields=not st.session_state.get(
                _TYPE_ANSWER_LEGACY_RESPONSE_KEY,
                False,
            ),
        )
    except ValueError as error:
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            f"Could not draw types from the generated response: {error}"
        )
        return

    category_context = st.session_state.get(
        _TYPE_ANSWER_CATEGORY_CONTEXT_KEY
    )
    main_category_id = st.session_state.get(
        _TYPE_ANSWER_MAIN_CATEGORY_ID_KEY
    )
    if (
        not isinstance(category_context, AnswerTypePromptContext)
        or not isinstance(main_category_id, str)
        or not main_category_id.strip()
    ):
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            "Generate and send a category before drawing answer types."
        )
        return
    try:
        entry = save_type_database_entry(
            category_context.domain_id,
            category_context.domain_path,
            pool.groups,
            _TYPE_DATABASE_PATH,
            category_brief=pool.category_brief,
            avoid=pool.avoid,
        )
        draws = draw_answer_types(entry.groups, 5)
    except (OSError, ValueError) as error:
        st.session_state[_TYPE_ANSWER_ERROR_KEY] = (
            f"Could not save or draw the generated answer types: {error}"
        )
        return

    st.session_state[_TYPE_ANSWER_GROUPS_KEY] = entry.groups
    st.session_state[_TYPE_ANSWER_DRAWS_KEY] = draws
    try:
        queue_types_for_question_generator(
            category_context,
            main_category_id,
            entry.groups,
            draws,
            category_brief=entry.category_brief,
            avoid=entry.avoid,
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        st.session_state[_TYPE_ANSWER_STATUS_KEY] = (
            "error",
            f"Types were drawn and saved, but could not be prepared for "
            f"comparison: {error}",
        )
        return

    st.session_state.pop(_TYPE_ANSWER_ERROR_KEY, None)
    st.session_state[_TYPE_ANSWER_STATUS_KEY] = (
        "success",
        "Types were drawn and saved. Compare the category before sending "
        "them to the question agents.",
    )


def _clear_drawn_answer_types() -> None:
    for key in (
        _TYPE_ANSWER_GENERATED_RESPONSE_KEY,
        _TYPE_ANSWER_LEGACY_RESPONSE_KEY,
        _TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY,
        _TYPE_ANSWER_GROUPS_KEY,
        _TYPE_ANSWER_DRAWS_KEY,
        _TYPE_ANSWER_ERROR_KEY,
        _TYPE_ANSWER_GENERATION_ATTEMPTS_KEY,
        _TYPE_ANSWER_STATUS_KEY,
        _TYPE_ANSWER_SENT_STATUS_KEY,
        _TYPE_ANSWER_LOG_ERROR_KEY,
    ):
        st.session_state.pop(key, None)
    clear_generator_state(clear_similarity=False)


def _render_drawn_answer_types() -> None:
    error = st.session_state.pop(_TYPE_ANSWER_ERROR_KEY, None)
    if error:
        st.error(error)

    groups = st.session_state.get(_TYPE_ANSWER_GROUPS_KEY)
    draws = st.session_state.get(_TYPE_ANSWER_DRAWS_KEY)
    if groups:
        st.markdown("**Generated answer-type groups**")
        for group in groups:
            st.caption(
                f"{group.group_name} · "
                f"{group.selection_probability}%"
            )
            for answer_type in group.types:
                st.caption(
                    f"- {answer_type.type} · {answer_type.form} · "
                    f"{answer_type.selection_probability}%"
                )
    if draws:
        st.markdown("**Types drawn for Question 1/5–5/5**")
        for index, draw in enumerate(draws, start=1):
            st.caption(
                f"Question {index}/5: {draw.group_name} → {draw.type} "
                f"({draw.form})"
            )


def _render_type_answer_token_summaries() -> None:
    messages = st.session_state.get(f"{_TYPE_ANSWER_KEY_PREFIX}_messages", ())
    if not isinstance(messages, (list, tuple)):
        return

    prompt_number = 0
    usage_records: list[tuple[int, dict[str, object]]] = []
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


def _save_category_count() -> None:
    st.session_state[_COUNT_VALUE_KEY] = int(st.session_state[_COUNT_KEY])


def _control_key(domain_id: str, level: int, suffix: str) -> str:
    return f"vabanque_engine_v2_level{level}_{domain_id}_{suffix}"


def _bulk_adjustment_key(level: int, control: str) -> str:
    return f"vabanque_engine_v2_level{level}_bulk_{control}"
