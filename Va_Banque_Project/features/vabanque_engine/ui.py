from __future__ import annotations

import json
from collections.abc import Mapping
from functools import partial
from random import Random

import streamlit as st

from features.free_chat.ui import (
    OpenAIChatSettings,
    render as render_free_chat,
)
from features.vabanque_engine.data import (
    Domain,
    QuestionType,
    children_by_parent,
    default_question_type_weights,
    load_answer_types_by_category,
    load_domains,
    load_question_types,
)
from features.vabanque_engine.context_history import (
    ModelContextVersion,
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.generation import (
    GeneratedCategory,
    generate_categories,
    initial_weights,
    rebalance_weights,
)
from features.vabanque_engine.prompts import (
    ANSWER_TYPE_CONTEXT_UPDATE,
    AGENT_MESSAGE_TEMPLATES,
    DEFAULT_QUESTION_GENERATION_CONTEXT,
    GENERATED_CATEGORY_PLACEHOLDER,
    LEGACY_DEFAULT_QUESTION_GENERATION_PROMPT,
    PREVIOUS_QUESTIONS_PLACEHOLDER,
    PREVIOUS_QUESTIONS_CONTEXT_REMINDER,
    QUESTION_GENERATION_CONTEXT_UPDATE,
    TYPE_OF_ANSWER_PLACEHOLDER,
)
from shared.config import PROJECT_DIR
from shared.openai_ui import render_openai_settings


_CATEGORY_IDS_KEY = "vabanque_engine_level1_ids"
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
_PROVIDED_ANSWER_TYPES_KEY = "vabanque_engine_provided_answer_types"
_COUNT_DEFAULT_VERSION_KEY = "vabanque_engine_category_count_default_version"
_AGENT_MESSAGE_TEMPLATE_VERSION_KEY = (
    "vabanque_engine_agent_message_template_version"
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
_DEFAULT_DESCEND_PROBABILITY = 0.5
_UNRESTRICTED_ANSWER_TYPE = "dowolny typ odpowiedzi"


def render() -> None:
    st.title("Vabanque Engine")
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
        st.session_state[_RESULTS_KEY] = generate_categories(
            domains,
            weights,
            st.session_state[_LEVEL2_PROBABILITIES_KEY],
            st.session_state[_LEVEL3_PROBABILITIES_KEY],
            int(st.session_state[_COUNT_KEY]),
        )
        st.session_state.pop(_CATEGORY_TO_PROVIDE_KEY, None)

    generated_categories = st.session_state.get(_RESULTS_KEY, ())
    if generated_categories:
        _render_generated_categories(
            generated_categories,
            domains,
            load_answer_types_by_category(),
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

    _initialise_question_generation_defaults()
    st.caption(
        "OpenAI settings, model context, and chatbot instructions are shared "
        "by all five agents."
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
        default_max_output_tokens=1000,
        context_instructions_stacked=True,
        on_model_context_change=_remember_model_context,
        on_update_model_context=_update_model_context_version,
    )
    _render_model_context_update_status()
    shared_settings = OpenAIChatSettings(
        model=model,
        max_output_tokens=max_output_tokens,
        reasoning_effort=reasoning_effort,
        verbosity=verbosity,
        instructions=instructions,
        context_message=context_message,
    )
    _render_question_generation_engines(shared_settings)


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
        with column:
            render_free_chat(
                title=f"Question {question_number}/5",
                key_prefix=key_prefix,
                default_prompt=_agent_message_for_question(question_number),
                default_context="",
                default_instructions="",
                history_path=PROJECT_DIR / ".data" / history_filename,
                history_title=f"Question {question_number}/5",
                settings=settings,
                compact_title=True,
                on_send_to_next=(
                    partial(_send_questions_to_next_bot, question_number)
                    if question_number < len(AGENT_MESSAGE_TEMPLATES)
                    else None
                ),
            )
            if question_number == len(question_columns):
                _render_model_context_versions()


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
        st.session_state[
            f"{_COMMON_SETTINGS_KEY_PREFIX}_context_expanded"
        ] = True

    context_version = st.session_state.get(
        _COMMON_CONTEXT_DEFAULT_VERSION_KEY,
        0,
    )
    if context_version < 5:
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
            if additions:
                existing_context = (
                    f"{existing_context.rstrip()}\n\n"
                    + "\n\n".join(additions)
                )
                st.session_state[context_key] = existing_context
        if _MODEL_CONTEXT_VALUE_KEY in st.session_state:
            st.session_state[_MODEL_CONTEXT_VALUE_KEY] = existing_context
        st.session_state[_COMMON_CONTEXT_DEFAULT_VERSION_KEY] = 5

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

    if st.session_state.get(_AGENT_MESSAGE_TEMPLATE_VERSION_KEY) != 3:
        for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
            draft_key = f"{_question_key_prefix(question_number)}_input_draft"
            existing_draft = st.session_state.get(draft_key)
            if (
                existing_draft is None
                or existing_draft
                == LEGACY_DEFAULT_QUESTION_GENERATION_PROMPT
            ):
                st.session_state[draft_key] = _agent_message_for_question(
                    question_number
                )
            else:
                updated_draft = existing_draft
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
                updated_draft = _ensure_type_of_answer_field(updated_draft)
                st.session_state[draft_key] = updated_draft
        st.session_state[_AGENT_MESSAGE_TEMPLATE_VERSION_KEY] = 3


def _remember_model_context() -> None:
    context_key = f"{_COMMON_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_MODEL_CONTEXT_VALUE_KEY] = st.session_state.get(
        context_key,
        "",
    )


def _update_model_context_version(content: str) -> None:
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


def _render_model_context_versions() -> None:
    with st.sidebar.expander("Model Context versions", expanded=False):
        try:
            history = load_model_context_history()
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
                key=f"vabanque_model_context_version_{version.version}",
                use_container_width=True,
            ):
                _show_model_context_version(version)


@st.dialog("Model Context version", width="large")
def _show_model_context_version(version: ModelContextVersion) -> None:
    st.caption(f"Version {version.version} · {version.updated_at} UTC")
    st.text_area(
        "Saved Model Context",
        value=version.content,
        height=400,
        disabled=True,
        key=f"vabanque_model_context_version_content_{version.version}",
    )
    st.caption(
        "Restore this version to the shared context, then select "
        "“Update model Context” to save it as the current version."
    )
    st.button(
        "Restore this version",
        key=f"vabanque_restore_model_context_version_{version.version}",
        on_click=_queue_model_context_restore,
        args=(version.content,),
        use_container_width=True,
    )


def _queue_model_context_restore(content: str) -> None:
    st.session_state[_MODEL_CONTEXT_RESTORE_PENDING_KEY] = content


def _question_key_prefix(question_number: int) -> str:
    if question_number == 1:
        return "vabanque_question_generation_gpt"
    return f"vabanque_question_generation_gpt_{question_number}"


def _agent_message_for_question(question_number: int) -> str:
    template = AGENT_MESSAGE_TEMPLATES[question_number - 1]
    generated_category = st.session_state.get(_PROVIDED_CATEGORY_KEY)
    if generated_category:
        template = template.replace(
            GENERATED_CATEGORY_PLACEHOLDER,
            generated_category,
        )
    if question_number > 1:
        template = template.replace(
            PREVIOUS_QUESTIONS_PLACEHOLDER,
            _previous_questions_text(question_number),
        )
    answer_types = st.session_state.get(_PROVIDED_ANSWER_TYPES_KEY, ())
    if len(answer_types) >= question_number:
        template = template.replace(
            TYPE_OF_ANSWER_PLACEHOLDER,
            answer_types[question_number - 1],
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
    if not previous_questions:
        return PREVIOUS_QUESTIONS_PLACEHOLDER
    return json.dumps(previous_questions, ensure_ascii=False, indent=2)


def _provide_category_to_agents(
    category_context: tuple[str, str],
    answer_type_options: tuple[str, ...],
) -> None:
    generated_category = category_context[0]
    answer_types = _select_answer_types(answer_type_options)
    st.session_state[_PROVIDED_CATEGORY_KEY] = generated_category
    st.session_state[_PROVIDED_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state[_PROVIDED_ANSWER_TYPES_KEY] = answer_types
    for question_number in range(1, len(AGENT_MESSAGE_TEMPLATES) + 1):
        draft_key = f"{_question_key_prefix(question_number)}_input_draft"
        st.session_state[draft_key] = _agent_message_for_question(
            question_number
        )


def _select_answer_types(
    answer_type_options: tuple[str, ...],
    *,
    rng: Random | None = None,
) -> tuple[str, ...]:
    if not answer_type_options:
        return tuple(
            _UNRESTRICTED_ANSWER_TYPE
            for _ in AGENT_MESSAGE_TEMPLATES
        )

    random_source = rng if rng is not None else Random()
    return tuple(
        random_source.choices(
            answer_type_options,
            k=len(AGENT_MESSAGE_TEMPLATES),
        )
    )


def _answer_type_options_for_category(
    category_context: tuple[str, str],
    domains: tuple[Domain, ...],
    answer_types_by_category: Mapping[str, tuple[str, ...]],
) -> tuple[str, ...]:
    generated_category, level1_category = category_context
    domains_by_id = {domain.domain_id: domain for domain in domains}
    level1_ids = {
        domain.domain_id
        for domain in domains
        if (
            domain.hierarchy_level == 1
            and domain.domain_name == level1_category
        )
    }
    if not level1_ids:
        return ()

    def level1_id(domain: Domain) -> str:
        current = domain
        while current.parent_domain_id is not None:
            current = domains_by_id[current.parent_domain_id]
        return current.domain_id

    matching_domains = tuple(
        domain
        for domain in domains
        if (
            domain.domain_name == generated_category
            and level1_id(domain) in level1_ids
        )
    )
    category_options = answer_types_by_category.get(generated_category)
    if category_options and matching_domains:
        return category_options

    level1_options = answer_types_by_category.get(level1_category)
    if level1_options:
        return level1_options

    for domain in matching_domains:
        current = domain
        while True:
            category_options = answer_types_by_category.get(
                current.domain_name
            )
            if category_options:
                return category_options
            if current.parent_domain_id is None:
                break
            current = domains_by_id[current.parent_domain_id]

    root_options = tuple(
        dict.fromkeys(
            answer_type
            for domain in domains
            if level1_id(domain) in level1_ids
            for answer_type in answer_types_by_category.get(
                domain.domain_name,
                (),
            )
        )
    )
    return root_options


def _previous_questions_state_key(question_number: int) -> str:
    return f"vabanque_agent_{question_number}_previous_questions"


def _send_questions_to_next_bot(question_number: int) -> None:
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
        try:
            parsed_output = json.loads(content)
        except json.JSONDecodeError:
            parsed_output = content
        if isinstance(parsed_output, list):
            previous_questions.extend(parsed_output)
        else:
            previous_questions.append(parsed_output)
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


def _save_category_count() -> None:
    st.session_state[_COUNT_VALUE_KEY] = int(st.session_state[_COUNT_KEY])


def _initialise_controls(level1_domains: tuple[Domain, ...]) -> None:
    domain_ids = tuple(domain.domain_id for domain in level1_domains)
    if st.session_state.get(_CATEGORY_IDS_KEY) != domain_ids:
        st.session_state[_CATEGORY_IDS_KEY] = domain_ids
        st.session_state[_WEIGHTS_KEY] = initial_weights(domain_ids)
        st.session_state[_LEVEL2_PROBABILITIES_KEY] = {
            domain_id: _DEFAULT_DESCEND_PROBABILITY for domain_id in domain_ids
        }
        st.session_state[_LEVEL3_PROBABILITIES_KEY] = {
            domain_id: _DEFAULT_DESCEND_PROBABILITY for domain_id in domain_ids
        }
        st.session_state[_COUNT_KEY] = min(1, len(domain_ids))
        st.session_state[_RESULTS_KEY] = ()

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
                if key not in st.session_state:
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
    domains: tuple[Domain, ...],
    answer_types_by_category: Mapping[str, tuple[str, ...]],
) -> None:
    st.subheader("Generated category draw")
    for index, category in enumerate(categories, start=1):
        category_name = category.path[-1].domain_name
        st.write(f"{index}. {category_name}")

    if len(categories) > 1:
        selected_index = st.selectbox(
            "Category to provide to agents",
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
    answer_type_options = _answer_type_options_for_category(
        category_context,
        domains,
        answer_types_by_category,
    )
    st.button(
        "Provide Category and Type of Answers to Agents",
        key="vabanque_engine_provide_category_to_agents",
        on_click=_provide_category_to_agents,
        args=(category_context, answer_type_options),
    )
