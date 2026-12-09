import ast
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import streamlit as st
from openai import APIError

from components.audio import render_audio_player, render_special_character_buttons, select_output_word
from components.response_usage import render_usage
from repositories.dictionary import DictionaryDatabase
from services.ai import create_response, response_statistics
from services.conversation_storage import (
    SavedConversation,
    load_saved_conversations,
    save_conversation,
)
from shared.config import (
    DEFAULT_CHAT_1_PROMPT_TEMPLATE,
    DEFAULT_INSTRUCTIONS_TEMPLATE,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TEXT_VERBOSITY,
    DEFAULT_TRANSLATION_MODEL,
    DEFAULT_TRANSLATION_MODE,
    LANGUAGE_LEVELS,
    MODEL_OPTIONS,
    PROJECT_DIR,
    REASONING_EFFORT_HELP,
    REASONING_EFFORT_OPTIONS,
    SAVED_CONVERSATIONS_FILE,
    TEXT_VERBOSITY_HELP,
    TEXT_VERBOSITY_OPTIONS,
    TRANSLATION_INSTRUCTION_FILES,
    TRANSLATION_INSTRUCTION_VERSION,
    TRANSLATION_MODEL_DEFAULT_VERSION,
    TRANSLATION_MODES,
)


def render_default_prompt(mode: str, level: str, category: str) -> str:
    prompt = DEFAULT_CHAT_1_PROMPT_TEMPLATE
    if mode == "Niemiecki -> Polski":
        prompt = prompt.replace(
            "po polsku do przetłumaczenia na niemiecki",
            "po niemiecku do przetłumaczenia na polski",
        )
    return prompt.replace("{level}", level).replace("{category}", category)


def latest_chat1_response() -> str:
    return next(
        (
            message["content"]
            for message in reversed(st.session_state["free_talk_messages"])
            if message["role"] == "assistant"
        ),
        "{first_chat_output}",
    )


def refresh_default_prompt() -> None:
    st.session_state["free_talk_prompt"] = render_default_prompt(
        st.session_state["free_talk_translation_mode"],
        st.session_state["free_talk_level"],
        st.session_state["free_talk_category"],
    )


def read_translation_instruction(mode: str) -> str:
    instruction_file = TRANSLATION_INSTRUCTION_FILES[mode]
    instruction = (PROJECT_DIR / instruction_file).read_text(encoding="utf-8").strip()
    if instruction.startswith('"'):
        instruction = instruction[1:]
    if instruction.endswith('"'):
        instruction = instruction[:-1]
    return instruction


def render_translation_instructions() -> str:
    instruction = read_translation_instruction(
        st.session_state["free_talk_translation_mode"]
    )
    translation = st.session_state.get("free_talk_translation_input", "").strip()
    if translation:
        instruction = instruction.replace(
            "{first_chat_output}",
            latest_chat1_response(),
        ).replace("{second_chatbot_input}", translation)
    return instruction


def refresh_translation_instructions(force: bool = False) -> None:
    if (
        st.session_state.get("free_talk_translation_context_custom", False)
        and not force
    ):
        return
    st.session_state["free_talk_translation_context"] = (
        render_translation_instructions()
    )


def refresh_default_instructions() -> None:
    st.session_state["free_talk_context"] = DEFAULT_INSTRUCTIONS_TEMPLATE


def select_translation_mode(mode: str) -> None:
    st.session_state["free_talk_translation_mode"] = mode
    refresh_default_prompt()
    st.session_state["free_talk_translation_context_custom"] = False
    refresh_translation_instructions(force=True)


def select_language_level(level: str) -> None:
    st.session_state["free_talk_level"] = level
    refresh_default_prompt()


def select_category(category: str) -> None:
    st.session_state["free_talk_category"] = category
    refresh_default_prompt()


def reroll_categories(dictionary: DictionaryDatabase) -> None:
    categories = dictionary.get_random_categories(
        limit=10,
        exclude=st.session_state["free_talk_categories"],
    )
    if not categories:
        raise RuntimeError("The dictionary does not contain any categories.")
    st.session_state["free_talk_categories"] = categories
    st.session_state["free_talk_category"] = categories[0]
    refresh_default_prompt()


def mark_translation_instructions_custom() -> None:
    st.session_state["free_talk_translation_context_custom"] = True


def restore_translation_instructions() -> None:
    st.session_state["free_talk_translation_context_custom"] = False
    refresh_translation_instructions(force=True)


def update_translation_instructions_from_input() -> None:
    refresh_translation_instructions()


def saved_conversation_label(conversation: SavedConversation) -> str:
    request = " ".join(conversation["request"].split())
    if len(request) > 48:
        request = f"{request[:45]}..."
    return f'{conversation["timestamp"]} - {request}'


def restart_free_talk(dictionary: DictionaryDatabase) -> None:
    available_categories = set(dictionary.get_categories())
    categories = st.session_state.get("free_talk_categories", [])
    if len(categories) != 10 or any(
        category not in available_categories for category in categories
    ):
        categories = dictionary.get_random_categories(limit=10)
    if not categories:
        raise RuntimeError("The dictionary does not contain any categories.")
    level = st.session_state.get("free_talk_level", "A2")
    if level not in LANGUAGE_LEVELS:
        level = "A2"
    category = st.session_state.get("free_talk_category")
    if category not in categories:
        category = categories[0]

    st.session_state["free_talk_level"] = level
    st.session_state["free_talk_categories"] = categories
    st.session_state["free_talk_category"] = category
    st.session_state["free_talk_translation_mode"] = DEFAULT_TRANSLATION_MODE
    st.session_state["free_talk_messages"] = []
    st.session_state["free_talk_translation_messages"] = []
    st.session_state["free_talk_prompt"] = render_default_prompt(
        DEFAULT_TRANSLATION_MODE, level, category
    )
    st.session_state["free_talk_translation_input"] = ""
    st.session_state["free_talk_context"] = DEFAULT_INSTRUCTIONS_TEMPLATE
    st.session_state["free_talk_translation_context_custom"] = False
    st.session_state["free_talk_translation_context"] = read_translation_instruction(
        DEFAULT_TRANSLATION_MODE
    )
    st.session_state["free_talk_model"] = MODEL_OPTIONS[0]
    st.session_state["free_talk_max_output_tokens"] = DEFAULT_MAX_OUTPUT_TOKENS
    st.session_state["free_talk_reasoning_effort"] = DEFAULT_REASONING_EFFORT
    st.session_state["free_talk_verbosity"] = DEFAULT_TEXT_VERBOSITY
    st.session_state["free_talk_translation_model"] = DEFAULT_TRANSLATION_MODEL
    st.session_state["free_talk_translation_max_output_tokens"] = (
        DEFAULT_MAX_OUTPUT_TOKENS
    )
    st.session_state["free_talk_translation_reasoning_effort"] = (
        DEFAULT_REASONING_EFFORT
    )
    st.session_state["free_talk_translation_verbosity"] = DEFAULT_TEXT_VERBOSITY
    st.session_state["free_talk_generation_usage"] = None
    st.session_state["free_talk_review_usage"] = None
    st.session_state["free_talk_words_output"] = []
    st.session_state["free_talk_words_error"] = None
    st.session_state["free_talk_selected_word"] = None
    st.session_state["free_talk_audio_path"] = None
    st.session_state["free_talk_audio_status"] = None
    st.session_state["free_talk_audio_button_key"] = None
    st.session_state["free_talk_prompt_reset_pending"] = False
    st.session_state["free_talk_translation_context_reset_pending"] = False
    st.session_state["free_talk_generate_sentence_pending"] = False
    st.session_state["free_talk_generation_error"] = None


def queue_sentence_generation(dictionary: DictionaryDatabase) -> None:
    model = st.session_state["free_talk_model"]
    max_output_tokens = st.session_state["free_talk_max_output_tokens"]
    reasoning_effort = st.session_state["free_talk_reasoning_effort"]
    verbosity = st.session_state["free_talk_verbosity"]
    restart_free_talk(dictionary)
    if model in MODEL_OPTIONS:
        st.session_state["free_talk_model"] = model
    st.session_state["free_talk_max_output_tokens"] = max_output_tokens
    st.session_state["free_talk_reasoning_effort"] = reasoning_effort
    st.session_state["free_talk_verbosity"] = verbosity
    st.session_state["free_talk_generate_sentence_pending"] = True


def extract_words_output(response_text: str) -> list[str]:
    match = re.search(r"\bwords_output\s*=\s*(\[[\s\S]*?\])", response_text)
    if match is None:
        raise ValueError("The response did not include a words_output list.")
    try:
        words = ast.literal_eval(match.group(1))
    except (SyntaxError, ValueError) as error:
        raise ValueError("The words_output list could not be parsed.") from error
    if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
        raise ValueError("The words_output value must be a list of strings.")
    return words


def render_free_talk(dictionary: DictionaryDatabase) -> None:
    if "free_talk_messages" not in st.session_state:
        st.session_state["free_talk_messages"] = []
    if "free_talk_translation_messages" not in st.session_state:
        st.session_state["free_talk_translation_messages"] = []
    if "free_talk_words_output" not in st.session_state:
        st.session_state["free_talk_words_output"] = []
    if "free_talk_words_error" not in st.session_state:
        st.session_state["free_talk_words_error"] = None
    if "free_talk_selected_word" not in st.session_state:
        st.session_state["free_talk_selected_word"] = None
    if "free_talk_audio_path" not in st.session_state:
        st.session_state["free_talk_audio_path"] = None
    if "free_talk_audio_status" not in st.session_state:
        st.session_state["free_talk_audio_status"] = None
    if "free_talk_audio_button_key" not in st.session_state:
        st.session_state["free_talk_audio_button_key"] = None

    if "free_talk_level" not in st.session_state:
        st.session_state["free_talk_level"] = "A2"

    available_categories = set(dictionary.get_categories())
    categories = st.session_state.get("free_talk_categories", [])
    if (
        len(categories) != 10
        or any(category not in available_categories for category in categories)
    ):
        categories = dictionary.get_random_categories(limit=10)
        if not categories:
            st.error("The dictionary does not contain any categories.")
            st.stop()
        st.session_state["free_talk_categories"] = categories
        st.session_state["free_talk_category"] = categories[0]
    elif st.session_state.get("free_talk_category") not in categories:
        st.session_state["free_talk_category"] = categories[0]

    if "free_talk_translation_mode" not in st.session_state:
        st.session_state["free_talk_translation_mode"] = DEFAULT_TRANSLATION_MODE
    if (
        st.session_state.get("free_talk_prompt_template")
        != DEFAULT_CHAT_1_PROMPT_TEMPLATE
    ):
        st.session_state["free_talk_prompt_template"] = (
            DEFAULT_CHAT_1_PROMPT_TEMPLATE
        )
        refresh_default_prompt()
    elif "free_talk_prompt" not in st.session_state:
        refresh_default_prompt()
    if (
        st.session_state.get("free_talk_default_template")
        != DEFAULT_INSTRUCTIONS_TEMPLATE
    ):
        st.session_state["free_talk_default_template"] = DEFAULT_INSTRUCTIONS_TEMPLATE
        refresh_default_instructions()
    elif "free_talk_context" not in st.session_state:
        refresh_default_instructions()
    if "free_talk_translation_input" not in st.session_state:
        st.session_state["free_talk_translation_input"] = ""
    if "free_talk_translation_context_custom" not in st.session_state:
        st.session_state["free_talk_translation_context_custom"] = False
    if (
        st.session_state.get("free_talk_instruction_version")
        != TRANSLATION_INSTRUCTION_VERSION
    ):
        st.session_state["free_talk_instruction_version"] = (
            TRANSLATION_INSTRUCTION_VERSION
        )
        st.session_state["free_talk_translation_mode"] = DEFAULT_TRANSLATION_MODE
        st.session_state["free_talk_translation_input"] = ""
        st.session_state["free_talk_translation_context_custom"] = False
        refresh_default_prompt()
        refresh_translation_instructions(force=True)
    elif "free_talk_translation_context" not in st.session_state:
        refresh_translation_instructions(force=True)
    if st.session_state.get("free_talk_prompt_reset_pending", False):
        st.session_state["free_talk_prompt_reset_pending"] = False
        refresh_default_prompt()
    if st.session_state.get("free_talk_translation_context_reset_pending", False):
        st.session_state["free_talk_translation_context_reset_pending"] = False
        refresh_translation_instructions(force=True)
    if "free_talk_model" not in st.session_state:
        st.session_state["free_talk_model"] = MODEL_OPTIONS[0]
    elif st.session_state["free_talk_model"] not in MODEL_OPTIONS:
        st.session_state["free_talk_model"] = MODEL_OPTIONS[0]
    if "free_talk_max_output_tokens" not in st.session_state:
        st.session_state["free_talk_max_output_tokens"] = DEFAULT_MAX_OUTPUT_TOKENS
    if (
        st.session_state.get("free_talk_reasoning_effort")
        not in REASONING_EFFORT_OPTIONS
    ):
        st.session_state["free_talk_reasoning_effort"] = DEFAULT_REASONING_EFFORT
    if st.session_state.get("free_talk_verbosity") not in TEXT_VERBOSITY_OPTIONS:
        st.session_state["free_talk_verbosity"] = DEFAULT_TEXT_VERBOSITY
    if (
        st.session_state.get("free_talk_translation_model_default_version")
        != TRANSLATION_MODEL_DEFAULT_VERSION
    ):
        if st.session_state.get("free_talk_translation_model") in (
            "gpt-4o-mini",
            "gpt-5-nano",
        ):
            st.session_state["free_talk_translation_model"] = (
                DEFAULT_TRANSLATION_MODEL
            )
        st.session_state["free_talk_translation_model_default_version"] = (
            TRANSLATION_MODEL_DEFAULT_VERSION
        )
    if "free_talk_translation_model" not in st.session_state:
        st.session_state["free_talk_translation_model"] = DEFAULT_TRANSLATION_MODEL
    elif st.session_state["free_talk_translation_model"] not in MODEL_OPTIONS:
        st.session_state["free_talk_translation_model"] = DEFAULT_TRANSLATION_MODEL
    if "free_talk_translation_max_output_tokens" not in st.session_state:
        st.session_state["free_talk_translation_max_output_tokens"] = (
            DEFAULT_MAX_OUTPUT_TOKENS
        )
    if (
        st.session_state.get("free_talk_translation_reasoning_effort")
        not in REASONING_EFFORT_OPTIONS
    ):
        st.session_state["free_talk_translation_reasoning_effort"] = (
            DEFAULT_REASONING_EFFORT
        )
    if (
        st.session_state.get("free_talk_translation_verbosity")
        not in TEXT_VERBOSITY_OPTIONS
    ):
        st.session_state["free_talk_translation_verbosity"] = (
            DEFAULT_TEXT_VERBOSITY
        )
    if "free_talk_generation_usage" not in st.session_state:
        st.session_state["free_talk_generation_usage"] = None
    if "free_talk_review_usage" not in st.session_state:
        st.session_state["free_talk_review_usage"] = None
    if "free_talk_generate_sentence_pending" not in st.session_state:
        st.session_state["free_talk_generate_sentence_pending"] = False
    if "free_talk_generation_error" not in st.session_state:
        st.session_state["free_talk_generation_error"] = None

    if st.session_state["free_talk_generate_sentence_pending"]:
        st.session_state["free_talk_generate_sentence_pending"] = False
        prompt = st.session_state["free_talk_prompt"].strip()
        api_key = os.getenv("OPENAI_API_KEY")
        if not prompt:
            st.session_state["free_talk_generation_error"] = (
                "Enter a message before generating a sentence."
            )
        elif not api_key:
            st.session_state["free_talk_generation_error"] = (
                "OPENAI_API_KEY is missing. Add it to the project .env file."
            )
        else:
            st.session_state["free_talk_generation_error"] = None
            with st.spinner("Generating response..."):
                try:
                    response = create_response(
                        api_key=api_key,
                        model=st.session_state["free_talk_model"],
                        instructions=st.session_state["free_talk_context"].strip(),
                        input=[{"role": "user", "content": prompt}],
                        max_output_tokens=int(
                            st.session_state["free_talk_max_output_tokens"]
                        ),
                        reasoning_effort=st.session_state[
                            "free_talk_reasoning_effort"
                        ],
                        verbosity=st.session_state["free_talk_verbosity"],
                    )
                except APIError as error:
                    st.session_state["free_talk_generation_error"] = (
                        f"OpenAI API request failed: {error}"
                    )
                else:
                    st.session_state["free_talk_messages"] = [
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": response.output_text},
                    ]
                    st.session_state["free_talk_generation_usage"] = (
                        response_statistics(response)
                    )

    st.subheader("Language level")
    level_columns = st.columns(len(LANGUAGE_LEVELS))
    for level, column in zip(LANGUAGE_LEVELS, level_columns):
        with column:
            st.button(
                level,
                key=f"free_talk_level_{level}",
                type=(
                    "primary"
                    if level == st.session_state["free_talk_level"]
                    else "secondary"
                ),
                on_click=select_language_level,
                args=(level,),
                use_container_width=True,
            )

    category_heading, reroll_column, _ = st.columns([1.5, 0.8, 5.7])
    category_heading.subheader("Categories")
    reroll_column.button(
        "Reroll",
        key="free_talk_reroll_categories",
        on_click=reroll_categories,
        args=(dictionary,),
        use_container_width=True,
    )
    categories = st.session_state["free_talk_categories"]
    for row_categories in (categories[:5], categories[5:10]):
        category_columns = st.columns(5)
        for category, column in zip(row_categories, category_columns):
            with column:
                st.button(
                    category,
                    key=f"free_talk_category_{category}",
                    type=(
                        "primary"
                        if category == st.session_state["free_talk_category"]
                        else "secondary"
                    ),
                    on_click=select_category,
                    args=(category,),
                    use_container_width=True,
                )

    st.subheader("Translation")
    translation_columns = st.columns(2)
    for mode, column in zip(TRANSLATION_MODES, translation_columns):
        with column:
            st.button(
                mode,
                key=f"free_talk_translation_mode_{mode}",
                type=(
                    "primary"
                    if mode == st.session_state["free_talk_translation_mode"]
                    else "secondary"
                ),
                on_click=select_translation_mode,
                args=(mode,),
                use_container_width=True,
            )

    generation_chat, generation_settings = st.columns([2, 1], gap="large")
    with generation_settings:
        st.subheader("Chat 1 settings")
        st.selectbox(
            "Model",
            MODEL_OPTIONS,
            key="free_talk_model",
        )
        generation_max_output_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=32768,
            step=100,
            key="free_talk_max_output_tokens",
        )
        st.selectbox(
            "Reasoning effort",
            REASONING_EFFORT_OPTIONS,
            key="free_talk_reasoning_effort",
            help=REASONING_EFFORT_HELP,
        )
        st.selectbox(
            "Text verbosity",
            TEXT_VERBOSITY_OPTIONS,
            key="free_talk_verbosity",
            help=TEXT_VERBOSITY_HELP,
        )
        st.text_area(
            "Additional instructions",
            key="free_talk_context",
            height=160,
        )
        st.button(
            "Restore default instructions",
            key="free_talk_restore_instructions",
            on_click=refresh_default_instructions,
        )

    with generation_chat:
        st.subheader("Chat 1")
        st.text_area(
            "Message to chat",
            key="free_talk_prompt",
            height=100,
        )
        st.button(
            "Generate sentence",
            key="free_talk_send_prompt",
            on_click=queue_sentence_generation,
            args=(dictionary,),
        )
        if st.session_state["free_talk_generation_error"]:
            st.error(st.session_state["free_talk_generation_error"])

        for message in st.session_state["free_talk_messages"]:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
        render_usage(st.session_state["free_talk_generation_usage"])

    translation_chat, translation_settings = st.columns([2, 1], gap="large")
    with translation_settings:
        st.subheader("Chat 2 settings")
        review_model = st.selectbox(
            "Model",
            MODEL_OPTIONS,
            key="free_talk_translation_model",
        )
        review_max_output_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=32768,
            step=100,
            key="free_talk_translation_max_output_tokens",
        )
        st.selectbox(
            "Reasoning effort",
            REASONING_EFFORT_OPTIONS,
            key="free_talk_translation_reasoning_effort",
            help=REASONING_EFFORT_HELP,
        )
        st.selectbox(
            "Text verbosity",
            TEXT_VERBOSITY_OPTIONS,
            key="free_talk_translation_verbosity",
            help=TEXT_VERBOSITY_HELP,
        )
        st.text_area(
            "Additional instructions for translation check",
            key="free_talk_translation_context",
            height=260,
            on_change=mark_translation_instructions_custom,
        )
        st.button(
            "Restore default translation instructions",
            key="free_talk_restore_translation_instructions",
            on_click=restore_translation_instructions,
        )
        try:
            saved_conversations = load_saved_conversations(SAVED_CONVERSATIONS_FILE)
        except (OSError, ValueError) as error:
            st.error(f"Could not load saved conversations: {error}")
        else:
            st.caption("Successful Chat 2 conversations are saved automatically.")
            if saved_conversations:
                selected_conversation = st.selectbox(
                    "Saved conversations",
                    range(len(saved_conversations)),
                    key="free_talk_saved_conversation_choice",
                    format_func=lambda index: saved_conversation_label(
                        saved_conversations[index]
                    ),
                )
                conversation = saved_conversations[selected_conversation]
                with st.expander("View selected conversation"):
                    st.caption(
                        f'{conversation["timestamp"]} · {conversation["model"]}'
                    )
                    st.markdown("**Request**")
                    st.text(conversation["request"])
                    st.markdown("**Response**")
                    st.text(conversation["response"])
            else:
                st.caption("No conversations saved yet.")

    with translation_chat:
        st.subheader("Chat 2")
        if not any(
            message["role"] == "assistant"
            for message in st.session_state["free_talk_messages"]
        ):
            st.info("Generate a sentence in Chat 1 before submitting a translation.")
        if st.session_state["free_talk_translation_mode"] == "Polski -> Niemiecki":
            translation_label, lowercase_symbols = st.columns(
                [1, 4],
                gap="small",
                vertical_alignment="center",
            )
            with translation_label:
                st.markdown("**Translation**")
            with lowercase_symbols:
                render_special_character_buttons(("ä", "ö", "ü", "ß"))

            _, uppercase_symbols = st.columns([1, 4], gap="small")
            with uppercase_symbols:
                render_special_character_buttons(("Ä", "Ö", "Ü", "ẞ"))

            st.text_area(
                "Translation",
                key="free_talk_translation_input",
                height=100,
                label_visibility="collapsed",
                on_change=update_translation_instructions_from_input,
            )
        else:
            st.text_area(
                "Translation",
                key="free_talk_translation_input",
                height=100,
                on_change=update_translation_instructions_from_input,
            )
        if st.button("Translate", key="free_talk_send_translation"):
            translation = st.session_state["free_talk_translation_input"].strip()
            api_key = os.getenv("OPENAI_API_KEY")
            if not any(
                message["role"] == "assistant"
                for message in st.session_state["free_talk_messages"]
            ):
                st.error(
                    "Generate a sentence in Chat 1 before submitting a translation."
                )
            elif not translation:
                st.error("Enter your translation before sending it.")
            elif not api_key:
                st.error("OPENAI_API_KEY is missing. Add it to the project .env file.")
            elif not review_model:
                st.error("Enter a model ID before sending a message.")
            else:
                instructions = st.session_state[
                    "free_talk_translation_context"
                ].strip()
                if not st.session_state["free_talk_translation_context_custom"]:
                    instructions = render_translation_instructions()

                with st.spinner("Checking translation..."):
                    try:
                        response = create_response(
                            api_key=api_key,
                            model=review_model,
                            instructions=instructions,
                            input=[{"role": "user", "content": translation}],
                            max_output_tokens=int(review_max_output_tokens),
                            reasoning_effort=st.session_state[
                                "free_talk_translation_reasoning_effort"
                            ],
                            verbosity=st.session_state[
                                "free_talk_translation_verbosity"
                            ],
                        )
                    except APIError as error:
                        st.error(f"OpenAI API request failed: {error}")
                    else:
                        st.session_state["free_talk_review_usage"] = None
                        st.session_state["free_talk_words_output"] = []
                        st.session_state["free_talk_words_error"] = None
                        st.session_state["free_talk_selected_word"] = None
                        st.session_state["free_talk_audio_path"] = None
                        st.session_state["free_talk_audio_status"] = None
                        st.session_state["free_talk_audio_button_key"] = None
                        st.session_state["free_talk_translation_messages"] = [
                            {"role": "user", "content": translation},
                            {"role": "assistant", "content": response.output_text},
                        ]
                        try:
                            st.session_state["free_talk_words_output"] = (
                                extract_words_output(response.output_text)
                            )
                        except ValueError as error:
                            st.session_state["free_talk_words_output"] = []
                            st.session_state["free_talk_words_error"] = str(error)
                        else:
                            st.session_state["free_talk_words_error"] = None
                        st.session_state[
                            "free_talk_translation_context_reset_pending"
                        ] = True
                        saved_conversation: SavedConversation = {
                            "timestamp": datetime.now(timezone.utc).isoformat(
                                timespec="seconds"
                            ),
                            "model": review_model,
                            "request": translation,
                            "response": response.output_text,
                        }
                        try:
                            save_conversation(
                                SAVED_CONVERSATIONS_FILE,
                                saved_conversation,
                            )
                        except (OSError, ValueError) as error:
                            st.error(
                                "The response was received but could not be saved: "
                                f"{error}"
                            )
                        st.session_state["free_talk_review_usage"] = (
                            response_statistics(response)
                        )
                        st.rerun()

        for message in st.session_state["free_talk_translation_messages"]:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
        render_usage(st.session_state["free_talk_review_usage"])
        if st.session_state["free_talk_words_error"]:
            st.warning(st.session_state["free_talk_words_error"])
        words_output = st.session_state["free_talk_words_output"]
        if words_output:
            st.markdown("#### Words")
            available_words = []
            inventory_matches = 0
            for index, word in enumerate(words_output):
                entry = dictionary.find_exact_german_text(word)
                if entry is None:
                    continue
                inventory_matches += 1
                if not entry.audio_path or not Path(entry.audio_path).is_file():
                    continue
                available_words.append((index, word, entry.audio_path))

            if available_words:
                word_columns = st.columns(min(len(available_words), 5))
                for index, word, audio_path in available_words:
                    button_key = f"free_talk_word_{index}"
                    with word_columns[index % len(word_columns)]:
                        st.button(
                            word,
                            key=button_key,
                            type=(
                                "primary"
                                if word == st.session_state.get("free_talk_selected_word")
                                else "secondary"
                            ),
                            on_click=select_output_word,
                            args=(word, audio_path, button_key),
                            use_container_width=True,
                        )
            elif inventory_matches == 0:
                st.info("The word not identified in the inventory")
            else:
                st.info("No words with available MP3 files were found.")
            if st.session_state["free_talk_selected_word"] is not None:
                audio_status = st.session_state["free_talk_audio_status"]
                if audio_status == "not_found":
                    st.info("The word not identified in the inventory")
                elif audio_status == "audio_unavailable":
                    st.warning("The audio file is not available for this word.")
                elif st.session_state["free_talk_audio_path"]:
                    render_audio_player(
                        st.session_state["free_talk_audio_path"],
                        st.session_state["free_talk_audio_button_key"],
                        yellow_theme=(
                            st.session_state.get("learning_language") == "German"
                        ),
                    )

    st.button(
        "Restart",
        key="free_talk_restart",
        on_click=restart_free_talk,
        args=(dictionary,),
    )
