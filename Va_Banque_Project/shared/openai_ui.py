from collections.abc import Callable

import streamlit as st

from shared.config import DEFAULT_MAX_OUTPUT_TOKENS, DEFAULT_MODEL, MODEL_OPTIONS


_EFFORT_OPTIONS = ("low", "medium", "high")


def render_openai_settings(
    *,
    key_prefix: str,
    default_instructions: str | None,
    default_context: str,
    render_chat: Callable[[int], str | None],
    default_max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    show_model_context: bool = True,
    instructions_expanded: bool = False,
    context_instructions_stacked: bool = False,
    on_model_context_change: Callable[[], None] | None = None,
    on_update_model_context: Callable[[str], None] | None = None,
) -> tuple[str, int, str, str, str, str, str | None]:
    left_column, right_column = st.columns((3, 2))
    with right_column:
        st.subheader("OpenAI settings")
        model = st.selectbox(
            "OpenAI model",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(DEFAULT_MODEL),
            key=f"{key_prefix}_model",
        )
        max_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=default_max_output_tokens,
            step=100,
            key=f"{key_prefix}_max_tokens",
        )
        reasoning_effort = st.selectbox(
            "Reasoning effort",
            _EFFORT_OPTIONS,
            index=0,
            help="Depth of problem solving.",
            key=f"{key_prefix}_reasoning_effort",
        )
        verbosity = st.selectbox(
            "Text verbosity",
            _EFFORT_OPTIONS,
            index=0,
            help=(
                "Concise vs detailed answers. Lower verbosity indicates a "
                "concise response with less additional explanation."
            ),
            key=f"{key_prefix}_verbosity",
        )

    with left_column:
        context_message, instructions = render_agent_context_settings(
            key_prefix=key_prefix,
            default_context=default_context,
            default_instructions=default_instructions,
            show_model_context=show_model_context,
            instructions_expanded=instructions_expanded,
            stacked=context_instructions_stacked,
            on_model_context_change=on_model_context_change,
            on_update_model_context=on_update_model_context,
        )
        question = render_chat(int(max_tokens))

    return (
        model,
        int(max_tokens),
        reasoning_effort,
        verbosity,
        instructions,
        context_message,
        question,
    )


def render_agent_context_settings(
    *,
    key_prefix: str,
    default_context: str,
    default_instructions: str | None,
    show_model_context: bool = True,
    instructions_expanded: bool = False,
    stacked: bool = False,
    on_model_context_change: Callable[[], None] | None = None,
    on_update_model_context: Callable[[str], None] | None = None,
) -> tuple[str, str]:
    context_key = f"{key_prefix}_model_context"
    instructions_key = f"{key_prefix}_instructions"

    if show_model_context:
        st.session_state.setdefault(context_key, default_context)
        context_restore_pending_key = f"{key_prefix}_restore_context_pending"
        if st.session_state.pop(context_restore_pending_key, False):
            st.session_state[context_key] = default_context
            if on_model_context_change is not None:
                on_model_context_change()
        context_expanded_key = f"{key_prefix}_context_expanded"
        st.session_state.setdefault(context_expanded_key, False)

    if default_instructions is not None:
        st.session_state.setdefault(instructions_key, default_instructions)
        instructions_restore_pending_key = (
            f"{key_prefix}_restore_instructions_pending"
        )
        if st.session_state.pop(instructions_restore_pending_key, False):
            st.session_state[instructions_key] = default_instructions
        instructions_expanded_key = f"{key_prefix}_instructions_expanded"
        st.session_state.setdefault(
            instructions_expanded_key,
            instructions_expanded,
        )

    if not show_model_context and default_instructions is None:
        return "", ""

    if stacked:
        context_container = st.container()
        instructions_container = st.container()
    else:
        context_container, instructions_container = st.columns(2)

    if show_model_context:
        with context_container:
            context_expanded = st.session_state[context_expanded_key]
            context_arrow = "▲" if context_expanded else "▼"
            if st.button(
                f"{context_arrow} Model context",
                key=f"{key_prefix}_toggle_context",
                use_container_width=True,
            ):
                st.session_state[context_expanded_key] = not context_expanded
                st.rerun()
            if context_expanded:
                st.text_area(
                    "Model context (additional content sent with the chat)",
                    key=context_key,
                    height=180,
                    on_change=on_model_context_change,
                )
                if on_update_model_context is None:
                    if st.button(
                        "Restore default",
                        key=f"{key_prefix}_restore_context",
                        use_container_width=True,
                    ):
                        st.session_state[
                            f"{key_prefix}_restore_context_pending"
                        ] = True
                        st.rerun()
                else:
                    restore_column, update_column = st.columns(2)
                    with restore_column:
                        if st.button(
                            "Restore default",
                            key=f"{key_prefix}_restore_context",
                            use_container_width=True,
                        ):
                            st.session_state[
                                f"{key_prefix}_restore_context_pending"
                            ] = True
                            st.rerun()
                    with update_column:
                        st.button(
                            "Update model Context",
                            key=f"{key_prefix}_update_context",
                            use_container_width=True,
                            on_click=on_update_model_context,
                            args=(st.session_state[context_key],),
                        )

    if default_instructions is not None:
        with instructions_container:
            instructions_expanded_value = st.session_state[
                instructions_expanded_key
            ]
            instructions_arrow = (
                "▲" if instructions_expanded_value else "▼"
            )
            if st.button(
                f"{instructions_arrow} Chatbot instructions",
                key=f"{key_prefix}_toggle_instructions",
                use_container_width=True,
            ):
                st.session_state[instructions_expanded_key] = (
                    not instructions_expanded_value
                )
                st.rerun()
            if instructions_expanded_value:
                st.text_area(
                    "Chatbot instructions",
                    key=instructions_key,
                    height=180,
                    max_chars=4000,
                )
                if st.button(
                    "Restore default",
                    key=f"{key_prefix}_restore_instructions",
                    use_container_width=True,
                ):
                    st.session_state[
                        f"{key_prefix}_restore_instructions_pending"
                    ] = True
                    st.rerun()

    context_message = (
        st.session_state[context_key] if show_model_context else ""
    )
    instructions = (
        st.session_state[instructions_key]
        if default_instructions is not None
        else ""
    )
    return context_message, instructions


def render_token_usage(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    output_token_limit: int,
    reasoning_tokens: int | None = None,
) -> None:
    input_count = input_tokens if input_tokens is not None else "unavailable"
    output_count = output_tokens if output_tokens is not None else "unavailable"
    total = (
        input_tokens + output_tokens
        if input_tokens is not None and output_tokens is not None
        else "unavailable"
    )
    caption = (
        f"Token usage · input: {input_count} · output: {output_count} · "
        f"total: {total} · output limit: {output_token_limit}"
    )
    if reasoning_tokens is not None:
        caption += f" · reasoning: {reasoning_tokens}"
    st.caption(caption)
