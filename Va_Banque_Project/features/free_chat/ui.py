import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from features.free_chat.history import (
    HISTORY_PATH,
    clear_prompt_history,
    delete_prompt,
    load_prompt_history,
    PromptHistory,
    PromptRecord,
    record_prompt,
    save_prompt_response,
)
from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from services.ai import (
    AI_API_ERRORS,
    api_key_env_name,
    create_response,
    PromptCacheMode,
    response_statistics,
)
from shared.config import DEFAULT_HISTORY_TURNS, DEFAULT_MAX_OUTPUT_TOKENS, PROJECT_DIR
from shared.openai_ui import (
    read_ai_settings,
    render_openai_settings,
    render_token_usage,
)


_FREE_CHAT_MAX_OUTPUT_TOKENS = 1200


@dataclass(frozen=True)
class OpenAIChatSettings:
    model: str
    max_output_tokens: int
    reasoning_effort: str
    verbosity: str
    instructions: str
    context_message: str
    thinking_enabled: bool = False
    history_turns: int = DEFAULT_HISTORY_TURNS
    prompt_cache_mode: PromptCacheMode = "explicit"


@st.dialog("Saved prompt", width="large", dismissible=True)
def _show_prompt_record(record: PromptRecord, history_title: str) -> None:
    submitted_at = record.submitted_at[:16].replace("T", " ")
    st.caption(f"Submitted {submitted_at} UTC")
    st.markdown(f"**{history_title} prompt**")
    st.write(record.prompt)
    if record.response:
        st.markdown("**Response**")
        st.write(record.response)
    else:
        st.caption("No completed response is stored.")


@st.dialog("Clear prompt history", width="small", dismissible=True)
def _confirm_clear_prompt_history(
    history_path: Path,
    history_title: str,
    key_prefix: str,
) -> None:
    st.write(f"Are you sure you want to remove whole {history_title} history?")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key=f"{key_prefix}_confirm_clear_history_button",
            type="primary",
            use_container_width=True,
        ):
            try:
                clear_prompt_history(history_path)
            except OSError as error:
                st.error(f"Could not clear prompt history: {error}")
            else:
                st.rerun()
    with no_column:
        if st.button(
            "No",
            key=f"{key_prefix}_cancel_clear_history",
            use_container_width=True,
        ):
            st.rerun()


def _render_prompt_history(
    history: PromptHistory,
    *,
    history_path: Path,
    history_title: str,
    key_prefix: str,
) -> None:
    with st.sidebar.expander(f"{history_title} prompt history", expanded=False):
        if not history.prompts:
            st.caption("No prompts saved yet.")
        else:
            for record in reversed(history.prompts):
                submitted_at = record.submitted_at[:16].replace("T", " ")
                label = " ".join(record.prompt.split())[:48]
                details_column, delete_column = st.columns((5, 1))
                with details_column:
                    if st.button(
                        f"{label} · {submitted_at} UTC",
                        key=f"{key_prefix}_open_prompt_{record.prompt_id}",
                        use_container_width=True,
                    ):
                        _show_prompt_record(record, history_title)
                with delete_column:
                    if st.button(
                        "x",
                        key=f"{key_prefix}_delete_prompt_{record.prompt_id}",
                        help="Delete this prompt from history",
                    ):
                        try:
                            delete_prompt(record.prompt_id, history_path)
                        except (OSError, ValueError) as error:
                            st.error(f"Could not delete the prompt: {error}")
                        else:
                            st.rerun()

        if history.prompts:
            if st.button(
                "Clear prompt history",
                key=f"{key_prefix}_clear_history",
            ):
                _confirm_clear_prompt_history(
                    history_path,
                    history_title,
                    key_prefix,
                )


def render(
    *,
    title: str = "Flexible GPT",
    key_prefix: str = "free_chat",
    default_prompt: str | None = None,
    default_context: str = "",
    default_instructions: str = "",
    history_path: Path = HISTORY_PATH,
    history_title: str = "Free Chat",
    settings: OpenAIChatSettings | None = None,
    compact_title: bool = False,
    show_title: bool = True,
    show_send_button: bool = True,
    show_prompt_editor: bool = True,
    show_messages: bool = True,
    show_user_messages: bool = True,
    clear_conversation_label: str = "Clear conversation",
    on_clear_conversation: Callable[[], None] | None = None,
    on_send_to_next: Callable[[], None] | None = None,
    send_to_next_label: str = "Send to next bot",
    send_to_next_help: str = "Pass this bot's generated JSON to the next bot.",
    on_response: Callable[[str], None] | None = None,
) -> None:
    if show_title:
        if compact_title:
            st.subheader(title)
        else:
            st.title(title)
    if default_prompt is None:
        if show_prompt_editor:
            st.caption(
                "Start a conversation without prefilled context or instructions."
            )
    elif show_prompt_editor:
        st.caption("Edit the prefilled prompt before sending it.")

    try:
        history = load_prompt_history(history_path)
    except (OSError, ValueError) as error:
        st.error(f"Could not load {history_title} prompt history: {error}")
        return
    _render_prompt_history(
        history,
        history_path=history_path,
        history_title=history_title,
        key_prefix=key_prefix,
    )

    messages = st.session_state.setdefault(f"{key_prefix}_messages", [])
    max_tokens_key = f"{key_prefix}_max_tokens"
    max_tokens_initialized_key = f"{key_prefix}_max_tokens_default_initialized"
    if settings is None and not st.session_state.get(
        max_tokens_initialized_key,
        False,
    ):
        if (
            st.session_state.get(max_tokens_key, DEFAULT_MAX_OUTPUT_TOKENS)
            == DEFAULT_MAX_OUTPUT_TOKENS
        ):
            st.session_state[max_tokens_key] = _FREE_CHAT_MAX_OUTPUT_TOKENS
        st.session_state[max_tokens_initialized_key] = True

    draft_key = f"{key_prefix}_input_draft"
    reset_pending_key = f"{key_prefix}_reset_prompt_pending"
    if default_prompt is not None:
        if st.session_state.pop(reset_pending_key, False):
            st.session_state[draft_key] = default_prompt
        st.session_state.setdefault(draft_key, default_prompt)

    def render_chat(_: int) -> str | None:
        error_key = f"{key_prefix}_error"
        error_message = st.session_state.pop(error_key, None)
        if error_message:
            st.error(error_message)
        if show_messages:
            for message in messages:
                if not show_user_messages and message.get("role") == "user":
                    continue
                with st.chat_message(message["role"]):
                    st.write(message["content"])
                    usage = message.get("usage")
                    if usage:
                        render_token_usage(
                            input_tokens=usage["input_tokens"],
                            output_tokens=usage["output_tokens"],
                            output_token_limit=usage["output_token_limit"],
                            reasoning_tokens=usage["reasoning_tokens"],
                            model=(
                                usage.get("model")
                                if isinstance(usage.get("model"), str)
                                else None
                            ),
                            cached_input_tokens=usage.get(
                                "cached_input_tokens"
                            ),
                            cache_write_tokens=usage.get(
                                "cache_write_tokens"
                            ),
                        )

        if default_prompt is None and show_prompt_editor:
            question = st.chat_input(
                "Send a message",
                key=f"{key_prefix}_input",
                max_chars=MAX_MESSAGE_CHARS,
            )
        elif default_prompt is not None and show_prompt_editor:
            st.text_area(
                "Message",
                key=draft_key,
                height=240,
                max_chars=MAX_MESSAGE_CHARS,
            )
            if show_send_button:
                question = (
                    st.session_state[draft_key]
                    if st.button("Send message", key=f"{key_prefix}_send")
                    else None
                )
            else:
                question = None
        else:
            question = None
        if st.button(
            clear_conversation_label,
            key=f"{key_prefix}_clear_conversation",
        ):
            try:
                if on_clear_conversation is not None:
                    on_clear_conversation()
            except OSError as error:
                st.error(f"Could not clear conversation and history: {error}")
            else:
                messages.clear()
                st.rerun()
        if on_send_to_next is not None:
            st.button(
                send_to_next_label,
                key=f"{key_prefix}_send_to_next",
                on_click=on_send_to_next,
                disabled=not any(
                    message.get("role") == "assistant" for message in messages
                ),
                help=send_to_next_help,
            )
        return question

    if settings is None:
        (
            model,
            max_tokens,
            reasoning_effort,
            verbosity,
            instructions,
            context_message,
            question,
        ) = render_openai_settings(
            key_prefix=key_prefix,
            default_instructions=default_instructions,
            default_context=default_context,
            render_chat=render_chat,
            default_max_output_tokens=_FREE_CHAT_MAX_OUTPUT_TOKENS,
        )
        ai = read_ai_settings(key_prefix)
        thinking_enabled = ai.thinking_enabled
        history_turns = ai.history_turns
        prompt_cache_mode = ai.prompt_cache_mode
    else:
        model = settings.model
        max_tokens = settings.max_output_tokens
        reasoning_effort = settings.reasoning_effort
        verbosity = settings.verbosity
        instructions = settings.instructions
        context_message = settings.context_message
        thinking_enabled = settings.thinking_enabled
        history_turns = settings.history_turns
        prompt_cache_mode = settings.prompt_cache_mode
        question = render_chat(max_tokens)
        if st.session_state.pop(
            f"{key_prefix}_send_to_next_pending",
            False,
        ):
            if default_prompt is not None:
                question = st.session_state[draft_key]
    if st.session_state.pop(f"{key_prefix}_send_message_pending", False):
        if default_prompt is not None:
            question = st.session_state[draft_key]
    if not question or not question.strip():
        return

    question = question.strip()
    try:
        prompt_record = record_prompt(question, history_path)
    except (OSError, ValueError) as error:
        st.error(f"Could not save the prompt to {history_title} history: {error}")
        return

    user_message = {"role": "user", "content": question}
    messages.append(user_message)
    if default_prompt is not None:
        st.session_state[reset_pending_key] = True

    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        st.session_state[f"{key_prefix}_error"] = (
            f"{key_name} is missing. Add it to the repository .env file."
        )
        st.rerun()

    with st.spinner("Contacting model..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions.strip(),
                input=[
                    *(
                        [{"role": "user", "content": context_message}]
                        if context_message.strip()
                        else []
                    ),
                    *build_context(messages[:-1], question, max_turns=history_turns),
                ],
                max_output_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                verbosity=verbosity,
                thinking_enabled=thinking_enabled,
                prompt_cache_mode=prompt_cache_mode,
            )
        except AI_API_ERRORS as error:
            st.session_state[f"{key_prefix}_error"] = (
                f"Model request failed: {error}"
            )
            st.rerun()

    stats = response_statistics(response)
    usage = {
        "model": model,
        **stats,
        "output_token_limit": max_tokens,
    }
    if stats["status"] != "completed":
        user_message["usage"] = usage
        st.session_state[f"{key_prefix}_error"] = (
            f"Response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        st.rerun()

    answer = response.output_text.strip()
    if not answer:
        user_message["usage"] = usage
        st.session_state[f"{key_prefix}_error"] = (
            "The model returned no text. Try another question or token limit."
        )
        st.rerun()

    messages.append(
        {
            "role": "assistant",
            "content": answer,
            "usage": usage,
        }
    )
    if on_response is not None:
        on_response(answer)
    try:
        save_prompt_response(prompt_record.prompt_id, answer, history_path)
    except (OSError, ValueError) as error:
        st.session_state[f"{key_prefix}_error"] = (
            f"The response is available, but its history could not be updated: "
            f"{error}"
        )
    st.rerun()
