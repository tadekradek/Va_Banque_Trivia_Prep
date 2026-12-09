import html
import os
import random
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

import streamlit as st
from openai import APIError

from components.audio import render_audio_player, render_special_character_buttons, select_output_word
from components.response_usage import render_usage
from features.words_only.logic import TranslationAssessment, assess_translation, split_translation_alternatives
from repositories.dictionary import DictionaryDatabase, DictionaryEntry, WordPracticeAttempt
from services.ai import create_response, response_statistics
from services.conversation_storage import append_generated_response
from shared.config import (
    DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_REASONING_EFFORT,
    DEFAULT_TEXT_VERBOSITY,
    DEFAULT_TRANSLATION_MODE,
    LANGUAGE_LEVELS,
    MODEL_OPTIONS,
    REASONING_EFFORT_HELP,
    REASONING_EFFORT_OPTIONS,
    SAVED_EXAMPLE_SENTENCES_FILE,
    TEXT_VERBOSITY_HELP,
    TEXT_VERBOSITY_OPTIONS,
    TRANSLATION_MODES,
)

ASSESSMENT_FEEDBACK_DURATION_SECONDS = 3.0
TRANSLATION_MODE_LABELS = {
    "Polski -> Niemiecki": "Polish → German",
    "Niemiecki -> Polski": "German → Polish",
}


def clear_words_only_item_state() -> None:
    clear_words_only_assessment()
    st.session_state["words_only_example_sentence"] = None
    st.session_state["words_only_example_usage"] = None


def clear_words_only_assessment() -> None:
    st.session_state["words_only_last_assessment"] = None
    st.session_state["words_only_assessment_error"] = None
    st.session_state["words_only_audio_path"] = None
    st.session_state["words_only_audio_status"] = None
    st.session_state["words_only_audio_button_key"] = None
    st.session_state["words_only_important_feedback"] = None


def select_words_only_level(level: str) -> None:
    st.session_state["words_only_level"] = level


def select_words_only_translation_mode(mode: str) -> None:
    st.session_state["words_only_translation_mode"] = mode
    st.session_state["words_only_answer"] = ""
    clear_words_only_item_state()


def restore_words_only_example_instructions() -> None:
    st.session_state["words_only_example_instructions"] = (
        DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS
    )


def toggle_words_only_example_instructions() -> None:
    st.session_state["words_only_example_instructions_open"] = not (
        st.session_state.get("words_only_example_instructions_open", False)
    )


def record_words_only_assessment(
    dictionary: DictionaryDatabase,
    entry_id: str,
    level: str,
    category: str,
    mode: str,
    user_answer: str,
    assessment: TranslationAssessment,
) -> None:
    dictionary.record_practice_attempt(
        WordPracticeAttempt(
            round_id=st.session_state["words_only_round_id"],
            entry_id=entry_id,
            level=level,
            category=category,
            translation_mode=mode,
            user_answer=user_answer,
            expected_answer=assessment.expected_answer,
            outcome=assessment.outcome,
            word_match=assessment.word_match,
            article_match=assessment.article_match,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
    )
    st.session_state["words_only_last_assessment"] = {
        "entry_id": entry_id,
        "assessment": assessment,
        "recorded_at": time.monotonic(),
    }
    st.session_state["words_only_assessment_error"] = None


def submit_words_only_answer(
    dictionary: DictionaryDatabase,
    entry_id: str,
    level: str,
    category: str,
    mode: str,
    expected_answer: str,
    display_answer: str,
    german_target: bool,
) -> None:
    previous_assessment = st.session_state.get("words_only_last_assessment")
    if (
        isinstance(previous_assessment, dict)
        and previous_assessment.get("entry_id") == entry_id
    ):
        return

    answer = st.session_state["words_only_answer"].strip()
    if not answer:
        assessment = TranslationAssessment(
            outcome="incorrect",
            word_match="incorrect",
            article_match=None,
            expected_answer=display_answer,
            feedback="Please enter a translation first.",
        )
    else:
        try:
            assessment = assess_translation(
                answer,
                expected_answer,
                german_target=german_target,
            )
        except ValueError as error:
            st.session_state["words_only_assessment_error"] = (
                f"Could not assess this dictionary entry: {error}"
            )
            return
        if not german_target:
            assessment = replace(assessment, expected_answer=display_answer)

    record_words_only_assessment(
        dictionary,
        entry_id,
        level,
        category,
        mode,
        answer,
        assessment,
    )


def record_words_only_unknown_answer(
    dictionary: DictionaryDatabase,
    entry_id: str,
    level: str,
    category: str,
    mode: str,
    expected_answer: str,
) -> None:
    previous_assessment = st.session_state.get("words_only_last_assessment")
    if (
        isinstance(previous_assessment, dict)
        and previous_assessment.get("entry_id") == entry_id
    ):
        return

    assessment = TranslationAssessment(
        outcome="incorrect",
        word_match="incorrect",
        article_match=None,
        expected_answer=expected_answer,
        feedback="Incorrect.",
    )
    dictionary.add_unknown_word(
        entry_id,
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    record_words_only_assessment(
        dictionary,
        entry_id,
        level,
        category,
        mode,
        "I don't know",
        assessment,
    )


def render_words_only_assessment_feedback(
    assessment: TranslationAssessment,
    elapsed_seconds: float,
) -> None:
    if assessment.outcome == "correct":
        status = "Correct!"
        variant = "correct"
        detail = None
    elif assessment.outcome == "typo":
        status = "Typo!"
        variant = "typo"
        detail = assessment.feedback
    else:
        status = "Incorrect!"
        variant = "incorrect"
        detail = assessment.feedback if assessment.article_match is False else None

    detail_markup = (
        f"<p>{html.escape(detail)}</p>"
        if detail
        else ""
    )
    st.markdown(
        f"""
        <style>
        @keyframes words-only-feedback-dismiss {{
            0%, 85% {{ opacity: 1; max-height: 6rem; margin-bottom: 0.75rem; }}
            100% {{
                opacity: 0;
                max-height: 0;
                margin-bottom: 0;
                padding-top: 0;
                padding-bottom: 0;
                border-top-width: 0;
                border-bottom-width: 0;
            }}
        }}
        .words-only-feedback {{
            box-sizing: border-box;
            overflow: hidden;
            max-height: 6rem;
            margin: 0.5rem 0 0.75rem;
            padding: 0.75rem 1rem;
            border: 1px solid;
            border-left-width: 4px;
            border-radius: 0.5rem;
            animation: words-only-feedback-dismiss
                {ASSESSMENT_FEEDBACK_DURATION_SECONDS:.1f}s ease forwards;
            animation-delay: -{elapsed_seconds:.3f}s;
        }}
        .words-only-feedback p {{ margin: 0.25rem 0 0; }}
        .words-only-feedback--correct {{
            color: #14532d;
            background: #dcfce7;
            border-color: #16a34a;
        }}
        .words-only-feedback--typo {{
            color: #713f12;
            background: #fef3c7;
            border-color: #d97706;
        }}
        .words-only-feedback--incorrect {{
            color: #7f1d1d;
            background: #fee2e2;
            border-color: #dc2626;
        }}
        </style>
        <div
            class="words-only-feedback words-only-feedback--{variant}"
            role="status"
            aria-live="polite"
        >
            <strong>{html.escape(status)}</strong>
            {detail_markup}
        </div>
        """,
        unsafe_allow_html=True,
    )


def start_words_only_round(dictionary: DictionaryDatabase) -> None:
    level = st.session_state["words_only_level"]
    category = st.session_state["words_only_category"]
    entries = [
        entry
        for entry in dictionary.get_entries_by_category(category, level)
        if entry.german_text.strip() and split_translation_alternatives(entry.polish_text)
    ]
    deck = [entry.id for entry in entries]
    random.shuffle(deck)
    st.session_state["words_only_started_configuration_key"] = (
        level,
        category,
        st.session_state["words_only_translation_mode"],
    )
    st.session_state["words_only_deck"] = deck
    st.session_state["words_only_index"] = 0
    st.session_state["words_only_round_id"] = uuid4().hex
    st.session_state["words_only_answer"] = ""
    st.session_state["words_only_polish_variants"] = {
        entry.id: random.choice(split_translation_alternatives(entry.polish_text))
        for entry in entries
    }
    st.session_state["words_only_quiz_started"] = True
    clear_words_only_item_state()


def advance_words_only_word() -> None:
    st.session_state["words_only_index"] += 1
    st.session_state["words_only_answer"] = ""
    clear_words_only_item_state()


def render_words_only(dictionary: DictionaryDatabase) -> None:
    categories = sorted(dictionary.get_categories(), key=str.casefold)
    if not categories:
        st.error("The dictionary does not contain any categories.")
        return

    if "words_only_level" not in st.session_state:
        st.session_state["words_only_level"] = "A2"
    if st.session_state.get("words_only_category") not in categories:
        st.session_state["words_only_category"] = categories[0]
    if "words_only_translation_mode" not in st.session_state:
        st.session_state["words_only_translation_mode"] = DEFAULT_TRANSLATION_MODE
    if "words_only_answer" not in st.session_state:
        st.session_state["words_only_answer"] = ""
    if "words_only_example_model" not in st.session_state:
        st.session_state["words_only_example_model"] = MODEL_OPTIONS[0]
    elif st.session_state["words_only_example_model"] not in MODEL_OPTIONS:
        st.session_state["words_only_example_model"] = MODEL_OPTIONS[0]
    if (
        st.session_state.get("words_only_example_reasoning_effort")
        not in REASONING_EFFORT_OPTIONS
    ):
        st.session_state["words_only_example_reasoning_effort"] = (
            DEFAULT_REASONING_EFFORT
        )
    if (
        st.session_state.get("words_only_example_verbosity")
        not in TEXT_VERBOSITY_OPTIONS
    ):
        st.session_state["words_only_example_verbosity"] = DEFAULT_TEXT_VERBOSITY
    if "words_only_example_max_output_tokens" not in st.session_state:
        st.session_state["words_only_example_max_output_tokens"] = 1000
    if "words_only_example_instructions" not in st.session_state:
        st.session_state["words_only_example_instructions"] = (
            DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS
        )
    if "words_only_example_instructions_open" not in st.session_state:
        st.session_state["words_only_example_instructions_open"] = False

    quiz_tab, important_words_tab, unknown_words_tab = st.tabs(
        ["Words only", "Important words", "Words I didn't know"]
    )
    with quiz_tab:
        render_words_only_quiz(dictionary, categories)
    with important_words_tab:
        render_word_inventory(
            dictionary,
            dictionary.get_important_words(),
            inventory="important",
        )
    with unknown_words_tab:
        render_word_inventory(
            dictionary,
            dictionary.get_unknown_words(),
            inventory="unknown",
        )


def render_words_only_quiz(
    dictionary: DictionaryDatabase,
    categories: list[str],
) -> None:
    if "words_only_level" not in st.session_state:
        st.session_state["words_only_level"] = "A2"

    german_theme = st.session_state.get("learning_language") == "German"
    if german_theme:
        st.markdown(
            """
            <style>
            [class*="st-key-words_only_level_"] button,
            [class*="st-key-words_only_translation_mode_"] button {
                font-weight: 700 !important;
            }

            [class*="st-key-words_only_level_"] button p,
            [class*="st-key-words_only_translation_mode_"] button p {
                font-weight: 700 !important;
            }

            [class*="st-key-words_only_level_"] button[kind="primary"],
            [class*="st-key-words_only_translation_mode_"] button[kind="primary"] {
                background-color: #ffeb3b !important;
                color: #000000 !important;
                font-weight: 700 !important;
            }

            .st-key-words_only_category [role="group"] {
                background-color: #ffeb3b !important;
                color: #000000 !important;
            }

            .st-key-words_only_category input[aria-label="Category"] {
                background-color: transparent !important;
                color: #000000 !important;
                font-size: 1rem !important;
                font-weight: 700 !important;
            }

            .st-key-words_only_category button[aria-label="Open"] {
                color: #000000 !important;
            }

            [role="progressbar"] [data-testid="stProgressBarTrack"] > div {
                background-color: #ffeb3b !important;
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
                key=f"words_only_level_{level}",
                type=(
                    "primary"
                    if level == st.session_state["words_only_level"]
                    else "secondary"
                ),
                on_click=select_words_only_level,
                args=(level,),
                use_container_width=True,
            )

    st.subheader("Category")
    category_column, _, _ = st.columns(3)
    with category_column:
        st.selectbox(
            "Category",
            categories,
            key="words_only_category",
            label_visibility="collapsed",
        )
    st.subheader("Translation")
    mode_columns = st.columns(2)
    for mode, column in zip(TRANSLATION_MODES, mode_columns):
        with column:
            st.button(
                TRANSLATION_MODE_LABELS[mode],
                key=f"words_only_translation_mode_{mode}",
                type=(
                    "primary"
                    if mode == st.session_state["words_only_translation_mode"]
                    else "secondary"
                ),
                on_click=select_words_only_translation_mode,
                args=(mode,),
                use_container_width=True,
            )

    level = st.session_state["words_only_level"]
    category = st.session_state["words_only_category"]
    mode = st.session_state["words_only_translation_mode"]
    configuration_key = (level, category, mode)
    entries = [
        entry
        for entry in dictionary.get_entries_by_category(category, level)
        if entry.german_text.strip() and split_translation_alternatives(entry.polish_text)
    ]
    if (
        st.session_state.get("words_only_started_configuration_key")
        != configuration_key
    ):
        st.session_state["words_only_quiz_started"] = False
        st.session_state["words_only_deck"] = []
        clear_words_only_item_state()

    if not entries:
        st.info(f"No complete entries are available for {level} · {category}.")
        return

    if not st.session_state.get("words_only_quiz_started"):
        st.caption(f"{len(entries)} words available")
        st.button(
            "Start quiz",
            key="words_only_start_quiz",
            on_click=start_words_only_round,
            args=(dictionary,),
        )
        return

    entry_by_id = {entry.id: entry for entry in entries}
    deck = st.session_state["words_only_deck"]
    index = st.session_state["words_only_index"]
    if index >= len(deck):
        st.subheader("Round summary")
        round_statistics = dictionary.get_practice_round_statistics(
            st.session_state["words_only_round_id"]
        )
        summary_columns = st.columns(5)
        for column, label, value in zip(
            summary_columns,
            ("Attempts", "Words tried", "Correct", "Incorrect", "Typos"),
            (
                round_statistics["attempts"],
                round_statistics["words_attempted"],
                round_statistics["correct"],
                round_statistics["incorrect"],
                round_statistics["typos"],
            ),
        ):
            column.metric(label, value)

        word_statistics = dictionary.get_word_practice_statistics(deck)
        st.table(
            [
                {
                    "German": entry.german_text,
                    "Polish": entry.polish_text,
                    "Attempts": word_statistics[entry.id]["attempts"],
                    "Correct": word_statistics[entry.id]["correct"],
                    "Incorrect": word_statistics[entry.id]["incorrect"],
                    "Typos": word_statistics[entry.id]["typos"],
                }
                for entry in entries
            ]
        )
        st.button(
            "Start new round",
            key="words_only_start_new_round",
            on_click=start_words_only_round,
            args=(dictionary,),
        )
        return

    entry = entry_by_id[deck[index]]
    german_target = mode == "Polski -> Niemiecki"
    polish_variant = st.session_state["words_only_polish_variants"][entry.id]
    source_text = polish_variant if german_target else entry.german_text
    source_language = "Polish" if german_target else "German"
    target_language = "German" if german_target else "Polish"

    st.caption(f"{index + 1} out of {len(deck)} available")
    st.progress((index + 1) / len(deck))
    st.caption(f"Translate from {source_language} to {target_language}")
    checked_assessment = st.session_state.get("words_only_last_assessment")
    answer_matches_current = (
        isinstance(checked_assessment, dict)
        and checked_assessment.get("entry_id") == entry.id
    )
    left_column, right_column = st.columns(2, gap="large")
    with right_column:
        if german_target:
            render_special_character_buttons(
                ("ä", "ö", "ü", "ß", "Ä", "Ö", "Ü", "ẞ"),
                input_key="words_only_answer",
                yellow_theme=german_theme,
            )
        expected_answer = (
            entry.german_text if german_target else entry.polish_text
        )
        display_answer = (
            entry.german_text if german_target else polish_variant
        )
        with st.form("words_only_translation_form", enter_to_submit=True):
            st.text_input("Your translation", key="words_only_answer")
            st.form_submit_button(
                "Check",
                key="words_only_check_translation",
                disabled=answer_matches_current,
                on_click=submit_words_only_answer,
                args=(
                    dictionary,
                    entry.id,
                    level,
                    category,
                    mode,
                    expected_answer,
                    display_answer,
                    german_target,
                ),
            )
        st.button(
            "I don't know",
            key=f"words_only_unknown_{entry.id}",
            disabled=answer_matches_current,
            on_click=record_words_only_unknown_answer,
            args=(
                dictionary,
                entry.id,
                level,
                category,
                mode,
                display_answer,
            )
        )
        assessment_error = st.session_state.get("words_only_assessment_error")
        if assessment_error:
            st.error(assessment_error)

        st.button(
            "Next word →",
            key="words_only_next_word",
            on_click=advance_words_only_word,
            disabled=not answer_matches_current,
            use_container_width=True,
        )

    with left_column:
        st.markdown(f"### {source_text}")
        if answer_matches_current:
            assessment = checked_assessment["assessment"]
            recorded_at = checked_assessment.get("recorded_at")
            elapsed_seconds = (
                max(0.0, time.monotonic() - recorded_at)
                if isinstance(recorded_at, (int, float))
                else 0.0
            )
            if elapsed_seconds < ASSESSMENT_FEEDBACK_DURATION_SECONDS:
                render_words_only_assessment_feedback(
                    assessment,
                    elapsed_seconds,
                )

            if assessment.outcome in ("correct", "typo"):
                audio_button_key = f"words_only_audio_{entry.id}"
                st.button(
                    "Play audio",
                    key=audio_button_key,
                    on_click=select_output_word,
                    args=(
                        entry.german_text,
                        entry.audio_path,
                        audio_button_key,
                        "words_only",
                    ),
                    use_container_width=False,
                )
                audio_status = st.session_state.get("words_only_audio_status")
                if (
                    st.session_state.get("words_only_audio_button_key")
                    == audio_button_key
                ):
                    if audio_status == "audio_unavailable":
                        st.warning("The audio file is not available for this word.")
                    elif st.session_state.get("words_only_audio_path"):
                        render_audio_player(
                            st.session_state["words_only_audio_path"],
                            audio_button_key,
                            yellow_theme=german_theme,
                        )

        if answer_matches_current:
            word_statistics = dictionary.get_word_practice_statistics([entry.id])[
                entry.id
            ]
            st.caption(
                "All-time for this word: "
                f'{word_statistics["attempts"]} attempts · '
                f'{word_statistics["correct"]} correct · '
                f'{word_statistics["incorrect"]} incorrect · '
                f'{word_statistics["typos"]} typo occurrences'
            )

            if st.button(
                "Add to important words",
                key=f"words_only_add_important_{entry.id}",
            ):
                added = dictionary.add_important_word(
                    entry.id,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                st.session_state["words_only_important_feedback"] = {
                    "entry_id": entry.id,
                    "message": (
                        "Added to important words"
                        if added
                        else "Already marked as important"
                    ),
                }
            feedback = st.session_state.get("words_only_important_feedback")
            if isinstance(feedback, dict) and feedback.get("entry_id") == entry.id:
                st.info(feedback["message"])

    instruction_open = st.session_state["words_only_example_instructions_open"]
    instruction_columns = st.columns([0.85, 0.18, 2.5])
    with instruction_columns[0]:
        st.markdown("**Example sentence instructions**")
    with instruction_columns[1]:
        st.button(
            "↑" if instruction_open else "↓",
            key="words_only_toggle_example_instructions",
            help=(
                "Hide example sentence instructions"
                if instruction_open
                else "Show example sentence instructions"
            ),
            on_click=toggle_words_only_example_instructions,
            use_container_width=True,
        )
    with instruction_columns[2]:
        if instruction_open:
            st.button(
                "Restore default",
                key="words_only_restore_example_instructions",
                on_click=restore_words_only_example_instructions,
            )
    if instruction_open:
        st.text_area(
            "Example sentence instructions",
            key="words_only_example_instructions",
            height=160,
        )

    st.subheader("Example sentence")
    st.selectbox(
        "Model",
        MODEL_OPTIONS,
        key="words_only_example_model",
    )
    st.number_input(
        "Maximum output tokens",
        min_value=100,
        max_value=32768,
        step=100,
        key="words_only_example_max_output_tokens",
    )
    st.selectbox(
        "Reasoning effort",
        REASONING_EFFORT_OPTIONS,
        key="words_only_example_reasoning_effort",
        help=REASONING_EFFORT_HELP,
    )
    st.selectbox(
        "Text verbosity",
        TEXT_VERBOSITY_OPTIONS,
        key="words_only_example_verbosity",
        help=TEXT_VERBOSITY_HELP,
    )
    if st.button("Generate example sentence", key="words_only_generate_sentence"):
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            st.error("OPENAI_API_KEY is missing. Add it to the project .env file.")
        else:
            instructions = (
                st.session_state["words_only_example_instructions"]
                .replace("{level}", level)
                .replace("{german_word}", entry.german_text)
                .replace("{polish_translation}", polish_variant)
            )
            with st.spinner("Generating example sentence..."):
                try:
                    response = create_response(
                        api_key=api_key,
                        model=st.session_state["words_only_example_model"],
                        instructions=instructions,
                        input=[
                            {
                                "role": "user",
                                "content": (
                                    f"German word or phrase: {entry.german_text}\n"
                                    f"Polish meaning: {polish_variant}"
                                ),
                            }
                        ],
                        max_output_tokens=int(
                            st.session_state[
                                "words_only_example_max_output_tokens"
                            ]
                        ),
                        reasoning_effort=st.session_state[
                            "words_only_example_reasoning_effort"
                        ],
                        verbosity=st.session_state["words_only_example_verbosity"],
                    )
                except APIError as error:
                    st.error(f"OpenAI API request failed: {error}")
                else:
                    if response.output_text.strip():
                        st.session_state["words_only_example_sentence"] = (
                            response.output_text
                        )
                        st.session_state["words_only_example_usage"] = (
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

    if st.session_state.get("words_only_example_sentence"):
        with st.chat_message("assistant"):
            st.markdown(st.session_state["words_only_example_sentence"])
        render_usage(st.session_state.get("words_only_example_usage"))


def render_word_inventory(
    dictionary: DictionaryDatabase,
    entries: list[DictionaryEntry],
    *,
    inventory: Literal["important", "unknown"],
) -> None:
    if not entries:
        if inventory == "important":
            st.info("No important words have been added yet.")
        else:
            st.info("There are no unknown words yet.")
        return

    grouped_entries: dict[str, list[DictionaryEntry]] = {}
    for entry in entries:
        grouped_entries.setdefault(entry.category, []).append(entry)

    state_prefix = f"{inventory}_words"
    for category, category_entries in grouped_entries.items():
        st.subheader(category)
        for entry in category_entries:
            button_key = f"{inventory}_word_audio_{entry.id}"
            remove_key = f"{inventory}_word_remove_{entry.id}"
            with st.container(border=True):
                german_column, polish_column, remove_column = st.columns(
                    [1, 1, 0.12],
                    gap="small",
                    vertical_alignment="center",
                )
                with german_column:
                    st.button(
                        entry.german_text,
                        key=button_key,
                        on_click=select_output_word,
                        args=(
                            entry.german_text,
                            entry.audio_path,
                            button_key,
                            state_prefix,
                        ),
                        use_container_width=True,
                    )
                with polish_column:
                    st.write(", ".join(split_translation_alternatives(entry.polish_text)))
                with remove_column:
                    if st.button(
                        "x",
                        key=remove_key,
                        help="Remove this word from the list",
                    ):
                        removed = (
                            dictionary.remove_important_word(entry.id)
                            if inventory == "important"
                            else dictionary.remove_unknown_word(entry.id)
                        )
                        if not removed:
                            st.error("Could not remove this word from the list.")
                        else:
                            if (
                                st.session_state.get(
                                    f"{state_prefix}_audio_button_key"
                                )
                                == button_key
                            ):
                                st.session_state[f"{state_prefix}_audio_path"] = None
                                st.session_state[f"{state_prefix}_audio_status"] = None
                                st.session_state[
                                    f"{state_prefix}_audio_button_key"
                                ] = None
                            st.rerun()

                if (
                    st.session_state.get(f"{state_prefix}_audio_button_key")
                    == button_key
                ):
                    if (
                        st.session_state.get(f"{state_prefix}_audio_status")
                        == "audio_unavailable"
                    ):
                        st.warning("The audio file is not available for this word.")
                    elif st.session_state.get(f"{state_prefix}_audio_path"):
                        render_audio_player(
                            st.session_state[f"{state_prefix}_audio_path"],
                            button_key,
                            yellow_theme=(
                                st.session_state.get("learning_language") == "German"
                            ),
                        )
