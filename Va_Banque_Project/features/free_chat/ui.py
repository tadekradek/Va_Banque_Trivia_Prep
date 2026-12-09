import os

import streamlit as st
from dotenv import load_dotenv
from openai import APIError

from features.free_chat.history import (
    PromptRecord,
    PromptHistory,
    clear_prompt_history,
    delete_prompt,
    load_prompt_history,
    record_prompt,
    save_prompt_response,
)
from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from services.ai import create_response, response_statistics
from shared.config import DEFAULT_MAX_OUTPUT_TOKENS, PROJECT_DIR
from shared.openai_ui import render_openai_settings, render_token_usage


_FREE_CHAT_MAX_OUTPUT_TOKENS = 1000


@st.dialog("Free Chat prompt", width="large", dismissible=True)
def _show_prompt_record(record: PromptRecord) -> None:
    submitted_at = record.submitted_at[:16].replace("T", " ")
    st.caption(f"Submitted {submitted_at} UTC")
    st.markdown("**Prompt**")
    st.write(record.prompt)
    if record.response:
        st.markdown("**Response**")
        st.write(record.response)
    else:
        st.caption("No completed response is stored.")


@st.dialog("Clear prompt history", width="small", dismissible=True)
def _confirm_clear_prompt_history() -> None:
    st.write("Are you sure you want to remove whole Flexible GPT history?")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key="free_chat_confirm_clear_history_button",
            type="primary",
            use_container_width=True,
        ):
            try:
                clear_prompt_history()
            except OSError as error:
                st.error(f"Could not clear prompt history: {error}")
            else:
                st.rerun()
    with no_column:
        if st.button(
            "No",
            key="free_chat_cancel_clear_history",
            use_container_width=True,
        ):
            st.rerun()


def _render_prompt_history(history: PromptHistory) -> None:
    with st.sidebar.expander("Free Chat prompt history", expanded=False):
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
                        key=f"free_chat_open_prompt_{record.prompt_id}",
                        use_container_width=True,
                    ):
                        _show_prompt_record(record)
                with delete_column:
                    if st.button(
                        "x",
                        key=f"free_chat_delete_prompt_{record.prompt_id}",
                        help="Delete this prompt from history",
                    ):
                        try:
                            delete_prompt(record.prompt_id)
                        except (OSError, ValueError) as error:
                            st.error(f"Could not delete the prompt: {error}")
                        else:
                            st.rerun()

        if history.prompts:
            if st.button(
                "Clear prompt history",
                key="free_chat_clear_history",
            ):
                _confirm_clear_prompt_history()


def render() -> None:
    st.title("Flexible GPT")
    st.caption("Start a conversation without prefilled context or instructions.")

    try:
        history = load_prompt_history()
    except (OSError, ValueError) as error:
        st.error(f"Could not load Free Chat prompt history: {error}")
        return
    _render_prompt_history(history)

    messages = st.session_state.setdefault("free_chat_messages", [])
    max_tokens_key = "free_chat_max_tokens"
    max_tokens_initialized_key = "free_chat_max_tokens_default_initialized"
    if not st.session_state.get(max_tokens_initialized_key, False):
        if (
            st.session_state.get(max_tokens_key, DEFAULT_MAX_OUTPUT_TOKENS)
            == DEFAULT_MAX_OUTPUT_TOKENS
        ):
            st.session_state[max_tokens_key] = _FREE_CHAT_MAX_OUTPUT_TOKENS
        st.session_state[max_tokens_initialized_key] = True

    def render_chat(max_tokens: int) -> str | None:
        error_message = st.session_state.pop("free_chat_error", None)
        if error_message:
            st.error(error_message)
        for message in messages:
            with st.chat_message(message["role"]):
                st.write(message["content"])
                usage = message.get("usage")
                if usage:
                    render_token_usage(
                        input_tokens=usage["input_tokens"],
                        output_tokens=usage["output_tokens"],
                        output_token_limit=usage["output_token_limit"],
                        reasoning_tokens=usage["reasoning_tokens"],
                    )

        question = st.chat_input(
            "Send a message",
            key="free_chat_input",
            max_chars=MAX_MESSAGE_CHARS,
        )
        if st.button(
            "Clear conversation",
            key="free_chat_clear_conversation",
        ):
            messages.clear()
            st.rerun()
        return question

    (
        model,
        max_tokens,
        reasoning_effort,
        verbosity,
        instructions,
        context_message,
        question,
    ) = render_openai_settings(
        key_prefix="free_chat",
        default_instructions="",
        default_context="",
        render_chat=render_chat,
        default_max_output_tokens=_FREE_CHAT_MAX_OUTPUT_TOKENS,
    )
    if not question or not question.strip():
        return

    question = question.strip()
    try:
        prompt_record = record_prompt(question)
    except (OSError, ValueError) as error:
        st.error(f"Could not save the prompt to history: {error}")
        return

    user_message = {"role": "user", "content": question}
    messages.append(user_message)

    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        st.session_state["free_chat_error"] = (
            "OPENAI_API_KEY is missing. Add it to the repository .env file."
        )
        st.rerun()

    with st.spinner("Contacting OpenAI..."):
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
                    *build_context(messages[:-1], question),
                ],
                max_output_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                verbosity=verbosity,
            )
        except APIError as error:
            st.session_state["free_chat_error"] = (
                f"OpenAI request failed: {error}"
            )
            st.rerun()

    stats = response_statistics(response)
    usage = {
        **stats,
        "output_token_limit": max_tokens,
    }
    if stats["status"] != "completed":
        user_message["usage"] = usage
        st.session_state["free_chat_error"] = (
            f"OpenAI response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        st.rerun()

    answer = response.output_text.strip()
    if not answer:
        user_message["usage"] = usage
        st.session_state["free_chat_error"] = (
            "OpenAI returned no text. Try another question or token limit."
        )
        st.rerun()

    messages.append(
        {
            "role": "assistant",
            "content": answer,
            "usage": usage,
        }
    )
    try:
        save_prompt_response(prompt_record.prompt_id, answer)
    except (OSError, ValueError) as error:
        st.session_state["free_chat_error"] = (
            f"The response is available, but its history could not be updated: "
            f"{error}"
        )
    st.rerun()
