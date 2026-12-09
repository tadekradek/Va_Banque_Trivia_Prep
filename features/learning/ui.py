import os
from datetime import datetime, timezone

import streamlit as st
from openai import APIError

from components.audio import render_audio_player, select_output_word
from components.response_usage import render_usage
from features.learning.logic import (
    format_polish_translations,
    polish_translation_separator,
    validate_polish_translation_format,
)
from repositories.dictionary import DictionaryDatabase, DictionaryEntry
from repositories.learning_history import (
    LearningHistoryRecord,
    delete_learning_history,
    load_learning_history,
    record_learning_history,
)
from services.ai import create_response, response_statistics
from services.conversation_storage import append_generated_response
from shared.config import (
    DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TEXT_VERBOSITY,
    MODEL_OPTIONS,
    REASONING_EFFORT_HELP,
    REASONING_EFFORT_OPTIONS,
    SAVED_EXAMPLE_SENTENCES_FILE,
    LANGUAGE_LEVELS,
    TEXT_VERBOSITY_HELP,
    TEXT_VERBOSITY_OPTIONS,
)


def clear_learning_item_state() -> None:
    st.session_state["learning_example_sentence"] = None
    st.session_state["learning_example_usage"] = None
    st.session_state["learning_selected_word"] = None
    st.session_state["learning_audio_path"] = None
    st.session_state["learning_audio_status"] = None
    st.session_state["learning_audio_button_key"] = None
    st.session_state["learning_translation_editing_entry_id"] = None


def reset_learning_position() -> None:
    st.session_state["learning_index"] = 0
    st.session_state["learning_lesson_started"] = False
    clear_learning_item_state()


def start_learning_lesson() -> None:
    st.session_state["learning_lesson_started"] = True


def select_learning_level(level: str) -> None:
    st.session_state["learning_level"] = level
    reset_learning_position()


def advance_learning_word(entry_count: int) -> None:
    if entry_count < 1:
        raise ValueError("Cannot advance when the selected category has no words.")
    st.session_state["learning_index"] = (
        st.session_state["learning_index"] + 1
    ) % entry_count
    clear_learning_item_state()


def toggle_learning_example_instructions() -> None:
    st.session_state["learning_example_instructions_open"] = not (
        st.session_state["learning_example_instructions_open"]
    )


def restore_learning_example_instructions() -> None:
    st.session_state["learning_example_instructions"] = (
        DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS
    )


def start_learning_translation_edit(entry_id: str, original_translation: str) -> None:
    st.session_state["learning_translation_editing_entry_id"] = entry_id
    st.session_state[f"learning_translation_draft_{entry_id}"] = (
        original_translation
    )


def render_learning_history_sidebar(dictionary: DictionaryDatabase) -> None:
    try:
        history = load_learning_history()
    except (OSError, ValueError) as error:
        st.sidebar.error(f"Could not load learning history: {error}")
        return

    st.markdown(
        """
        <style>
        [data-testid="stSidebar"] [data-testid="stExpander"] details > div {
            max-height: 55vh;
            overflow-y: auto;
            overscroll-behavior: contain;
            padding-right: 0.25rem;
        }

        [class*="st-key-learning_history_delete_"] button {
            width: 1.75rem !important;
            min-width: 1.75rem !important;
            height: 1.75rem !important;
            min-height: 1.75rem !important;
            padding: 0 !important;
            line-height: 1 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar.expander("Learning history"):
        if not history:
            st.caption("No learning history yet.")
            return

        for record in history:
            entries = [
                entry
                for entry in dictionary.get_entries_by_category(
                    record.category,
                    record.level,
                )
                if entry.german_text.strip() and entry.polish_text.strip()
            ]
            entry_ids = {entry.id for entry in entries}
            trained_count = len(entry_ids.intersection(record.trained_entry_ids))
            details_column, delete_column = st.columns(
                [8, 1],
                vertical_alignment="top",
            )
            with details_column:
                st.markdown(f"**{record.category} · {record.level}**")
                st.caption(
                    f"{record.german_text} — "
                    f"{format_polish_translations(record.polish_text)}"
                )
                st.caption(
                    f"Trained: {trained_count}/{len(entries)} items · "
                    f"Last studied: "
                    f"{record.last_learned_at[:19].replace('T', ' ')} UTC"
                )
            with delete_column:
                if st.button(
                    "x",
                    key=f"learning_history_delete_{record.level}_{record.category}",
                    help="Delete this Learning History entry",
                ):
                    try:
                        delete_learning_history(record.category, record.level)
                    except (OSError, ValueError) as error:
                        st.error(f"Could not delete learning history: {error}")
                    else:
                        st.rerun()


def render_learning(dictionary: DictionaryDatabase) -> None:
    categories = sorted(dictionary.get_categories(), key=str.casefold)
    if not categories:
        st.error("The dictionary does not contain any categories.")
        return

    if st.session_state.get("learning_level") not in LANGUAGE_LEVELS:
        st.session_state["learning_level"] = "A2"
    if st.session_state.get("learning_category") not in categories:
        st.session_state["learning_category"] = categories[0]
    if "learning_index" not in st.session_state:
        st.session_state["learning_index"] = 0
    if "learning_lesson_started" not in st.session_state:
        st.session_state["learning_lesson_started"] = False
    if "learning_example_model" not in st.session_state:
        st.session_state["learning_example_model"] = MODEL_OPTIONS[0]
    elif st.session_state["learning_example_model"] not in MODEL_OPTIONS:
        st.session_state["learning_example_model"] = MODEL_OPTIONS[0]
    if (
        st.session_state.get("learning_example_reasoning_effort")
        not in REASONING_EFFORT_OPTIONS
    ):
        st.session_state["learning_example_reasoning_effort"] = (
            DEFAULT_REASONING_EFFORT
        )
    if (
        st.session_state.get("learning_example_verbosity")
        not in TEXT_VERBOSITY_OPTIONS
    ):
        st.session_state["learning_example_verbosity"] = DEFAULT_TEXT_VERBOSITY
    if "learning_example_max_output_tokens" not in st.session_state:
        st.session_state["learning_example_max_output_tokens"] = 1000
    if "learning_example_instructions" not in st.session_state:
        st.session_state["learning_example_instructions"] = (
            DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS
        )
    if "learning_example_instructions_open" not in st.session_state:
        st.session_state["learning_example_instructions_open"] = False

    german_theme = st.session_state.get("learning_language") == "German"
    if german_theme:
        st.markdown(
            """
            <style>
            [class*="st-key-learning_level_"] button,
            [class*="st-key-learning_level_"] button p {
                font-weight: 700 !important;
            }

            [class*="st-key-learning_level_"] button[kind="primary"] {
                background-color: #ffeb3b !important;
                color: #000000 !important;
                font-weight: 700 !important;
            }

            .st-key-learning_category [role="group"] {
                background-color: #ffeb3b !important;
                color: #000000 !important;
            }

            .st-key-learning_category input[aria-label="Category"] {
                background-color: transparent !important;
                color: #000000 !important;
                font-size: 1rem !important;
                font-weight: 700 !important;
            }

            .st-key-learning_category button[aria-label="Open"] {
                color: #000000 !important;
            }

            [role="progressbar"] [data-testid="stProgressBarTrack"] > div {
                background-color: #ffeb3b !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )

    st.markdown(
        """
        <style>
        [class*="st-key-learning_audio_"] button {
            height: 12.5rem !important;
            min-height: 12.5rem !important;
            white-space: normal !important;
            text-align: center;
        }

        [class*="st-key-learning_audio_"] button,
        [class*="st-key-learning_audio_"] button p {
            font-size: 3rem !important;
            font-weight: 700 !important;
            text-align: center;
        }

        [class*="st-key-learning_audio_"] button p {
            line-height: 1.15;
            white-space: normal !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("Language level")
    level_columns = st.columns(len(LANGUAGE_LEVELS))
    for level, column in zip(LANGUAGE_LEVELS, level_columns):
        with column:
            st.button(
                level,
                key=f"learning_level_{level}",
                type=(
                    "primary"
                    if level == st.session_state["learning_level"]
                    else "secondary"
                ),
                on_click=select_learning_level,
                args=(level,),
                use_container_width=True,
            )

    st.subheader("Category")
    category_column, _, _ = st.columns(3)
    with category_column:
        st.selectbox(
            "Category",
            categories,
            key="learning_category",
            label_visibility="collapsed",
            on_change=reset_learning_position,
        )

    level = st.session_state["learning_level"]
    category = st.session_state["learning_category"]
    configuration = (level, category)
    if st.session_state.get("learning_configuration") != configuration:
        st.session_state["learning_configuration"] = configuration
        st.session_state["learning_index"] = 0
        st.session_state["learning_lesson_started"] = False
        clear_learning_item_state()

    entries = [
        entry
        for entry in dictionary.get_entries_by_category(category, level)
        if entry.german_text.strip() and entry.polish_text.strip()
    ]
    if not entries:
        st.info(f"No complete entries are available for {level} · {category}.")
        return

    if not st.session_state["learning_lesson_started"]:
        st.caption(f"{len(entries)} words available")
        st.button(
            "Start Lesson",
            key="learning_start_lesson",
            on_click=start_learning_lesson,
        )
        return

    index = st.session_state["learning_index"] % len(entries)
    st.session_state["learning_index"] = index
    entry = entries[index]
    item_key = (category, level, entry.id)
    if st.session_state.get("learning_last_recorded_item") != item_key:
        try:
            record_learning_history(
                LearningHistoryRecord(
                    category=category,
                    level=level,
                    entry_id=entry.id,
                    german_text=entry.german_text,
                    polish_text=entry.polish_text,
                    last_learned_at=datetime.now(timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                )
            )
        except (OSError, ValueError) as error:
            st.error(f"Could not save learning history: {error}")
        else:
            st.session_state["learning_last_recorded_item"] = item_key

    st.caption(f"{level} · {category} · {index + 1} of {len(entries)}")
    st.progress((index + 1) / len(entries))
    audio_button_key = f"learning_audio_{entry.id}"
    card_columns = st.columns([1, 4, 1])
    with card_columns[1]:
        word_row = st.columns([8, 1.8], vertical_alignment="center")
        with word_row[0]:
            st.button(
                f"{entry.german_text} — "
                f"{format_polish_translations(entry.polish_text)}",
                key=audio_button_key,
                type="primary",
                on_click=select_output_word,
                args=(
                    entry.german_text,
                    entry.audio_path,
                    audio_button_key,
                    "learning",
                ),
                use_container_width=True,
            )
        with word_row[1]:
            st.button(
                "Edit translation",
                key=f"learning_edit_translation_{entry.id}",
                on_click=start_learning_translation_edit,
                args=(entry.id, entry.polish_text),
                use_container_width=True,
            )
    render_learning_translation_editor(dictionary, entry)

    if st.session_state.get("learning_audio_button_key") == audio_button_key:
        if st.session_state.get("learning_audio_status") == "audio_unavailable":
            st.warning("The audio file is not available for this word.")
        elif st.session_state.get("learning_audio_path"):
            render_audio_player(
                st.session_state["learning_audio_path"],
                audio_button_key,
                yellow_theme=st.session_state.get("learning_language") == "German",
            )

    st.button(
        "Next word →",
        key="learning_next_word",
        on_click=advance_learning_word,
        args=(len(entries),),
        use_container_width=True,
    )

    render_learning_example_sentence(entry, level)


def render_learning_translation_editor(
    dictionary: DictionaryDatabase,
    entry: DictionaryEntry,
) -> None:
    if (
        st.session_state.get("learning_translation_editing_entry_id")
        != entry.id
    ):
        return

    separator = polish_translation_separator(entry.polish_text)
    st.caption(f"Use {separator!r} between Polish translations, as in the inventory.")
    draft_key = f"learning_translation_draft_{entry.id}"
    with st.form(f"learning_translation_edit_form_{entry.id}"):
        st.text_area("Polish translations", key=draft_key)
        save_clicked = st.form_submit_button("Save edits")
        cancel_clicked = st.form_submit_button("Cancel")

    if cancel_clicked:
        st.session_state["learning_translation_editing_entry_id"] = None
        st.rerun()

    if save_clicked:
        try:
            polish_text = validate_polish_translation_format(
                st.session_state[draft_key],
                entry.polish_text,
            )
            dictionary.update_polish_translation(entry.id, polish_text)
        except (KeyError, OSError, ValueError) as error:
            st.error(f"Could not save the translation: {error}")
        else:
            st.session_state["learning_translation_editing_entry_id"] = None
            st.session_state["learning_last_recorded_item"] = None
            st.rerun()


def render_learning_example_sentence(entry: DictionaryEntry, level: str) -> None:
    instruction_open = st.session_state["learning_example_instructions_open"]
    instruction_columns = st.columns([0.85, 0.18, 2.5])
    with instruction_columns[0]:
        st.markdown("**Example sentence instructions**")
    with instruction_columns[1]:
        st.button(
            "↑" if instruction_open else "↓",
            key="learning_toggle_example_instructions",
            help=(
                "Hide example sentence instructions"
                if instruction_open
                else "Show example sentence instructions"
            ),
            on_click=toggle_learning_example_instructions,
            use_container_width=True,
        )
    with instruction_columns[2]:
        if instruction_open:
            st.button(
                "Restore default",
                key="learning_restore_example_instructions",
                on_click=restore_learning_example_instructions,
            )
    if instruction_open:
        st.text_area(
            "Example sentence instructions",
            key="learning_example_instructions",
            height=160,
        )

    st.subheader("Example sentence")
    st.selectbox("Model", MODEL_OPTIONS, key="learning_example_model")
    st.number_input(
        "Maximum output tokens",
        min_value=100,
        max_value=32768,
        step=100,
        key="learning_example_max_output_tokens",
    )
    st.selectbox(
        "Reasoning effort",
        REASONING_EFFORT_OPTIONS,
        key="learning_example_reasoning_effort",
        help=REASONING_EFFORT_HELP,
    )
    st.selectbox(
        "Text verbosity",
        TEXT_VERBOSITY_OPTIONS,
        key="learning_example_verbosity",
        help=TEXT_VERBOSITY_HELP,
    )
    if st.button("Generate example sentence", key="learning_generate_sentence"):
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            st.error("OPENAI_API_KEY is missing. Add it to the project .env file.")
        else:
            instructions = (
                st.session_state["learning_example_instructions"]
                .replace("{level}", level)
                .replace("{german_word}", entry.german_text)
                .replace(
                    "{polish_translation}",
                    format_polish_translations(entry.polish_text),
                )
            )
            with st.spinner("Generating example sentence..."):
                try:
                    response = create_response(
                        api_key=api_key,
                        model=st.session_state["learning_example_model"],
                        instructions=instructions,
                        input=[
                            {
                                "role": "user",
                                "content": (
                                    f"German word or phrase: {entry.german_text}\n"
                                    "Polish meaning: "
                                    f"{format_polish_translations(entry.polish_text)}"
                                ),
                            }
                        ],
                        max_output_tokens=int(
                            st.session_state["learning_example_max_output_tokens"]
                        ),
                        reasoning_effort=st.session_state[
                            "learning_example_reasoning_effort"
                        ],
                        verbosity=st.session_state["learning_example_verbosity"],
                    )
                except APIError as error:
                    st.error(f"OpenAI API request failed: {error}")
                else:
                    if response.output_text.strip():
                        st.session_state["learning_example_sentence"] = (
                            response.output_text
                        )
                        st.session_state["learning_example_usage"] = (
                            response_statistics(response)
                        )
                        try:
                            append_generated_response(
                                SAVED_EXAMPLE_SENTENCES_FILE,
                                response.output_text,
                            )
                        except OSError as error:
                            st.error(
                                "Could not save the generated example sentences: "
                                f"{error}"
                            )
                    else:
                        st.error("The model returned an empty example sentence.")

    if st.session_state.get("learning_example_sentence"):
        with st.chat_message("assistant"):
            st.markdown(st.session_state["learning_example_sentence"])
        render_usage(st.session_state.get("learning_example_usage"))
