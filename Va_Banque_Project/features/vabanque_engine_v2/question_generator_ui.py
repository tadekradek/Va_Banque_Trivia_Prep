from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from uuid import uuid4

import streamlit as st

from features.free_chat.history import clear_prompt_history
from features.free_chat.ui import (
    OpenAIChatSettings,
    render as render_free_chat,
)
from features.vabanque_engine.context_history import (
    ModelContextVersion,
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.question_flow import parse_generated_question
from features.vabanque_engine.saved_categories import (
    ForbiddenCategoryRecord,
    leaf_category_name,
    normalize_forbidden_categories,
)
from features.vabanque_engine_v2.category_similarity import (
    SimilarCategory,
    find_similar_categories,
    forbidden_answers_from_matches,
)
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerTypeGroup,
)
from features.vabanque_engine_v2.calibration_ladders import (
    CalibrationReference,
    sample_calibration_references,
)
from features.vabanque_engine_v2.config import (
    DEFAULT_PREVIOUS_QUESTIONS_MODE,
    PREVIOUS_QUESTIONS_MODES,
    QUESTION_GENERATION_MODE,
    QUESTION_GENERATION_LOG_PATH,
    QUESTION_GENERATOR_CONTEXT_HISTORY_PATH,
    QUESTION_GENERATOR_CONTEXT_PATH,
    QUESTION_REPETITIONS_PER_AGENT,
)
from features.vabanque_engine_v2.data import (
    AnswerTypePromptContext,
    load_answer_class_distribution,
)
from features.vabanque_engine_v2.question_generation import (
    build_agent_message,
)
from features.vabanque_engine_v2.question_log import (
    append_question_generation_log,
)
from shared.config import PROJECT_DIR
from shared.openai_ui import read_ai_settings, render_openai_settings


_AGENT_COUNT = 5
_SETTINGS_KEY_PREFIX = "vabanque_engine_v2_question_generator"
_CATEGORY_CONTEXT_KEY = f"{_SETTINGS_KEY_PREFIX}_category_context"
_MAIN_CATEGORY_ID_KEY = f"{_SETTINGS_KEY_PREFIX}_main_category_id"
_TYPE_GROUPS_KEY = f"{_SETTINGS_KEY_PREFIX}_type_groups"
_TYPE_DRAWS_KEY = f"{_SETTINGS_KEY_PREFIX}_type_draws"
_CATEGORY_BRIEF_KEY = f"{_SETTINGS_KEY_PREFIX}_category_brief"
_AVOID_KEY = f"{_SETTINGS_KEY_PREFIX}_avoid"
_FORBIDDEN_ANSWERS_KEY = f"{_SETTINGS_KEY_PREFIX}_forbidden_answers"
_FORBIDDEN_CATEGORIES_KEY = (
    f"{_SETTINGS_KEY_PREFIX}_forbidden_categories"
)
_PENDING_TYPES_KEY = f"{_SETTINGS_KEY_PREFIX}_pending_types"
_SIMILARITY_CATEGORY_PATH_KEY = (
    f"{_SETTINGS_KEY_PREFIX}_similarity_category_path"
)
_SIMILAR_CATEGORIES_KEY = f"{_SETTINGS_KEY_PREFIX}_similar_categories"
_SIMILARITY_CHECKED_PATH_KEY = (
    f"{_SETTINGS_KEY_PREFIX}_similarity_checked_path"
)
_SIMILARITY_ERROR_KEY = f"{_SETTINGS_KEY_PREFIX}_similarity_error"
_SIMILARITY_EXPANDED_KEY = f"{_SETTINGS_KEY_PREFIX}_similarity_expanded"
_CALIBRATIONS_KEY_PREFIX = f"{_SETTINGS_KEY_PREFIX}_calibrations"
_PREVIOUS_QUESTIONS_KEY_PREFIX = f"{_SETTINGS_KEY_PREFIX}_previous_questions"
_REPETITIONS_COMPLETED_KEY_PREFIX = (
    f"{_SETTINGS_KEY_PREFIX}_repetitions_completed"
)
_CHAIN_SENT_KEY_PREFIX = f"{_SETTINGS_KEY_PREFIX}_chain_sent"
_SERIES_ID_KEY = f"{_SETTINGS_KEY_PREFIX}_series_id"
_ERROR_KEY = f"{_SETTINGS_KEY_PREFIX}_error"
_PREVIOUS_QUESTIONS_MODE_KEY = (
    f"{_SETTINGS_KEY_PREFIX}_previous_questions_mode"
)
_CONTEXT_VALUE_KEY = f"{_SETTINGS_KEY_PREFIX}_context_value"
_CONTEXT_INITIALIZED_KEY = f"{_SETTINGS_KEY_PREFIX}_context_initialized"
_DEFAULT_CONTEXT_KEY = f"{_SETTINGS_KEY_PREFIX}_default_context"
_CONTEXT_HISTORY_ERROR_KEY = f"{_SETTINGS_KEY_PREFIX}_context_history_error"
_CONTEXT_UPDATE_STATUS_KEY = f"{_SETTINGS_KEY_PREFIX}_context_update_status"
_CONTEXT_RESTORE_PENDING_KEY = (
    f"{_SETTINGS_KEY_PREFIX}_context_restore_pending"
)
_CONTEXT_VERSION_KEY_PREFIX = (
    f"{_SETTINGS_KEY_PREFIX}_context_version_content"
)
_PROMPT_HISTORY_DIRECTORY = PROJECT_DIR / ".data"


@dataclass(frozen=True)
class PendingQuestionTypes:
    category_context: AnswerTypePromptContext
    main_category_id: str
    groups: tuple[GeneratedAnswerTypeGroup, ...]
    draws: tuple[DrawnAnswerType, ...]
    category_brief: str
    avoid: tuple[str, ...]


def initialize_max_output_token_defaults(key_prefix: str) -> None:
    version_key = f"{key_prefix}_max_output_token_default_version"
    if st.session_state.get(version_key) == 1:
        return

    for token_setting in ("max_tokens", "anthropic_max_tokens"):
        for key in (
            f"{key_prefix}_{token_setting}",
            f"{key_prefix}_kept_{token_setting}",
        ):
            if st.session_state.get(key) == 1200:
                st.session_state[key] = 1500
    st.session_state[version_key] = 1


def send_types_to_question_generator(
    category_context: AnswerTypePromptContext,
    main_category_id: str,
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    draws: tuple[DrawnAnswerType, ...],
    *,
    category_brief: str = "",
    avoid: tuple[str, ...] = (),
    forbidden_answers: tuple[str, ...] = (),
    forbidden_categories: tuple[ForbiddenCategoryRecord, ...] = (),
) -> None:
    _validate_types_for_question_generator(
        main_category_id,
        groups,
        draws,
    )
    forbidden_categories = normalize_forbidden_categories(
        forbidden_categories
    )

    sampled_ladders = tuple(
        sample_calibration_references(main_category_id)
        for _ in range(_AGENT_COUNT)
    )
    st.session_state[_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state[_MAIN_CATEGORY_ID_KEY] = main_category_id
    st.session_state[_TYPE_GROUPS_KEY] = groups
    st.session_state[_TYPE_DRAWS_KEY] = draws
    st.session_state[_CATEGORY_BRIEF_KEY] = category_brief
    st.session_state[_AVOID_KEY] = avoid
    st.session_state[_FORBIDDEN_ANSWERS_KEY] = forbidden_answers
    st.session_state[_FORBIDDEN_CATEGORIES_KEY] = forbidden_categories
    st.session_state[_SERIES_ID_KEY] = uuid4().hex
    st.session_state[_PREVIOUS_QUESTIONS_MODE_KEY] = st.session_state.get(
        _PREVIOUS_QUESTIONS_MODE_KEY,
        DEFAULT_PREVIOUS_QUESTIONS_MODE,
    )
    for question_number, ladders in enumerate(sampled_ladders, start=1):
        st.session_state[
            _CALIBRATIONS_KEY_PREFIX + f"_{question_number}"
        ] = ladders
        st.session_state[
            _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{question_number}"
        ] = ()
        st.session_state[
            _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{question_number}"
        ] = 0
        st.session_state[_CHAIN_SENT_KEY_PREFIX + f"_{question_number}"] = False
        st.session_state[
            f"{_agent_key_prefix(question_number)}_input_draft"
        ] = _agent_message(question_number)
        st.session_state.pop(
            f"{_agent_key_prefix(question_number)}_messages",
            None,
        )
        st.session_state.pop(
            f"{_agent_key_prefix(question_number)}_error",
            None,
        )
    st.session_state.pop(_ERROR_KEY, None)


def queue_types_for_question_generator(
    category_context: AnswerTypePromptContext,
    main_category_id: str,
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    draws: tuple[DrawnAnswerType, ...],
    *,
    category_brief: str = "",
    avoid: tuple[str, ...] = (),
) -> None:
    _validate_types_for_question_generator(
        main_category_id,
        groups,
        draws,
    )
    clear_generator_state(clear_similarity=False)
    st.session_state[_PENDING_TYPES_KEY] = PendingQuestionTypes(
        category_context=category_context,
        main_category_id=main_category_id,
        groups=groups,
        draws=draws,
        category_brief=category_brief,
        avoid=avoid,
    )
    st.session_state.pop(_SIMILARITY_ERROR_KEY, None)


def set_similarity_category_path(
    category_path: str,
    *,
    force_reload: bool = False,
) -> None:
    category_name = leaf_category_name(category_path)
    if not category_name:
        raise ValueError("A category path is required.")
    if (
        st.session_state.get(_SIMILARITY_CATEGORY_PATH_KEY) == category_name
        and not force_reload
    ):
        return
    st.session_state[_SIMILARITY_CATEGORY_PATH_KEY] = category_name
    for key in (
        _SIMILAR_CATEGORIES_KEY,
        _SIMILARITY_CHECKED_PATH_KEY,
        _SIMILARITY_ERROR_KEY,
        _FORBIDDEN_CATEGORIES_KEY,
    ):
        st.session_state.pop(key, None)
    if force_reload:
        st.session_state[_SIMILARITY_EXPANDED_KEY] = True
    else:
        st.session_state.pop(_SIMILARITY_EXPANDED_KEY, None)


def collect_token_usage_records() -> tuple[dict[str, object], ...]:
    usage_records: list[dict[str, object]] = []
    for question_number in range(1, _AGENT_COUNT + 1):
        messages = st.session_state.get(
            f"{_agent_key_prefix(question_number)}_messages",
            (),
        )
        if not isinstance(messages, (list, tuple)):
            continue
        usage_records.extend(
            message["usage"]
            for message in messages
            if isinstance(message, dict)
            and isinstance(message.get("usage"), dict)
        )
    return tuple(usage_records)


def collect_forbidden_categories() -> tuple[ForbiddenCategoryRecord, ...]:
    records = st.session_state.get(_FORBIDDEN_CATEGORIES_KEY, ())
    if not isinstance(records, (list, tuple)):
        raise ValueError("Saved forbidden-category state is invalid.")
    if any(
        not isinstance(record, ForbiddenCategoryRecord)
        for record in records
    ):
        raise ValueError("Saved forbidden-category state is invalid.")
    return tuple(records)


def render_forbidden_answer_step() -> None:
    category_name = st.session_state.get(_SIMILARITY_CATEGORY_PATH_KEY)
    if not isinstance(category_name, str) or not category_name.strip():
        return
    pending = st.session_state.get(_PENDING_TYPES_KEY)

    with st.expander(
        "Add Forbidden Questions",
        expanded=bool(st.session_state.get(_SIMILARITY_EXPANDED_KEY, False)),
    ):
        st.button(
            f'Porównaj Kategorię "{category_name}" '
            "z istniejącą bazą danych",
            key=f"{_SETTINGS_KEY_PREFIX}_compare_saved_categories",
            use_container_width=True,
            on_click=_compare_saved_category,
            args=(category_name,),
        )

        error = st.session_state.get(_SIMILARITY_ERROR_KEY)
        if error:
            st.error(error)

        checked_path = st.session_state.get(_SIMILARITY_CHECKED_PATH_KEY)
        if checked_path != category_name:
            return

        matches = st.session_state.get(_SIMILAR_CATEGORIES_KEY, ())
        if matches:
            for match in matches:
                with st.expander(
                    f"{leaf_category_name(match.category_path)} · "
                    f"{match.similarity:.3f}",
                    expanded=False,
                ):
                    st.write("Odpowiedzi:")
                    for answer in match.answers:
                        st.markdown(f"- {answer}")
        else:
            st.info("Nie znaleziono podobnych kategorii.")

        if not isinstance(pending, PendingQuestionTypes):
            return
        if st.button(
            "Wyślij do agentów generujących pytania",
            key=f"{_SETTINGS_KEY_PREFIX}_send_types_to_agents",
            type="primary",
            use_container_width=True,
        ):
            try:
                send_types_to_question_generator(
                    pending.category_context,
                    pending.main_category_id,
                    pending.groups,
                    pending.draws,
                    category_brief=pending.category_brief,
                    avoid=pending.avoid,
                    forbidden_answers=forbidden_answers_from_matches(
                        matches,
                    ),
                    forbidden_categories=tuple(
                        ForbiddenCategoryRecord(
                            category_path=match.category_path,
                            similarity=match.similarity,
                            answers=match.answers,
                        )
                        for match in matches
                    ),
                )
            except (OSError, sqlite3.Error, ValueError) as error:
                st.error(
                    "Types could not be sent to the question agents: "
                    f"{error}"
                )
            else:
                st.session_state.pop(_PENDING_TYPES_KEY, None)
                st.session_state.pop(_SIMILAR_CATEGORIES_KEY, None)
                st.session_state.pop(_SIMILARITY_CHECKED_PATH_KEY, None)
                st.session_state.pop(_SIMILARITY_ERROR_KEY, None)
                st.success("Types were sent to the question agents.")


def _compare_saved_category(category_name: str) -> None:
    st.session_state[_SIMILARITY_EXPANDED_KEY] = True
    st.session_state.pop(_SIMILAR_CATEGORIES_KEY, None)
    st.session_state.pop(_SIMILARITY_CHECKED_PATH_KEY, None)
    st.session_state.pop(_FORBIDDEN_CATEGORIES_KEY, None)
    try:
        matches = find_similar_categories(category_name)
    except (OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_SIMILARITY_ERROR_KEY] = (
            f"Could not compare the category with saved history: {error}"
        )
    else:
        st.session_state[_SIMILAR_CATEGORIES_KEY] = matches
        st.session_state[_SIMILARITY_CHECKED_PATH_KEY] = category_name
        st.session_state.pop(_SIMILARITY_ERROR_KEY, None)


def _validate_types_for_question_generator(
    main_category_id: str,
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    draws: tuple[DrawnAnswerType, ...],
) -> None:
    if not main_category_id.strip():
        raise ValueError("A level-1 category ID is required.")
    if not groups:
        raise ValueError("Generate answer-type groups before sending types.")
    if len(draws) != _AGENT_COUNT or any(
        not isinstance(draw, DrawnAnswerType) for draw in draws
    ):
        raise ValueError("Exactly five answer types must be drawn.")


def clear_generator_state(*, clear_similarity: bool = True) -> None:
    keys = (
        _CATEGORY_CONTEXT_KEY,
        _MAIN_CATEGORY_ID_KEY,
        _TYPE_GROUPS_KEY,
        _TYPE_DRAWS_KEY,
        _CATEGORY_BRIEF_KEY,
        _AVOID_KEY,
        _FORBIDDEN_ANSWERS_KEY,
        _FORBIDDEN_CATEGORIES_KEY,
        _PENDING_TYPES_KEY,
        _SERIES_ID_KEY,
        _ERROR_KEY,
    )
    if clear_similarity:
        keys += (
            _SIMILARITY_CATEGORY_PATH_KEY,
            _SIMILAR_CATEGORIES_KEY,
            _SIMILARITY_CHECKED_PATH_KEY,
            _SIMILARITY_ERROR_KEY,
            _SIMILARITY_EXPANDED_KEY,
        )
    for key in keys:
        st.session_state.pop(key, None)
    for question_number in range(1, _AGENT_COUNT + 1):
        for key in (
            _CALIBRATIONS_KEY_PREFIX + f"_{question_number}",
            _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{question_number}",
            _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{question_number}",
            _CHAIN_SENT_KEY_PREFIX + f"_{question_number}",
        ):
            st.session_state.pop(key, None)
        key_prefix = _agent_key_prefix(question_number)
        for suffix in (
            "messages",
            "input_draft",
            "send_message_pending",
            "send_to_next_pending",
            "reset_prompt_pending",
            "error",
        ):
            st.session_state.pop(f"{key_prefix}_{suffix}", None)


def render() -> None:
    category_context = st.session_state.get(_CATEGORY_CONTEXT_KEY)
    initialize_max_output_token_defaults(_SETTINGS_KEY_PREFIX)
    _initialise_model_context()
    with st.expander(
        "Question Generator GPT",
        expanded=bool(st.session_state.get(_expanded_key())),
    ):
        st.caption(
            "Five agents share the V2 system-context prefix and model "
            "settings. Each agent has its own prompt history and conversation."
        )
        st.caption(
            "The shared Model Context is sent first as system instructions; "
            "category-specific details stay in each agent's user message."
        )
        error = st.session_state.pop(_ERROR_KEY, None)
        if error:
            st.error(error)
        _render_model_context_update_status()

        (
            model,
            max_output_tokens,
            reasoning_effort,
            verbosity,
            extra_instructions,
            model_context,
            _,
        ) = render_openai_settings(
            key_prefix=_SETTINGS_KEY_PREFIX,
            default_instructions="",
            default_context=st.session_state.get(_DEFAULT_CONTEXT_KEY, ""),
            render_chat=lambda _: None,
            default_max_output_tokens=1500,
            default_anthropic_max_output_tokens=1500,
            default_prompt_cache_mode="implicit",
            context_instructions_stacked=True,
            on_model_context_change=_remember_model_context,
            on_update_model_context=_update_model_context_version,
        )
        system_prefix = model_context.strip()
        if extra_instructions.strip():
            system_prefix = (
                f"{system_prefix}\n\n{extra_instructions.strip()}"
                if system_prefix
                else extra_instructions.strip()
            )
        ai = read_ai_settings(
            _SETTINGS_KEY_PREFIX,
            default_prompt_cache_mode="implicit",
        )
        settings = OpenAIChatSettings(
            model=model,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            verbosity=verbosity,
            prompt_cache_mode=ai.prompt_cache_mode,
            instructions=system_prefix,
            context_message="",
            thinking_enabled=ai.thinking_enabled,
            history_turns=ai.history_turns,
        )

        if not model_context.strip():
            st.error(
                "The shared V2 Question Generator system context is empty. "
                "Restore or enter a non-empty Model context before generating."
            )

        draws = st.session_state.get(_TYPE_DRAWS_KEY, ())
        has_answer_types = (
            isinstance(category_context, AnswerTypePromptContext)
            and isinstance(draws, (list, tuple))
            and len(draws) == _AGENT_COUNT
            and all(isinstance(draw, DrawnAnswerType) for draw in draws)
        )
        can_generate = has_answer_types and bool(model_context.strip())
        if not has_answer_types:
            st.info(
                "The five question agents are ready. Draw and send the "
                "answer types above to prepare their prompts."
            )
        elif isinstance(category_context, AnswerTypePromptContext):
            st.selectbox(
                "Previous questions detail",
                options=PREVIOUS_QUESTIONS_MODES,
                key=_PREVIOUS_QUESTIONS_MODE_KEY,
                format_func=lambda value: (
                    "Answers and short topics"
                    if value == "answers_only"
                    else "Full previous questions"
                ),
                on_change=_refresh_agent_prompts,
                help=(
                    "The default sends only answers and short topics. The "
                    "first agent always receives no previous-question section."
                ),
            )
            st.caption(
                f"Mode {QUESTION_GENERATION_MODE} · "
                f"{QUESTION_REPETITIONS_PER_AGENT} response(s) per agent."
            )
            st.caption(f"Category: {category_context.domain_path}")

        question_columns = st.columns(_AGENT_COUNT, gap="small")
        for question_number, column in enumerate(
            question_columns,
            start=1,
        ):
            key_prefix = _agent_key_prefix(question_number)
            history_path = _prompt_history_path(question_number)
            with column:
                render_free_chat(
                    title=f"Question {question_number}/5",
                    key_prefix=key_prefix,
                    default_prompt=_agent_message(question_number),
                    default_context="",
                    default_instructions="",
                    history_path=history_path,
                    history_title=f"V2 Question {question_number}/5",
                    settings=settings,
                    compact_title=True,
                    show_send_button=can_generate,
                    show_user_messages=False,
                    on_clear_conversation=partial(
                        _clear_agent_history,
                        question_number,
                        history_path,
                    ),
                    on_send_to_next=(
                        partial(_send_questions_to_next_bot, question_number)
                        if question_number < _AGENT_COUNT
                        else None
                    ),
                    on_response=partial(
                        _handle_agent_response,
                        question_number,
                    ),
                )
                if question_number == _AGENT_COUNT:
                    _render_context_versions()


def _initialise_model_context() -> None:
    context_key = f"{_SETTINGS_KEY_PREFIX}_model_context"
    context_was_present = context_key in st.session_state
    existing_context = st.session_state.get(context_key, "")
    if not isinstance(existing_context, str):
        existing_context = ""

    pending_context = st.session_state.pop(
        _CONTEXT_RESTORE_PENDING_KEY,
        None,
    )
    try:
        default_context = QUESTION_GENERATOR_CONTEXT_PATH.read_text(
            encoding="utf-8"
        )
        if not default_context.strip():
            raise ValueError(
                "The default V2 Question Generator context is empty."
            )
        history = load_model_context_history(
            QUESTION_GENERATOR_CONTEXT_HISTORY_PATH
        )
        if not history.versions:
            add_model_context_version(
                default_context,
                QUESTION_GENERATOR_CONTEXT_HISTORY_PATH,
            )
            history = load_model_context_history(
                QUESTION_GENERATOR_CONTEXT_HISTORY_PATH
            )

        if pending_context is not None:
            active_context = pending_context
            st.session_state[
                f"{_SETTINGS_KEY_PREFIX}_context_expanded"
            ] = True
            st.session_state[_CONTEXT_INITIALIZED_KEY] = True
        elif not st.session_state.get(_CONTEXT_INITIALIZED_KEY):
            active_context = history.versions[-1].content
            st.session_state[_CONTEXT_INITIALIZED_KEY] = True
        elif not context_was_present:
            active_context = st.session_state.get(
                _CONTEXT_VALUE_KEY,
                history.versions[-1].content,
            )
        elif _CONTEXT_VALUE_KEY not in st.session_state:
            active_context = existing_context
            if active_context != history.versions[-1].content:
                add_model_context_version(
                    active_context,
                    QUESTION_GENERATOR_CONTEXT_HISTORY_PATH,
                )
        else:
            active_context = st.session_state[_CONTEXT_VALUE_KEY]

        st.session_state[_DEFAULT_CONTEXT_KEY] = default_context
        st.session_state[context_key] = active_context
        st.session_state[_CONTEXT_VALUE_KEY] = active_context
        st.session_state.pop(_CONTEXT_HISTORY_ERROR_KEY, None)
    except (OSError, ValueError) as error:
        st.session_state[_CONTEXT_HISTORY_ERROR_KEY] = str(error)
        st.session_state.setdefault(context_key, existing_context)
        st.session_state.setdefault(_CONTEXT_VALUE_KEY, existing_context)
        st.session_state.setdefault(_DEFAULT_CONTEXT_KEY, existing_context)


def _remember_model_context() -> None:
    st.session_state[_CONTEXT_VALUE_KEY] = st.session_state.get(
        f"{_SETTINGS_KEY_PREFIX}_model_context",
        "",
    )


def _update_model_context_version() -> None:
    content = st.session_state.get(
        f"{_SETTINGS_KEY_PREFIX}_model_context"
    )
    if not isinstance(content, str):
        st.session_state[_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(
            content,
            QUESTION_GENERATOR_CONTEXT_HISTORY_PATH,
        )
    except (OSError, ValueError) as error:
        st.session_state[_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            f"Could not save Model Context version: {error}",
        )
        return

    st.session_state[_CONTEXT_VALUE_KEY] = content
    st.session_state.pop(_CONTEXT_HISTORY_ERROR_KEY, None)
    message = (
        f"Saved Model Context version {version.version}."
        if was_created
        else f"This Model Context is already saved as version "
        f"{version.version}."
    )
    st.session_state[_CONTEXT_UPDATE_STATUS_KEY] = ("success", message)


def _render_model_context_update_status() -> None:
    history_error = st.session_state.get(_CONTEXT_HISTORY_ERROR_KEY)
    if history_error:
        st.error(f"Could not load Model Context version history: {history_error}")
    status = st.session_state.pop(_CONTEXT_UPDATE_STATUS_KEY, None)
    if status is not None:
        status_type, message = status
        if status_type == "error":
            st.error(message)
        else:
            st.success(message)


def _render_context_versions() -> None:
    with st.sidebar.expander(
        "Questions Generator Context Versions (v2)",
        expanded=False,
    ):
        try:
            history = load_model_context_history(
                QUESTION_GENERATOR_CONTEXT_HISTORY_PATH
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
                    f"{_SETTINGS_KEY_PREFIX}_open_context_version_"
                    f"{version.version}"
                ),
                use_container_width=True,
            ):
                _show_context_version(version)


@st.dialog("V2 Question Generator Model Context version", width="large")
def _show_context_version(version: ModelContextVersion) -> None:
    st.caption(f"Version {version.version} · {version.updated_at} UTC")
    st.text_area(
        "Saved Model Context",
        value=version.content,
        height=400,
        disabled=True,
        key=f"{_CONTEXT_VERSION_KEY_PREFIX}_{version.version}",
    )
    st.caption(
        "Restore this version to the V2 Question Generator Model Context. "
        "Save it as a new version with “Update model Context”."
    )
    st.button(
        "Restore this version",
        key=f"{_SETTINGS_KEY_PREFIX}_restore_context_version_{version.version}",
        on_click=_queue_context_restore,
        args=(version.content,),
        use_container_width=True,
    )


def _queue_context_restore(content: str) -> None:
    st.session_state[_CONTEXT_RESTORE_PENDING_KEY] = content
    st.rerun()


def _refresh_agent_prompts() -> None:
    if not isinstance(
        st.session_state.get(_CATEGORY_CONTEXT_KEY),
        AnswerTypePromptContext,
    ):
        return
    for question_number in range(1, _AGENT_COUNT + 1):
        st.session_state[
            f"{_agent_key_prefix(question_number)}_input_draft"
        ] = _agent_message(question_number)


def _agent_message(question_number: int) -> str:
    context = st.session_state.get(_CATEGORY_CONTEXT_KEY)
    draws = st.session_state.get(_TYPE_DRAWS_KEY, ())
    if (
        not isinstance(context, AnswerTypePromptContext)
        or not isinstance(draws, (list, tuple))
        or len(draws) != _AGENT_COUNT
    ):
        return ""
    draw = draws[question_number - 1]
    if not isinstance(draw, DrawnAnswerType):
        return ""
    previous_questions = st.session_state.get(
        _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{question_number}",
        (),
    )
    mode = st.session_state.get(
        _PREVIOUS_QUESTIONS_MODE_KEY,
        DEFAULT_PREVIOUS_QUESTIONS_MODE,
    )
    calibrations = st.session_state.get(
        _CALIBRATIONS_KEY_PREFIX + f"_{question_number}"
    )
    category_brief = st.session_state.get(_CATEGORY_BRIEF_KEY, "")
    avoid = st.session_state.get(_AVOID_KEY, ())
    forbidden_answers = st.session_state.get(
        _FORBIDDEN_ANSWERS_KEY,
        (),
    )
    return build_agent_message(
        question_number,
        generated_category=context.category_name,
        hierarchy=context.domain_path,
        selected_level=context.hierarchy_level,
        category_brief=(
            category_brief if isinstance(category_brief, str) else ""
        ),
        avoid=avoid if isinstance(avoid, (list, tuple)) else (),
        forbidden_answers=(
            forbidden_answers
            if isinstance(forbidden_answers, (list, tuple))
            else ()
        ),
        perspective=draw.group_name,
        answer_type=draw.type,
        answer_shape=draw.answer_shape,
        calibration_ladders=(
            calibrations
            if isinstance(calibrations, (list, tuple))
            else None
        ),
        previous_questions=(
            previous_questions
            if isinstance(previous_questions, (list, tuple))
            else ()
        ),
        previous_questions_mode=(
            mode if isinstance(mode, str) else DEFAULT_PREVIOUS_QUESTIONS_MODE
        ),
    )


def _handle_agent_response(question_number: int, content: str) -> None:
    key_prefix = _agent_key_prefix(question_number)
    context = st.session_state.get(_CATEGORY_CONTEXT_KEY)
    draws = st.session_state.get(_TYPE_DRAWS_KEY, ())
    calibrations = st.session_state.get(
        _CALIBRATIONS_KEY_PREFIX + f"_{question_number}",
        (),
    )
    if not isinstance(context, AnswerTypePromptContext):
        st.session_state[_ERROR_KEY] = (
            "The category context was cleared before the response completed."
        )
        return
    try:
        question = parse_generated_question(content, question_number)
    except ValueError as error:
        st.session_state[_ERROR_KEY] = str(error)
    else:
        draw = draws[question_number - 1]
        if not isinstance(draw, DrawnAnswerType):
            st.session_state[_ERROR_KEY] = (
                "Could not find the drawn perspective and answer type."
            )
        else:
            try:
                distribution = (
                    dict(context.answer_class_distribution)
                    if context.answer_class_distribution
                    else load_answer_class_distribution(context.domain_id)
                )
                answer_class = _matching_answer_class(
                    draw.type,
                    distribution,
                )
                append_question_generation_log(
                    {
                        "domain_id": context.domain_id,
                        "mode": QUESTION_GENERATION_MODE,
                        "perspective": draw.group_name,
                        "answer_type": draw.type,
                        "answer_form": draw.form,
                        "answer_class": answer_class,
                        "difficulty": question_number,
                        "calibration_domain_ids": [
                            ladder.main_category_id
                            for ladder in calibrations
                            if isinstance(ladder, CalibrationReference)
                            and ladder.main_category_id is not None
                        ],
                        "calibration_root_labels": [
                            ladder.level_1_hierarchy
                            for ladder in calibrations
                            if isinstance(ladder, CalibrationReference)
                        ],
                        "series_id": st.session_state.get(_SERIES_ID_KEY),
                        "clue": question.clue,
                        "answer": question.answer,
                    },
                    QUESTION_GENERATION_LOG_PATH,
                )
                st.session_state.pop(_ERROR_KEY, None)
            except (OSError, ValueError, sqlite3.Error) as error:
                st.session_state[_ERROR_KEY] = (
                    f"The question was generated but could not be logged: "
                    f"{error}"
                )

    st.session_state[_expanded_key()] = True
    completed_key = (
        _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{question_number}"
    )
    completed = int(st.session_state.get(completed_key, 0)) + 1
    st.session_state[completed_key] = completed
    if completed < QUESTION_REPETITIONS_PER_AGENT:
        try:
            st.session_state[
                _CALIBRATIONS_KEY_PREFIX + f"_{question_number}"
            ] = sample_calibration_references(
                st.session_state[_MAIN_CATEGORY_ID_KEY]
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            st.session_state[_ERROR_KEY] = (
                f"Could not sample calibration references for the next "
                f"response: {error}"
            )
            return
        st.session_state[f"{key_prefix}_send_message_pending"] = True


def _send_questions_to_next_bot(question_number: int) -> None:
    if question_number >= _AGENT_COUNT:
        return
    completed = st.session_state.get(
        _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{question_number}",
        0,
    )
    if completed < QUESTION_REPETITIONS_PER_AGENT:
        st.session_state[_ERROR_KEY] = (
            "Wait for this agent's configured repetitions to finish before "
            "sending its questions to the next agent."
        )
        return
    if st.session_state.get(_CHAIN_SENT_KEY_PREFIX + f"_{question_number}"):
        st.session_state[_ERROR_KEY] = (
            "This agent's questions have already been sent to the next agent."
        )
        return

    messages = st.session_state.get(
        f"{_agent_key_prefix(question_number)}_messages",
        (),
    )
    previous_questions = list(
        st.session_state.get(
            _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{question_number}",
            (),
        )
    )
    new_question_count = 0
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        try:
            question = parse_generated_question(content, question_number)
        except ValueError as error:
            st.session_state[_ERROR_KEY] = (
                f"Cannot send invalid Question {question_number}/5 output: "
                f"{error}"
            )
            return
        draw = st.session_state[_TYPE_DRAWS_KEY][question_number - 1]
        if not isinstance(draw, DrawnAnswerType):
            st.session_state[_ERROR_KEY] = (
                "Could not find the drawn answer type to pass onward."
            )
            return
        previous_questions.append(
            {
                "topic": draw.type,
                "clue": question.clue,
                "answer": question.answer,
            }
        )
        new_question_count += 1

    if not new_question_count:
        st.session_state[_ERROR_KEY] = (
            f"Question {question_number}/5 has no completed response to pass."
        )
        return

    next_question_number = question_number + 1
    try:
        calibrations = sample_calibration_references(
            st.session_state[_MAIN_CATEGORY_ID_KEY]
        )
    except (OSError, ValueError, sqlite3.Error) as error:
        st.session_state[_ERROR_KEY] = (
            f"Could not sample calibration references for Question "
            f"{next_question_number}/5: {error}"
        )
        return

    st.session_state[
        _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{next_question_number}"
    ] = tuple(previous_questions)
    st.session_state[
        _CALIBRATIONS_KEY_PREFIX + f"_{next_question_number}"
    ] = calibrations
    st.session_state[
        _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{next_question_number}"
    ] = 0
    st.session_state[
        _CHAIN_SENT_KEY_PREFIX + f"_{question_number}"
    ] = True
    next_key_prefix = _agent_key_prefix(next_question_number)
    st.session_state[
        f"{next_key_prefix}_input_draft"
    ] = _agent_message(next_question_number)
    st.session_state[f"{next_key_prefix}_send_to_next_pending"] = True
    st.session_state.pop(_ERROR_KEY, None)


def _clear_agent_history(
    question_number: int,
    history_path: Path,
) -> None:
    clear_prompt_history(history_path)
    for current_number in range(question_number, _AGENT_COUNT + 1):
        st.session_state.pop(
            _PREVIOUS_QUESTIONS_KEY_PREFIX + f"_{current_number}",
            None,
        )
        st.session_state.pop(
            _REPETITIONS_COMPLETED_KEY_PREFIX + f"_{current_number}",
            None,
        )
        st.session_state.pop(
            _CHAIN_SENT_KEY_PREFIX + f"_{current_number}",
            None,
        )
        if current_number != question_number:
            st.session_state.pop(
                f"{_agent_key_prefix(current_number)}_messages",
                None,
            )
    st.session_state.pop(_ERROR_KEY, None)


def _matching_answer_class(
    answer_type: str,
    distribution: dict[str, float],
) -> str | None:
    normalized = answer_type.strip().casefold()
    return next(
        (
            class_name
            for class_name in distribution
            if class_name.casefold() == normalized
        ),
        None,
    )


def _agent_key_prefix(question_number: int) -> str:
    return (
        f"{_SETTINGS_KEY_PREFIX}_agent_{question_number}_of_5"
    )


def _prompt_history_path(question_number: int) -> Path:
    return _PROMPT_HISTORY_DIRECTORY / (
        f"vabanque_engine_v2_question_{question_number}_of_5_prompts.json"
    )


def _expanded_key() -> str:
    return f"{_SETTINGS_KEY_PREFIX}_expanded"
