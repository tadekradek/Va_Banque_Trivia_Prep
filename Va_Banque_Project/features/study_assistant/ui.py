import os

import streamlit as st
from openai import APIError

from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from shared.chatbot_instructions import load_chatbot_instructions
from services.ai import create_response, response_statistics
from shared.config import DEFAULT_MAX_OUTPUT_TOKENS, DEFAULT_MODEL, MODEL_OPTIONS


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

    with st.expander("Model and instructions"):
        model = st.selectbox(
            "OpenAI model",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(DEFAULT_MODEL),
            key="study_assistant_model",
        )
        max_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=DEFAULT_MAX_OUTPUT_TOKENS,
            step=100,
            key="study_assistant_max_tokens",
        )
        instructions = st.text_area(
            "Instructions",
            value=default_instructions,
            max_chars=4000,
            key="study_assistant_instructions",
        )
        st.caption(
            "Your question, instructions, and up to 20 recent chat messages are "
            "sent to OpenAI. Do not enter sensitive information."
        )

    if st.button("Clear conversation", key="study_assistant_clear"):
        st.session_state["study_assistant_messages"] = []
        st.session_state["study_assistant_usage"] = None

    history = st.session_state["study_assistant_messages"]
    for message in history:
        with st.chat_message(message["role"]):
            st.write(message["content"])

    usage = st.session_state.get("study_assistant_usage")
    if usage:
        st.caption(
            f"Status: {usage['status']} · Input tokens: {usage['input_tokens']} · "
            f"Output tokens: {usage['output_tokens']} · "
            f"Reasoning tokens: {usage['reasoning_tokens']}"
        )

    question = st.chat_input("Ask a trivia question", max_chars=MAX_MESSAGE_CHARS)
    if not question:
        return
    question = question.strip()
    if not question:
        st.error("Enter a question.")
        return
    if not instructions.strip():
        st.error("Enter instructions before sending a question.")
        return
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        st.error("OPENAI_API_KEY is missing. Add it to the project .env file.")
        return

    with st.spinner("Contacting OpenAI..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions.strip(),
                input=build_context(history, question),
                max_output_tokens=int(max_tokens),
            )
        except APIError as error:
            st.error(f"OpenAI request failed: {error}")
            return

    stats = response_statistics(response)
    if stats["status"] != "completed":
        st.error(
            f"OpenAI response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        return
    answer = response.output_text.strip()
    if not answer:
        st.error("OpenAI returned no text. Try another question or token limit.")
        return

    history.extend(
        [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    )
    st.session_state["study_assistant_usage"] = stats
    st.rerun()
