import os

import streamlit as st

from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from shared.chatbot_instructions import load_chatbot_instructions
from shared.openai_ui import read_ai_settings, render_openai_settings, render_token_usage
from services.ai import (
    AI_API_ERRORS,
    api_key_env_name,
    create_response,
    response_statistics,
)


_INSTRUCTIONS_FILE = "study_assistant_chat_1.txt"


def render() -> None:
    try:
        default_instructions = load_chatbot_instructions(_INSTRUCTIONS_FILE)
    except (OSError, ValueError) as error:
        st.error(f"Could not load chatbot instructions: {error}")
        return

    st.title("Study Assistant")
    st.caption(
        "Ask about a trivia topic. Answers may be wrong; verify important facts."
    )
    st.session_state.setdefault("study_assistant_messages", [])

    def render_chat(max_tokens: int) -> str | None:
        history_turns = read_ai_settings("study_assistant").history_turns
        st.caption(
            "Your question, instructions, model context, and up to "
            f"{history_turns * 2} recent chat messages are sent to the selected "
            "model. Do not enter sensitive information."
        )
        history = st.session_state["study_assistant_messages"]
        for message in history:
            with st.chat_message(message["role"]):
                st.write(message["content"])

        usage = st.session_state.get("study_assistant_usage")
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
                cached_input_tokens=usage.get("cached_input_tokens"),
                cache_write_tokens=usage.get("cache_write_tokens"),
            )

        question = st.chat_input(
            "Ask a trivia question",
            max_chars=MAX_MESSAGE_CHARS,
        )
        if st.button("Clear conversation", key="study_assistant_clear"):
            st.session_state["study_assistant_messages"] = []
            st.session_state["study_assistant_usage"] = None
            st.rerun()
        return question

    (
        model,
        max_tokens,
        reasoning_effort,
        verbosity,
        instructions,
        model_context,
        question,
    ) = render_openai_settings(
        key_prefix="study_assistant",
        default_instructions=default_instructions,
        default_context="",
        render_chat=render_chat,
    )
    history = st.session_state["study_assistant_messages"]
    if not question:
        return
    question = question.strip()
    if not question:
        st.error("Enter a question.")
        return
    if not instructions.strip():
        st.error("Enter instructions before sending a question.")
        return
    ai = read_ai_settings("study_assistant")
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        st.error(f"{key_name} is missing. Add it to the project .env file.")
        return

    with st.spinner("Contacting model..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions.strip(),
                input=(
                    ([{"role": "user", "content": model_context}] if model_context.strip() else [])
                    + build_context(history, question, max_turns=ai.history_turns)
                ),
                max_output_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                verbosity=verbosity,
                thinking_enabled=ai.thinking_enabled,
                prompt_cache_mode=ai.prompt_cache_mode,
            )
        except AI_API_ERRORS as error:
            st.error(f"Model request failed: {error}")
            return

    stats = response_statistics(response)
    st.session_state["study_assistant_usage"] = {
        "model": model,
        **stats,
        "output_token_limit": max_tokens,
    }
    if stats["status"] != "completed":
        render_token_usage(
            input_tokens=stats["input_tokens"],
            output_tokens=stats["output_tokens"],
            output_token_limit=max_tokens,
            reasoning_tokens=stats["reasoning_tokens"],
            model=model,
            cached_input_tokens=stats["cached_input_tokens"],
            cache_write_tokens=stats["cache_write_tokens"],
        )
        st.error(
            f"Response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        return
    answer = response.output_text.strip()
    if not answer:
        st.error("The model returned no text. Try another question or token limit.")
        return

    history.extend(
        [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    )
    st.rerun()
