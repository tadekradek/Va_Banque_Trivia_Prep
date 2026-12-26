from __future__ import annotations

from collections.abc import Callable
import sqlite3

import streamlit as st

from features.free_chat.ui import (
    OpenAIChatSettings,
    render as render_free_chat,
)
from features.vabanque_engine.context_history import (
    ModelContextVersion,
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2.custom_category import (
    build_custom_category_prompt,
    parse_custom_category_response,
    sample_custom_category_examples,
)
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2.question_generator_ui import (
    initialize_max_output_token_defaults,
)
from features.vabanque_engine_v2.config import (
    CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH,
    CUSTOM_CATEGORY_MODEL_CONTEXT_PATH,
    CUSTOM_CATEGORY_PROMPT_HISTORY_PATH,
)
from shared.openai_ui import (
    read_ai_settings,
    render_openai_settings,
    render_token_cost_summary,
    render_token_usage,
)


_SETTINGS_KEY_PREFIX = "vabanque_engine_v2_custom_category_generator"
_EXPANDED_KEY = f"{_SETTINGS_KEY_PREFIX}_expanded"
_CATEGORY_TITLE_KEY = f"{_SETTINGS_KEY_PREFIX}_category_title"
_CATEGORY_CONTEXT_KEY = f"{_SETTINGS_KEY_PREFIX}_category_context"
_ERROR_KEY = f"{_SETTINGS_KEY_PREFIX}_error"
_CONTEXT_VALUE_KEY = f"{_SETTINGS_KEY_PREFIX}_context_value"
_CONTEXT_INITIALIZED_KEY = f"{_SETTINGS_KEY_PREFIX}_context_initialized"
_DEFAULT_CONTEXT_KEY = f"{_SETTINGS_KEY_PREFIX}_default_context"
_CONTEXT_HISTORY_ERROR_KEY = f"{_SETTINGS_KEY_PREFIX}_context_history_error"
_CONTEXT_UPDATE_STATUS_KEY = f"{_SETTINGS_KEY_PREFIX}_context_update_status"
_CONTEXT_RESTORE_PENDING_KEY = f"{_SETTINGS_KEY_PREFIX}_context_restore_pending"
_SUBMITTED_TITLE_KEY = f"{_SETTINGS_KEY_PREFIX}_submitted_title"
_DEFAULT_INSTRUCTIONS = (
    "Zwracaj wyłącznie poprawny JSON zgodny z podanym formatem. "
    "Nie dodawaj tekstu ani bloków kodu poza JSON-em."
)


def render(
    domains: tuple[Domain, ...],
    *,
    on_new_category: Callable[[], None],
    sent_category_context: AnswerTypePromptContext | None,
    sent_status: str | None,
    on_send_to_type_answer: Callable[
        [AnswerTypePromptContext, str],
        None,
    ],
) -> None:
    initialize_max_output_token_defaults(_SETTINGS_KEY_PREFIX)
    _initialise_model_context()

    with st.expander(
        "Custom category",
        expanded=bool(st.session_state.get(_EXPANDED_KEY, False)),
    ):
        _render_context_update_status()
        (
            model,
            max_output_tokens,
            reasoning_effort,
            verbosity,
            instructions,
            model_context,
            _,
        ) = render_openai_settings(
            key_prefix=_SETTINGS_KEY_PREFIX,
            default_instructions=_DEFAULT_INSTRUCTIONS,
            default_context=st.session_state.get(_DEFAULT_CONTEXT_KEY, ""),
            render_chat=lambda _: None,
            default_max_output_tokens=1500,
            default_anthropic_max_output_tokens=1500,
            on_model_context_change=_remember_model_context,
            on_update_model_context=_update_model_context_version,
        )
        ai = read_ai_settings(_SETTINGS_KEY_PREFIX)
        settings = OpenAIChatSettings(
            model=model,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            verbosity=verbosity,
            prompt_cache_mode=ai.prompt_cache_mode,
            instructions=instructions,
            context_message=model_context,
            thinking_enabled=ai.thinking_enabled,
            history_turns=ai.history_turns,
        )

        category_title = st.text_input(
            "Category title",
            key=_CATEGORY_TITLE_KEY,
            max_chars=500,
            placeholder="For example: Rivers of France",
        )
        st.button(
            "Send category and examples to generator",
            key=f"{_SETTINGS_KEY_PREFIX}_send",
            type="primary",
            disabled=not category_title.strip() or not model_context.strip(),
            on_click=_start_category_request,
            args=(category_title, on_new_category),
        )

        if not model_context.strip():
            st.error(
                "The Custom Category Model Context is empty. Restore or enter "
                "a non-empty context before sending a category."
            )
        error = st.session_state.get(_ERROR_KEY)
        if error:
            st.error(error)

        render_free_chat(
            title="Custom Category GPT",
            key_prefix=_SETTINGS_KEY_PREFIX,
            default_prompt="",
            default_context="",
            default_instructions="",
            history_path=CUSTOM_CATEGORY_PROMPT_HISTORY_PATH,
            history_title="V2 Custom Category generator",
            settings=settings,
            show_title=False,
            show_send_button=False,
            show_prompt_editor=False,
            show_user_messages=True,
            on_response=_store_custom_category_response,
            on_clear_conversation=_clear_custom_category_result,
        )
        _render_token_usage_summary()

        category_context = st.session_state.get(_CATEGORY_CONTEXT_KEY)
        if isinstance(category_context, AnswerTypePromptContext):
            submitted_title = st.session_state.get(_SUBMITTED_TITLE_KEY)
            current_title_matches = (
                isinstance(submitted_title, str)
                and submitted_title == category_title.strip()
            )
            main_category_id = _main_category_id(
                category_context,
                domains,
            )
            if not current_title_matches:
                st.caption(
                    "Send the current title to generate a matching category "
                    "before transferring it."
                )
            elif main_category_id is None:
                st.error(
                    "The generated level-1 category is missing from the V2 "
                    "category database, so it cannot be sent onward."
                )
            else:
                st.button(
                    "Send Category to Type of Answers Generator GPT and "
                    "Forbidden Questions",
                    key=f"{_SETTINGS_KEY_PREFIX}_send_to_type_answer",
                    on_click=_send_custom_category_to_type_answer,
                    args=(
                        on_send_to_type_answer,
                        category_context,
                        main_category_id,
                    ),
                    type="primary",
                )
                if (
                    sent_status
                    and sent_category_context == category_context
                ):
                    st.success(sent_status)

        _render_context_versions()


def _start_category_request(
    category_title: str,
    on_new_category: Callable[[], None],
) -> None:
    st.session_state[_EXPANDED_KEY] = True
    on_new_category()
    _queue_category_request(category_title)


def _send_custom_category_to_type_answer(
    on_send_to_type_answer: Callable[[AnswerTypePromptContext, str], None],
    category_context: AnswerTypePromptContext,
    main_category_id: str,
) -> None:
    st.session_state[_EXPANDED_KEY] = True
    on_send_to_type_answer(category_context, main_category_id)


def generation_settings(reasoning_effort: str) -> OpenAIChatSettings:
    _initialise_model_context()
    model_context = st.session_state.get(
        f"{_SETTINGS_KEY_PREFIX}_model_context",
        "",
    )
    if not isinstance(model_context, str) or not model_context.strip():
        raise ValueError(
            "The Custom Category Model Context is empty. Restore or enter "
            "a non-empty context before generating a round."
        )

    ai = read_ai_settings(_SETTINGS_KEY_PREFIX)
    return OpenAIChatSettings(
        model=ai.model,
        max_output_tokens=ai.max_output_tokens,
        reasoning_effort=reasoning_effort,
        verbosity=ai.verbosity,
        prompt_cache_mode=ai.prompt_cache_mode,
        instructions=st.session_state.get(
            f"{_SETTINGS_KEY_PREFIX}_instructions",
            _DEFAULT_INSTRUCTIONS,
        ),
        context_message=model_context,
        thinking_enabled=ai.thinking_enabled,
        history_turns=ai.history_turns,
    )


def collect_token_usage_records() -> tuple[dict[str, object], ...]:
    messages = st.session_state.get(f"{_SETTINGS_KEY_PREFIX}_messages", ())
    if not isinstance(messages, (list, tuple)):
        return ()
    return tuple(
        message["usage"]
        for message in messages
        if isinstance(message, dict)
        and isinstance(message.get("usage"), dict)
    )


def _queue_category_request(category_title: str) -> None:
    try:
        examples = sample_custom_category_examples()
        prompt = build_custom_category_prompt(category_title, examples)
    except (OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_ERROR_KEY] = (
            f"Could not prepare custom-category examples: {error}"
        )
        return

    st.session_state[f"{_SETTINGS_KEY_PREFIX}_input_draft"] = prompt
    st.session_state[f"{_SETTINGS_KEY_PREFIX}_send_message_pending"] = True
    st.session_state[f"{_SETTINGS_KEY_PREFIX}_messages"] = []
    st.session_state.pop(_CATEGORY_CONTEXT_KEY, None)
    st.session_state[_SUBMITTED_TITLE_KEY] = category_title.strip()
    st.session_state.pop(_ERROR_KEY, None)
    st.session_state.pop(f"{_SETTINGS_KEY_PREFIX}_error", None)


def _store_custom_category_response(content: str) -> None:
    try:
        category_context = parse_custom_category_response(content)
    except ValueError as error:
        st.session_state.pop(_CATEGORY_CONTEXT_KEY, None)
        st.session_state[_ERROR_KEY] = (
            f"The generated category cannot be transferred: {error}"
        )
        return
    st.session_state[_CATEGORY_CONTEXT_KEY] = category_context
    st.session_state.pop(_ERROR_KEY, None)


def _clear_custom_category_result() -> None:
    st.session_state.pop(_CATEGORY_CONTEXT_KEY, None)
    st.session_state.pop(_SUBMITTED_TITLE_KEY, None)
    st.session_state.pop(_ERROR_KEY, None)


def _main_category_id(
    category_context: AnswerTypePromptContext,
    domains: tuple[Domain, ...],
) -> str | None:
    main_category_name = category_context.level1_hierarchy.casefold()
    for domain in domains:
        if (
            domain.hierarchy_level == 1
            and domain.domain_name.strip().casefold() == main_category_name
        ):
            return domain.domain_id
    return None


def _render_token_usage_summary() -> None:
    messages = st.session_state.get(f"{_SETTINGS_KEY_PREFIX}_messages", ())
    if not isinstance(messages, (list, tuple)):
        return

    usage_records = [
        message["usage"]
        for message in messages
        if isinstance(message, dict) and isinstance(message.get("usage"), dict)
    ]
    if not usage_records:
        return

    st.markdown("**Token and cost usage**")
    for prompt_number, usage in enumerate(usage_records, start=1):
        output_token_limit = usage.get("output_token_limit")
        if not isinstance(output_token_limit, int):
            continue
        st.caption(f"Prompt {prompt_number}")
        render_token_usage(
            input_tokens=(
                usage.get("input_tokens")
                if isinstance(usage.get("input_tokens"), int)
                else None
            ),
            output_tokens=(
                usage.get("output_tokens")
                if isinstance(usage.get("output_tokens"), int)
                else None
            ),
            output_token_limit=output_token_limit,
            reasoning_tokens=(
                usage.get("reasoning_tokens")
                if isinstance(usage.get("reasoning_tokens"), int)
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
    render_token_cost_summary(usage_records)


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
        default_context = CUSTOM_CATEGORY_MODEL_CONTEXT_PATH.read_text(
            encoding="utf-8"
        )
        if not default_context.strip():
            raise ValueError(
                f"The default Custom Category context is empty: "
                f"{CUSTOM_CATEGORY_MODEL_CONTEXT_PATH}"
            )

        history = load_model_context_history(
            CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH
        )
        if not history.versions:
            add_model_context_version(
                default_context,
                CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH,
            )
            history = load_model_context_history(
                CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH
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
                    CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH,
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
    context_key = f"{_SETTINGS_KEY_PREFIX}_model_context"
    st.session_state[_CONTEXT_VALUE_KEY] = st.session_state.get(
        context_key,
        "",
    )


def _update_model_context_version() -> None:
    content = st.session_state.get(f"{_SETTINGS_KEY_PREFIX}_model_context")
    if not isinstance(content, str):
        st.session_state[_CONTEXT_UPDATE_STATUS_KEY] = (
            "error",
            "Could not save Model Context: invalid text.",
        )
        return
    try:
        version, was_created = add_model_context_version(
            content,
            CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH,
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
        else f"This Model Context is already saved as version {version.version}."
    )
    st.session_state[_CONTEXT_UPDATE_STATUS_KEY] = ("success", message)


def _render_context_update_status() -> None:
    history_error = st.session_state.get(_CONTEXT_HISTORY_ERROR_KEY)
    if history_error:
        st.error(f"Could not load Model Context version history: {history_error}")

    status = st.session_state.pop(_CONTEXT_UPDATE_STATUS_KEY, None)
    if status is None:
        return
    status_type, message = status
    if status_type == "error":
        st.error(message)
    else:
        st.success(message)


def _render_context_versions() -> None:
    with st.sidebar.expander(
        "Custom Category Generator Context Versions (v2)",
        expanded=False,
    ):
        try:
            history = load_model_context_history(
                CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH
            )
        except (OSError, ValueError) as error:
            st.error(f"Could not load Model Context versions: {error}")
            return

        if not history.versions:
            st.caption("No Model Context versions saved yet.")
            return
        for version in reversed(history.versions):
            saved_at = version.updated_at[:19].replace("T", " ")
            st.button(
                f"Version {version.version} · {saved_at} UTC",
                key=(
                    f"{_SETTINGS_KEY_PREFIX}_context_version_"
                    f"{version.version}"
                ),
                on_click=_show_context_version,
                args=(version,),
                use_container_width=True,
            )


@st.dialog("V2 Custom Category Model Context version", width="large")
def _show_context_version(version: ModelContextVersion) -> None:
    st.caption(f"Version {version.version} · {version.updated_at} UTC")
    st.text_area(
        "Saved Model Context",
        value=version.content,
        height=400,
        disabled=True,
        key=(
            f"{_SETTINGS_KEY_PREFIX}_context_version_content_"
            f"{version.version}"
        ),
    )
    st.caption(
        "Restore this version to the Custom Category Model Context. Save it "
        "as a new version with “Update model Context”."
    )
    st.button(
        "Restore this version",
        key=(
            f"{_SETTINGS_KEY_PREFIX}_restore_context_version_"
            f"{version.version}"
        ),
        on_click=_queue_context_restore,
        args=(version.content,),
        use_container_width=True,
    )


def _queue_context_restore(content: str) -> None:
    st.session_state[_CONTEXT_RESTORE_PENDING_KEY] = content
    st.rerun()
