import ast
import os
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import streamlit as st
from dotenv import load_dotenv

from components.image_display import (
    fit_image as _fit_image,
    load_display_image as _load_display_image,
    render_bounded_image,
)
from features.paintings_world.data import (
    Painting,
    load_painting_images,
    load_paintings,
)
from features.paintings_world.history import (
    QuizHistory,
    QuizRecord,
    advance_quiz,
    clear_quiz_history,
    delete_quiz,
    finish_quiz,
    load_quiz_history,
    quiz_statistics,
    record_quiz_item_result,
    start_quiz,
)
from features.paintings_world.learning_history import (
    LearningHistory,
    advance_learning_session,
    clear_learning_history,
    delete_learning_session,
    finish_learning_session,
    load_learning_history,
    start_learning_session,
)
from features.paintings_world.matching import matching_title, matches_answer
from features.paintings_world.upload import (
    ExactDuplicateError,
    PaintingDetails,
    SimilarPainting,
    SimilarTitlesError,
    add_painting,
    delete_painting,
    validate_image_upload,
)
from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from shared.chatbot_instructions import load_chatbot_instructions
from shared.openai_ui import read_ai_settings, render_openai_settings, render_token_usage
from services.ai import (
    AI_API_ERRORS,
    api_key_env_name,
    create_response,
    response_statistics,
)
from shared.config import DEFAULT_MAX_OUTPUT_TOKENS, PROJECT_DIR


_QUIZ_HINT_INSTRUCTIONS_FILE = "paintings_world_quiz_tab_chat_1_hint.txt"
_QUIZ_REVEALED_INSTRUCTIONS_FILE = (
    "paintings_world_quiz_tab_chat_1_revealed.txt"
)
_LEARN_INSTRUCTIONS_FILE = "paintings_world_learn_tab_chat_1.txt"
_UPLOAD_FIXED_PROMPT_FILE = (
    "paintings_world_upload_database_fixed_prompt.txt"
)
_UPLOAD_GPT_FIELD_KEYS = (
    "paintings_world_upload_polish_title",
    "paintings_world_upload_english_title",
    "paintings_world_upload_artist",
    "paintings_world_upload_category",
    "paintings_world_upload_subcategory",
    "paintings_world_upload_year",
)
_UPLOAD_GPT_PENDING_VALUES_KEY = "paintings_world_upload_gpt_pending_values"
_UPLOAD_IMAGE_WIDGET_GENERATION_KEY = (
    "paintings_world_upload_image_widget_generation"
)
_UPLOAD_RESET_PENDING_KEY = "paintings_world_upload_reset_pending"
_UPLOAD_MAX_OUTPUT_TOKENS = 1200
_FEEDBACK_STYLE = """
<style>
.paintings-world-feedback {
    display: inline-block;
    box-sizing: border-box;
    width: 100%;
    margin: 0.25rem 0 0.6rem;
    padding: 0.45rem 0.75rem;
    border-radius: 0.6rem;
    font-weight: 700;
    animation: paintings-world-feedback-hide 3s forwards;
}
.paintings-world-feedback-correct {
    color: #155724;
    background: #d4edda;
}
.paintings-world-feedback-incorrect {
    color: #721c24;
    background: #f8d7da;
}
@keyframes paintings-world-feedback-hide {
    0%, 86% { opacity: 1; }
    100% { opacity: 0; display: none; }
}
[class*="st-key-paintings_world_"] button {
    min-height: 2.8rem;
}
[class*="st-key-paintings_world_stage"] {
    width: 100%;
    max-width: none;
    margin-left: 0;
    margin-right: 0;
}
[class*="st-key-paintings_world_stage"] [data-testid="column"]:first-child {
    padding-left: 0 !important;
}
.paintings-world-image-frame {
    box-sizing: border-box;
    display: flex;
    width: min(800px, 100%);
    height: 600px;
    align-items: center;
    justify-content: flex-start;
    margin: 0;
}
.paintings-world-image-frame img {
    display: block;
    width: auto;
    height: auto;
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
}
.paintings-world-image-frame-centered {
    justify-content: center;
}
[class*="st-key-paintings_world_title_answer_field"] input:disabled,
[class*="st-key-paintings_world_artist_answer_field"] input:disabled {
    background-color: #35c76f !important;
    color: #000000 !important;
    -webkit-text-fill-color: #000000 !important;
    border-color: #111111 !important;
    font-weight: 700 !important;
    opacity: 1 !important;
}
[class*="st-key-paintings_world_title_answer_field"] [data-baseweb="input"],
[class*="st-key-paintings_world_artist_answer_field"] [data-baseweb="input"] {
    background-color: #35c76f !important;
    border-color: #111111 !important;
}
[class*="st-key-paintings_world_chat_controls"] button {
    width: 25% !important;
    min-width: 11rem;
}
[class*="st-key-paintings_world_reveal_"] button {
    text-align: center !important;
}
</style>
"""


def _render_feedback(status: str | None, displayed_at: float | None) -> None:
    if status not in {"correct", "incorrect"}:
        return
    if displayed_at is None:
        return
    remaining_seconds = 3 - (time.monotonic() - displayed_at)
    if remaining_seconds <= 0:
        return
    label = "Correct" if status == "correct" else "Incorrect"
    style = f"paintings-world-feedback-{status}"
    st.markdown(
        f'<div role="status" class="paintings-world-feedback {style}" '
        f'style="animation-duration: {remaining_seconds:.3f}s">{label}</div>',
        unsafe_allow_html=True,
    )


@st.dialog("Clear quiz history", width="small", dismissible=True)
def _confirm_clear_quiz_history() -> None:
    st.write("Are you sure you want to remove whole Quiz history?")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key="paintings_world_confirm_clear_button",
            type="primary",
            use_container_width=True,
        ):
            try:
                clear_quiz_history()
            except OSError as error:
                st.error(f"Could not clear quiz history: {error}")
            else:
                st.session_state["paintings_world_chat"] = {}
                st.rerun()
    with no_column:
        if st.button(
            "No",
            key="paintings_world_cancel_clear",
            use_container_width=True,
        ):
            st.rerun()


@st.dialog("Clear Learn history", width="small", dismissible=True)
def _confirm_clear_learning_history() -> None:
    st.write("Are you sure you want to remove whole Learn history?")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key="paintings_world_confirm_clear_learn_button",
            type="primary",
            use_container_width=True,
        ):
            try:
                clear_learning_history()
            except OSError as error:
                st.error(f"Could not clear Learn history: {error}")
            else:
                st.rerun()
    with no_column:
        if st.button(
            "No",
            key="paintings_world_cancel_clear_learn",
            use_container_width=True,
        ):
            st.rerun()


@st.dialog("Quiz history", width="medium", dismissible=True)
def _show_quiz_history_dialog(quiz: QuizRecord) -> None:
    category_label = ", ".join(quiz.categories) or "All categories"
    time_label = quiz.started_at[:16].replace("T", " ")
    statistics = quiz_statistics(quiz)
    st.caption(f"{category_label} · {time_label} UTC")
    available_items = (
        str(statistics.total_available_items)
        if statistics.total_available_items is not None
        else "not recorded for this older quiz"
    )
    st.write(f"Available paintings in the selected quiz: {available_items}")
    title_column, author_column = st.columns(2)
    with title_column:
        st.markdown("**Title**")
        st.write(f"Knew on the first attempt: {statistics.title.knew_first_attempt}")
        if statistics.title.first_attempt_items:
            st.caption(
                "Titles: " + ", ".join(statistics.title.first_attempt_items)
            )
        st.write(f"Revealed: {statistics.title.revealed}")
        st.write(
            "Initially missed, eventually identified: "
            f"{statistics.title.eventually_identified}"
        )
    with author_column:
        st.markdown("**Author**")
        st.write(f"Knew on the first attempt: {statistics.author.knew_first_attempt}")
        if statistics.author.first_attempt_items:
            st.caption(
                "Authors: " + ", ".join(statistics.author.first_attempt_items)
            )
        st.write(f"Revealed: {statistics.author.revealed}")
        st.write(
            "Initially missed, eventually identified: "
            f"{statistics.author.eventually_identified}"
        )
    st.write(f"Items revealed: {statistics.revealed}")
    st.write(f"Did not know at all before reveal: {statistics.did_not_know_at_all}")
    if statistics.tracked < len(quiz.painting_ids):
        st.caption(
            "Performance tracking is unavailable for older quiz items: "
            f"{statistics.tracked}/{len(quiz.painting_ids)} items tracked."
        )


def _render_quiz_history(
    history: QuizHistory,
    current_quiz_id: str | None,
) -> None:
    with st.sidebar.expander("Painting quiz history", expanded=False):
        if not history.quizzes:
            st.caption("No painting quizzes saved yet.")
        else:
            for quiz in reversed(history.quizzes):
                time_label = quiz.started_at[:16].replace("T", " ")
                category_label = ", ".join(quiz.categories) or "All categories"
                details_column, delete_column = st.columns([5, 1])
                with details_column:
                    active_label = (
                        " · active"
                        if quiz.quiz_id == current_quiz_id
                        else ""
                    )
                    if st.button(
                        f"{category_label} · {time_label} UTC{active_label} · "
                        f"{len(quiz.painting_ids)} paintings",
                        key=f"paintings_world_open_quiz_{quiz.quiz_id}",
                        use_container_width=True,
                    ):
                        _show_quiz_history_dialog(quiz)
                with delete_column:
                    if st.button(
                        "x",
                        key=f"paintings_world_delete_quiz_{quiz.quiz_id}",
                        help="Delete this quiz and remove its displays from totals",
                    ):
                        try:
                            delete_quiz(quiz.quiz_id)
                        except (OSError, ValueError) as error:
                            st.error(f"Could not delete the quiz: {error}")
                        else:
                            st.rerun()

        if history.quizzes:
            if st.button(
                "Clear all quiz history",
                key="paintings_world_clear_history",
            ):
                _confirm_clear_quiz_history()


def _render_learning_history(
    history: LearningHistory,
    current_session_id: str | None,
) -> None:
    with st.sidebar.expander("Learn browsing history", expanded=False):
        if not history.sessions:
            st.caption("No Learn sessions saved yet.")
        else:
            for session in reversed(history.sessions):
                time_label = session.started_at[:16].replace("T", " ")
                details_column, delete_column = st.columns([5, 1])
                with details_column:
                    active_label = (
                        " · active"
                        if session.session_id == current_session_id
                        else ""
                    )
                    st.caption(
                        f"{session.category} · "
                        f"{len(session.viewed_painting_ids)}/"
                        f"{len(session.painting_order)} paintings · "
                        f"{time_label} UTC{active_label}"
                    )
                with delete_column:
                    if st.button(
                        "x",
                        key=f"paintings_world_delete_learn_{session.session_id}",
                        help="Delete this Learn browsing history entry",
                    ):
                        try:
                            delete_learning_session(session.session_id)
                        except (OSError, ValueError) as error:
                            st.error(f"Could not delete the Learn session: {error}")
                        else:
                            st.rerun()

            if st.button(
                "Clear Learn history",
                key="paintings_world_clear_learn_history",
            ):
                _confirm_clear_learning_history()


def _show_history_error(error: Exception) -> None:
    st.error(f"Could not update painting quiz history: {error}")


def _render_painting_details(painting: Painting) -> None:
    for label, value in painting.details:
        st.markdown(f"**{label}:** {value}")


def _render_revealed_answers(painting: Painting, item_key: str) -> None:
    st.markdown("**Painting title**")
    with st.container(
        key=f"paintings_world_title_answer_field_{item_key}"
    ):
        st.text_input(
            "Painting title",
            value=painting.polish_title,
            key=f"{item_key}_title_locked",
            disabled=True,
            label_visibility="collapsed",
        )

    st.markdown("**Artist**")
    with st.container(
        key=f"paintings_world_artist_answer_field_{item_key}"
    ):
        st.text_input(
            "Artist",
            value=painting.artist,
            key=f"{item_key}_artist_locked",
            disabled=True,
            label_visibility="collapsed",
        )
    _render_painting_details(painting)


def _check_title_answer(
    painting: Painting,
    item_key: str,
    quiz_id: str,
    item_index: int,
) -> None:
    feedback_key = f"{item_key}_title_feedback"
    matched_title = matching_title(
        st.session_state.get(f"{item_key}_title_input", ""),
        painting,
    )
    st.session_state[feedback_key] = "correct" if matched_title else "incorrect"
    st.session_state[f"{feedback_key}_time"] = time.monotonic()
    if matched_title:
        st.session_state[f"{item_key}_title_solved"] = True
        st.session_state[f"{item_key}_title_correct"] = matched_title
    else:
        st.session_state[f"{item_key}_title_had_incorrect_answer"] = True
    _persist_quiz_item_result(item_key, quiz_id, item_index, painting)


def _check_artist_answer(
    painting: Painting,
    item_key: str,
    quiz_id: str,
    item_index: int,
) -> None:
    feedback_key = f"{item_key}_artist_feedback"
    is_correct = matches_answer(
        st.session_state.get(f"{item_key}_artist_input", ""),
        painting.artist,
    )
    st.session_state[feedback_key] = "correct" if is_correct else "incorrect"
    st.session_state[f"{feedback_key}_time"] = time.monotonic()
    if is_correct:
        st.session_state[f"{item_key}_artist_solved"] = True
    else:
        st.session_state[f"{item_key}_artist_had_incorrect_answer"] = True
    _persist_quiz_item_result(item_key, quiz_id, item_index, painting)


def _persist_quiz_item_result(
    item_key: str,
    quiz_id: str,
    item_index: int,
    painting: Painting,
    *,
    revealed: bool = False,
) -> bool:
    try:
        record_quiz_item_result(
            quiz_id,
            item_index,
            title_solved=st.session_state.get(f"{item_key}_title_solved", False),
            artist_solved=st.session_state.get(f"{item_key}_artist_solved", False),
            title_had_incorrect_answer=st.session_state.get(
                f"{item_key}_title_had_incorrect_answer",
                False,
            ),
            artist_had_incorrect_answer=st.session_state.get(
                f"{item_key}_artist_had_incorrect_answer",
                False,
            ),
            revealed=revealed,
            polish_title=painting.polish_title,
            artist_name=painting.artist,
        )
    except (OSError, ValueError) as error:
        st.session_state["paintings_world_quiz_performance_error"] = (
            f"Could not save quiz performance: {error}"
        )
        return False
    return True


def _render_guessing(
    painting: Painting,
    item_key: str,
    quiz_id: str,
    item_index: int,
    progress_total: int,
) -> bool:
    title_solved_key = f"{item_key}_title_solved"
    artist_solved_key = f"{item_key}_artist_solved"
    revealed_key = f"{item_key}_revealed"
    title_feedback_key = f"{item_key}_title_feedback"
    artist_feedback_key = f"{item_key}_artist_feedback"

    is_revealed = st.session_state.get(revealed_key, False)
    title_solved = st.session_state.get(title_solved_key, False)
    artist_solved = st.session_state.get(artist_solved_key, False)
    correct_title = st.session_state.get(
        f"{item_key}_title_correct",
        painting.polish_title if is_revealed else "",
    )
    if is_revealed:
        correct_title = painting.polish_title
    correct_artist = painting.artist

    title_locked = is_revealed or title_solved
    st.caption(f"{item_index + 1}/{progress_total} paintings")
    st.markdown("**Painting title**")
    with st.container(
        key=f"paintings_world_title_answer_field_{item_key}"
    ):
        st.text_input(
            "Painting title",
            value=correct_title if title_locked else "",
            key=(
                f"{item_key}_title_locked"
                if title_locked
                else f"{item_key}_title_input"
            ),
            placeholder="Polish or English title",
            disabled=title_locked,
            label_visibility="collapsed",
        )
    if not title_locked:
        st.button(
            "Check title",
            key=f"paintings_world_check_title_{item_key}",
            on_click=_check_title_answer,
            args=(painting, item_key, quiz_id, item_index),
            use_container_width=True,
        )
    _render_feedback(
        st.session_state.get(title_feedback_key),
        st.session_state.get(f"{title_feedback_key}_time"),
    )

    st.markdown("**Artist**")
    artist_locked = is_revealed or artist_solved
    with st.container(
        key=f"paintings_world_artist_answer_field_{item_key}"
    ):
        st.text_input(
            "Artist",
            value=correct_artist if artist_locked else "",
            key=(
                f"{item_key}_artist_locked"
                if artist_locked
                else f"{item_key}_artist_input"
            ),
            placeholder="Artist name",
            disabled=artist_locked,
            label_visibility="collapsed",
        )
    if not artist_locked:
        st.button(
            "Check artist",
            key=f"paintings_world_check_artist_{item_key}",
            on_click=_check_artist_answer,
            args=(painting, item_key, quiz_id, item_index),
            use_container_width=True,
        )
    _render_feedback(
        st.session_state.get(artist_feedback_key),
        st.session_state.get(f"{artist_feedback_key}_time"),
    )

    if not is_revealed and not (title_solved and artist_solved):
        if st.button(
            "Reveal",
            key=f"paintings_world_reveal_{item_key}",
            use_container_width=True,
        ):
            if _persist_quiz_item_result(
                item_key,
                quiz_id,
                item_index,
                painting,
                revealed=True,
            ):
                st.session_state[revealed_key] = True
                st.rerun()

    answers_complete = is_revealed or (title_solved and artist_solved)
    if answers_complete:
        _render_painting_details(painting)
    return answers_complete


def _render_chat(
    painting: Painting,
    item_key: str,
    answers_revealed: bool,
    instructions_file: str,
) -> None:
    inventory_reference = "\n".join(
        [
            f"- Polish title: {painting.polish_title}",
            f"- English title: {painting.english_title}",
            f"- Artist: {painting.artist}",
            *[f"- {label}: {value}" for label, value in painting.details],
        ]
    )
    default_context = (
        "Private painting reference for your answer:\n"
        f"{inventory_reference}"
    )
    try:
        default_instructions = load_chatbot_instructions(instructions_file)
    except (OSError, ValueError) as error:
        st.error(f"Could not load chatbot instructions: {error}")
        return

    all_chat = st.session_state.setdefault("paintings_world_chat", {})
    messages = all_chat.setdefault(item_key, [])

    def render_chat(max_tokens: int) -> str | None:
        st.subheader("Ask about this painting")
        st.caption(
            "Before revealing the answer, the assistant can only give "
            "non-identifying hints. Reveal the painting to ask it anything "
            "about the artwork."
            if not answers_revealed
            else "The assistant can now answer questions using the painting "
            "inventory and broader art-history knowledge."
        )
        for message in messages:
            with st.chat_message(message["role"]):
                st.write(message["content"])
                usage = message.get("usage")
                if usage:
                    render_token_usage(
                        input_tokens=usage["input_tokens"],
                        output_tokens=usage["output_tokens"],
                        output_token_limit=usage.get(
                            "output_token_limit",
                            max_tokens,
                        ),
                        reasoning_tokens=usage["reasoning_tokens"],
                        model=(
                            usage.get("model")
                            if isinstance(usage.get("model"), str)
                            else None
                        ),
                        cached_input_tokens=usage.get(
                            "cached_input_tokens"
                        ),
                        cache_write_tokens=usage.get("cache_write_tokens"),
                    )

        question = st.chat_input(
            "Ask for a hint" if not answers_revealed else "Ask about the painting",
            key=f"paintings_world_chat_input_{item_key}",
            max_chars=MAX_MESSAGE_CHARS,
        )
        if st.button(
            "Clear conversation",
            key=f"paintings_world_clear_chat_{item_key}",
        ):
            all_chat[item_key] = []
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
        key_prefix=f"paintings_world_{item_key}",
        default_instructions=default_instructions,
        default_context=default_context,
        render_chat=render_chat,
    )

    if not question:
        return
    question = question.strip()
    if not question:
        st.error("Enter a question.")
        return

    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    ai = read_ai_settings(f"paintings_world_{item_key}")
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        st.error(f"{key_name} is missing. Add it to the repository .env file.")
        return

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
                    *build_context(messages, question, max_turns=ai.history_turns),
                ],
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
    render_token_usage(
        input_tokens=stats["input_tokens"],
        output_tokens=stats["output_tokens"],
        output_token_limit=max_tokens,
        reasoning_tokens=stats["reasoning_tokens"],
        model=model,
        cached_input_tokens=stats["cached_input_tokens"],
        cache_write_tokens=stats["cache_write_tokens"],
    )
    if stats["status"] != "completed":
        st.error(
            f"Response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        return
    answer = response.output_text.strip()
    if not answer:
        st.error("The model returned no text. Try another question or token limit.")
        return

    messages.extend(
        [
            {"role": "user", "content": question},
            {
                "role": "assistant",
                "content": answer,
                "usage": {
                    "model": model,
                    **stats,
                    "output_token_limit": max_tokens,
                },
            },
        ]
    )
    st.rerun()


def _render_painting_image(
    painting_id: str,
    image_path: Path,
    *,
    centered: bool = False,
) -> bool:
    frame_class = "paintings-world-image-frame"
    if centered:
        frame_class += " paintings-world-image-frame-centered"
    return render_bounded_image(
        image_path,
        f"Painting {painting_id}",
        frame_class=frame_class,
        error_prefix=f"Could not prepare painting image {painting_id}",
    )


@st.dialog("Painting", width=900, dismissible=True)
def _show_browse_painting_dialog(
    painting: Painting,
    image_path: Path | None,
) -> None:
    image_column, answer_column = st.columns([800, 420], gap="medium")
    with image_column:
        if image_path is None:
            st.warning("No image is available for this inventory entry.")
        else:
            _render_painting_image(
                painting.painting_id,
                image_path,
                centered=True,
            )
    with answer_column:
        _render_revealed_answers(
            painting,
            f"paintings_world_browse_dialog_{painting.painting_id}",
        )
        st.caption(f"English title: {painting.english_title}")


def _render_quiz_tab(
    paintings_by_id: dict[str, Painting],
    images: dict[str, Path],
    available_ids: tuple[str, ...],
    history: QuizHistory,
) -> None:
    performance_error = st.session_state.pop(
        "paintings_world_quiz_performance_error",
        None,
    )
    if performance_error:
        st.error(performance_error)

    current_quiz_id = st.session_state.get("paintings_world_current_quiz_id")
    if current_quiz_id and not any(
        quiz.quiz_id == current_quiz_id for quiz in history.quizzes
    ):
        current_quiz_id = None
        st.session_state["paintings_world_current_quiz_id"] = None

    if current_quiz_id is None:
        st.title("Paintings (World)")
        st.caption("Identify the title and artist.")
        selected_categories_key = "paintings_world_quiz_selected_categories"
        categories = tuple(
            sorted(
                {
                    paintings_by_id[painting_id].category
                    for painting_id in available_ids
                    if paintings_by_id[painting_id].category
                },
                key=str.casefold,
            )
        )
        if not categories:
            st.error("No broad painting categories with available images were found.")
            return

        st.session_state.setdefault(selected_categories_key, [])
        if st.button(
            "Select all categories",
            key="paintings_world_quiz_select_all_categories",
        ):
            st.session_state[selected_categories_key] = list(categories)
        selected_categories = st.multiselect(
            "Select broad categories",
            categories,
            key=selected_categories_key,
        )
        if not selected_categories:
            st.caption("Select at least one category to start the quiz.")
        if st.button(
            "Start quiz",
            key="paintings_world_start_selected_quiz",
            type="primary",
            disabled=not selected_categories,
        ):
            selected_category_set = set(selected_categories)
            selected_ids = tuple(
                painting_id
                for painting_id in available_ids
                if paintings_by_id[painting_id].category in selected_category_set
            )
            artist_by_id = {
                painting_id: paintings_by_id[painting_id].artist
                for painting_id in selected_ids
            }
            try:
                updated_history = start_quiz(
                    selected_ids,
                    categories=tuple(selected_categories),
                    artist_by_id=artist_by_id,
                )
            except (OSError, ValueError) as error:
                _show_history_error(error)
            else:
                st.session_state["paintings_world_current_quiz_id"] = (
                    updated_history.active_quiz_id
                )
                st.rerun()
        return

    active_quiz = next(
        (quiz for quiz in history.quizzes if quiz.quiz_id == current_quiz_id),
        None,
    )
    if active_quiz is None or not active_quiz.painting_ids:
        st.session_state["paintings_world_current_quiz_id"] = None
        st.error("Start quiz to begin a new painting session.")
        return
    painting_id = active_quiz.painting_ids[-1]
    painting = paintings_by_id.get(painting_id)
    if painting is None or painting_id not in images:
        st.error(f"Painting {painting_id} has no matching inventory image.")
        return

    step = len(active_quiz.painting_ids)
    item_key = f"paintings_world_{active_quiz.quiz_id}_{step}_{painting_id}"
    quiz_available_ids = tuple(
        candidate_id
        for candidate_id in available_ids
        if not active_quiz.categories
        or paintings_by_id[candidate_id].category in active_quiz.categories
    )
    if not quiz_available_ids:
        st.error("No available paintings match this quiz's saved categories.")
        return
    with st.container(key="paintings_world_stage"):
        image_column, answer_column = st.columns([800, 420], gap="medium")
        with image_column:
            if not _render_painting_image(
                painting_id,
                images[painting_id],
            ):
                return

        with answer_column:
            answers_revealed = _render_guessing(
                painting,
                item_key,
                active_quiz.quiz_id,
                step - 1,
                len(quiz_available_ids),
            )
            if answers_revealed:
                if st.button(
                    "Next painting →",
                    key=f"paintings_world_next_{active_quiz.quiz_id}_{step}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        advance_quiz(
                            quiz_available_ids,
                            quiz_id=active_quiz.quiz_id,
                            artist_by_id={
                                candidate_id: paintings_by_id[candidate_id].artist
                                for candidate_id in quiz_available_ids
                            },
                        )
                    except (OSError, ValueError) as error:
                        _show_history_error(error)
                    else:
                        st.rerun()
            if st.button(
                "End quiz and return to categories",
                key=f"paintings_world_quiz_end_{active_quiz.quiz_id}",
                use_container_width=True,
            ):
                try:
                    finish_quiz(active_quiz.quiz_id)
                except (OSError, ValueError) as error:
                    _show_history_error(error)
                else:
                    st.session_state.pop(
                        "paintings_world_current_quiz_id",
                        None,
                    )
                    st.session_state[
                        "paintings_world_quiz_selected_categories"
                    ] = []
                    st.rerun()

    _render_chat(
        painting,
        item_key,
        answers_revealed,
        (
            _QUIZ_REVEALED_INSTRUCTIONS_FILE
            if answers_revealed
            else _QUIZ_HINT_INSTRUCTIONS_FILE
        ),
    )


def _render_learning_tab(
    paintings_by_id: dict[str, Painting],
    images: dict[str, Path],
    available_paintings: tuple[Painting, ...],
    history: LearningHistory,
) -> None:
    categories = sorted(
        {
            painting.category
            for painting in available_paintings
            if painting.category.strip()
        },
        key=str.casefold,
    )
    if not categories:
        st.error("No painting categories were found in workbook column F.")
        return

    session = next(
        (
            item
            for item in history.sessions
            if item.session_id
            == st.session_state.get("paintings_world_current_learn_session_id")
        ),
        None,
    )
    if (
        session is None
        and st.session_state.get("paintings_world_current_learn_session_id")
        is not None
    ):
        st.session_state.pop("paintings_world_current_learn_session_id", None)

    if session is None:
        category = st.selectbox(
            "Category",
            categories,
            key="paintings_world_learn_category",
        )
        if st.button(
            "Start",
            key="paintings_world_learn_start",
            type="primary",
        ):
            category_paintings = tuple(
                painting
                for painting in available_paintings
                if painting.category == category
            )
            category_ids = tuple(
                painting.painting_id for painting in category_paintings
            )
            try:
                updated_history = start_learning_session(
                    category,
                    category_ids,
                    artist_by_id={
                        painting.painting_id: painting.artist
                        for painting in category_paintings
                    },
                )
            except (OSError, ValueError) as error:
                st.error(f"Could not start Learn session: {error}")
            else:
                st.session_state["paintings_world_current_learn_session_id"] = (
                    updated_history.active_session_id
                )
                st.rerun()
        return

    painting_id = session.viewed_painting_ids[-1]
    painting = paintings_by_id.get(painting_id)
    if painting is None or painting_id not in images:
        st.error(f"Painting {painting_id} has no matching inventory image.")
        return

    item_key = f"paintings_world_learn_{session.session_id}_{painting_id}"
    with st.container(key="paintings_world_stage"):
        image_column, answer_column = st.columns([800, 420], gap="medium")
        with image_column:
            if not _render_painting_image(
                painting_id,
                images[painting_id],
            ):
                return

        with answer_column:
            _render_revealed_answers(painting, item_key)
            viewed_count = len(session.viewed_painting_ids)
            category_total = len(session.painting_order)
            if viewed_count < category_total:
                if st.button(
                    "Next painting →",
                    key=f"paintings_world_learn_next_{session.session_id}_{viewed_count}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        advance_learning_session(session.session_id)
                    except (OSError, ValueError) as error:
                        st.error(f"Could not advance Learn session: {error}")
                    else:
                        st.rerun()
                if st.button(
                    "End session and return to categories",
                    key=f"paintings_world_learn_end_{session.session_id}",
                    use_container_width=True,
                ):
                    try:
                        finish_learning_session(session.session_id)
                    except (OSError, ValueError) as error:
                        st.error(f"Could not finish Learn session: {error}")
                    else:
                        st.session_state.pop(
                            "paintings_world_current_learn_session_id",
                            None,
                        )
                        st.rerun()
            else:
                st.success("All paintings in this category have been covered.")
                if st.button(
                    "Finish session",
                    key=f"paintings_world_learn_finish_{session.session_id}",
                    use_container_width=True,
                ):
                    try:
                        finish_learning_session(session.session_id)
                    except (OSError, ValueError) as error:
                        st.error(f"Could not finish Learn session: {error}")
                    else:
                        st.session_state.pop(
                            "paintings_world_current_learn_session_id",
                            None,
                        )
                        st.rerun()
            st.caption(
                f"{viewed_count}/{category_total} paintings covered in this category"
            )

    _render_chat(
        painting,
        item_key,
        answers_revealed=True,
        instructions_file=_LEARN_INSTRUCTIONS_FILE,
    )


def _show_similar_paintings(paintings: tuple[SimilarPainting, ...]) -> None:
    for painting in paintings:
        st.caption(
            f"**{painting.polish_title}** / {painting.english_title} — "
            f"{painting.artist}"
        )


def _clear_painting_data_caches() -> None:
    load_paintings.cache_clear()
    load_painting_images.cache_clear()
    _load_display_image.clear()


def _clear_browse_filters() -> None:
    for key, value in (
        ("paintings_world_browse_filter_polish_title", ""),
        ("paintings_world_browse_filter_english_title", ""),
        ("paintings_world_browse_filter_artist", []),
        ("paintings_world_browse_filter_main_group", []),
        ("paintings_world_browse_filter_year", ""),
    ):
        st.session_state[key] = value


def _reset_upload_form_state() -> None:
    generation = st.session_state.get(_UPLOAD_IMAGE_WIDGET_GENERATION_KEY, 0)
    st.session_state.pop(
        f"paintings_world_upload_image_{generation}",
        None,
    )
    st.session_state.pop("paintings_world_upload_image", None)
    for key in (
        *_UPLOAD_GPT_FIELD_KEYS,
        *(f"{field_key}_{generation}" for field_key in _UPLOAD_GPT_FIELD_KEYS),
        f"paintings_world_upload_gpt_title_{generation}",
    ):
        st.session_state.pop(key, None)
    st.session_state[_UPLOAD_IMAGE_WIDGET_GENERATION_KEY] = generation + 1
    for key in (
        "paintings_world_upload_gpt_title",
        "paintings_world_upload_gpt_response",
        "paintings_world_upload_gpt_usage",
        _UPLOAD_GPT_PENDING_VALUES_KEY,
        "paintings_world_pending_upload",
        "paintings_world_upload_success",
    ):
        st.session_state.pop(key, None)


def _upload_form_has_content(image_widget_generation: int) -> bool:
    image_widget_key = f"paintings_world_upload_image_{image_widget_generation}"
    field_widget_keys = tuple(
        f"{field_key}_{image_widget_generation}"
        for field_key in _UPLOAD_GPT_FIELD_KEYS
    )
    return (
        st.session_state.get(image_widget_key) is not None
        or st.session_state.get("paintings_world_upload_image") is not None
        or any(
            str(st.session_state.get(key, "")).strip()
            for key in (
                *field_widget_keys,
                *_UPLOAD_GPT_FIELD_KEYS,
                f"paintings_world_upload_gpt_title_{image_widget_generation}",
                "paintings_world_upload_gpt_title",
            )
        )
        or bool(
            st.session_state.get("paintings_world_upload_gpt_response")
            or st.session_state.get("paintings_world_upload_gpt_usage")
            or st.session_state.get(_UPLOAD_GPT_PENDING_VALUES_KEY)
            or st.session_state.get("paintings_world_pending_upload")
        )
    )


@st.dialog("Confirm painting deletion", width="small", dismissible=True)
def _confirm_painting_deletion(painting: Painting) -> None:
    st.write(
        f"Are you sure that you would like to delete **{painting.polish_title}** "
        f"painted by **{painting.artist}** from the database?"
    )
    delete_column, cancel_column = st.columns(2)
    with delete_column:
        if st.button(
            "Delete",
            key=f"paintings_world_browse_confirm_delete_{painting.painting_id}",
            type="primary",
            use_container_width=True,
        ):
            try:
                result = delete_painting(painting.painting_id)
            except (OSError, ValueError) as error:
                st.error(f"Could not delete the painting: {error}")
            else:
                _clear_painting_data_caches()
                success_message = (
                    f"Deleted {painting.polish_title} and archived its details "
                    "and image."
                )
                if result.additional_archived_image_paths:
                    success_message += (
                        f" Also archived "
                        f"{len(result.additional_archived_image_paths)} additional "
                        "image variant(s) for this painting."
                    )
                if result.quarantined_duplicate_image_paths:
                    duplicate_directory = (
                        result.quarantined_duplicate_image_paths[0].parent
                    )
                    success_message += (
                        f" Preserved "
                        f"{len(result.quarantined_duplicate_image_paths)} duplicate "
                        f"image variant(s) in {duplicate_directory}."
                    )
                st.session_state["paintings_world_browse_delete_success"] = (
                    success_message
                )
                st.rerun()
    with cancel_column:
        if st.button(
            "Cancel",
            key=f"paintings_world_browse_cancel_delete_{painting.painting_id}",
            use_container_width=True,
        ):
            st.rerun()


def _painting_year(painting: Painting) -> str:
    return next(
        (
            value
            for label, value in painting.details
            if "year" in label.casefold() or "rok" in label.casefold()
        ),
        "",
    )


def _render_browse_tab(
    paintings: tuple[Painting, ...],
    images: dict[str, Path],
) -> None:
    st.subheader("Browse database")
    delete_success_message = st.session_state.pop(
        "paintings_world_browse_delete_success",
        None,
    )
    if delete_success_message:
        st.toast(delete_success_message, duration=3)

    column_widths = (2.3, 2.3, 1.8, 1.7, 1, 1.2, 0.35)
    header_columns = st.columns(column_widths)
    for column, heading in zip(
        header_columns,
        (
            "Polish Title",
            "English Title",
            "Artist",
            "Main Group",
            "Year",
            "",
            "",
        ),
    ):
        with column:
            st.markdown(f"**{heading}**" if heading else "")

    filter_columns = st.columns(column_widths)
    with filter_columns[0]:
        polish_title_filter = st.text_input(
            "Filter Polish Title",
            key="paintings_world_browse_filter_polish_title",
            placeholder="Filter Polish Title",
            label_visibility="collapsed",
        ).casefold()
    with filter_columns[1]:
        english_title_filter = st.text_input(
            "Filter English Title",
            key="paintings_world_browse_filter_english_title",
            placeholder="Filter English Title",
            label_visibility="collapsed",
        ).casefold()
    with filter_columns[2]:
        selected_artists = st.multiselect(
            "Filter Artist",
            sorted(
                {painting.artist for painting in paintings if painting.artist},
                key=str.casefold,
            ),
            key="paintings_world_browse_filter_artist",
            placeholder="Filter Artist",
            label_visibility="collapsed",
        )
    with filter_columns[3]:
        selected_groups = st.multiselect(
            "Filter Main Group",
            sorted(
                {painting.category for painting in paintings if painting.category},
                key=str.casefold,
            ),
            key="paintings_world_browse_filter_main_group",
            placeholder="Filter Main Group",
            label_visibility="collapsed",
        )
    with filter_columns[4]:
        year_filter = st.text_input(
            "Filter Year",
            key="paintings_world_browse_filter_year",
            placeholder="Filter Year",
            label_visibility="collapsed",
        ).casefold()

    has_active_filter = any(
        (
            polish_title_filter,
            english_title_filter,
            selected_artists,
            selected_groups,
            year_filter,
        )
    )
    with filter_columns[5]:
        if has_active_filter:
            st.button(
                "Clear filtering",
                key="paintings_world_browse_clear_filters",
                on_click=_clear_browse_filters,
                use_container_width=True,
            )

    filtered_paintings = [
        painting
        for painting in paintings
        if (
            not polish_title_filter
            or polish_title_filter in painting.polish_title.casefold()
        ) and (
            not english_title_filter
            or english_title_filter in painting.english_title.casefold()
        ) and (
            not selected_artists or painting.artist in selected_artists
        ) and (
            not selected_groups or painting.category in selected_groups
        ) and (
            not year_filter or year_filter in _painting_year(painting).casefold()
        )
    ]
    if not has_active_filter:
        st.info("Apply at least one filter above to display matching paintings.")
        return

    st.caption(f"{len(filtered_paintings)} of {len(paintings)} paintings")

    for painting in filtered_paintings:
        year = _painting_year(painting)
        row_columns = st.columns(column_widths)
        with row_columns[0]:
            if st.button(
                painting.polish_title,
                key=f"paintings_world_browse_view_{painting.painting_id}",
                use_container_width=True,
            ):
                _show_browse_painting_dialog(
                    painting,
                    images.get(painting.painting_id),
                )
        with row_columns[1]:
            st.write(painting.english_title)
        with row_columns[2]:
            st.write(painting.artist)
        with row_columns[3]:
            st.write(painting.category)
        with row_columns[4]:
            st.write(year)
        with row_columns[6]:
            if st.button(
                "x",
                key=f"paintings_world_browse_delete_{painting.painting_id}",
                help=f"Delete {painting.polish_title}",
            ):
                _confirm_painting_deletion(painting)


def _build_upload_fixed_prompt(
    prompt_template: str,
    user_title_text_input: str,
) -> str:
    return prompt_template.replace(
        "{user_title_text_input}",
        user_title_text_input,
    )


def _parse_upload_gpt_response(answer: str) -> tuple[str, ...]:
    try:
        values = ast.literal_eval(answer)
    except (SyntaxError, ValueError) as error:
        raise ValueError("The response is not a valid Python list.") from error

    if (
        not isinstance(values, list)
        or len(values) != len(_UPLOAD_GPT_FIELD_KEYS)
        or not all(isinstance(value, str) for value in values)
    ):
        raise ValueError(
            "The response must be a Python list containing exactly six strings."
        )
    return tuple(values)


def _render_upload_gpt(widget_generation: int) -> None:
    prompt_path = (
        PROJECT_DIR / "gpt_fixed_prompts" / _UPLOAD_FIXED_PROMPT_FILE
    )
    try:
        prompt_template = prompt_path.read_text(encoding="utf-8")
    except OSError as error:
        st.error(f"Could not load the fixed GPT prompt: {error}")
        return

    title_key = f"paintings_world_upload_gpt_title_{widget_generation}"
    response_key = "paintings_world_upload_gpt_response"
    usage_key = "paintings_world_upload_gpt_usage"

    def render_controls(_max_tokens: int) -> str | None:
        painting_title = st.text_input(
            "Provide Painting Name",
            key=title_key,
        )
        if st.button(
            "Check information about this painting",
            key="paintings_world_upload_gpt_check",
            type="primary",
            use_container_width=True,
        ):
            if not painting_title.strip():
                st.error("Provide a painting name.")
                return None
            return "check"

        answer = st.session_state.get(response_key)
        if answer:
            with st.chat_message("assistant"):
                st.write(answer)
                usage = st.session_state.get(usage_key)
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
                        cache_write_tokens=usage.get("cache_write_tokens"),
                    )
        return None

    max_tokens_key = "paintings_world_upload_gpt_max_tokens"
    max_tokens_initialized_key = (
        "paintings_world_upload_gpt_max_tokens_initialized"
    )
    if not st.session_state.get(max_tokens_initialized_key, False):
        if (
            st.session_state.get(
                max_tokens_key,
                DEFAULT_MAX_OUTPUT_TOKENS,
            )
            == DEFAULT_MAX_OUTPUT_TOKENS
        ):
            st.session_state[max_tokens_key] = _UPLOAD_MAX_OUTPUT_TOKENS
        st.session_state[max_tokens_initialized_key] = True

    (
        model,
        max_tokens,
        reasoning_effort,
        verbosity,
        _instructions,
        _context,
        action,
    ) = render_openai_settings(
        key_prefix="paintings_world_upload_gpt",
        default_instructions=None,
        default_context="",
        render_chat=render_controls,
        default_max_output_tokens=_UPLOAD_MAX_OUTPUT_TOKENS,
        show_model_context=False,
    )
    if action != "check":
        return

    prompt = _build_upload_fixed_prompt(
        prompt_template,
        st.session_state[title_key],
    )
    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    ai = read_ai_settings("paintings_world_upload_gpt")
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        st.error(f"{key_name} is missing. Add it to the repository .env file.")
        return

    with st.spinner("Contacting model..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions="",
                input=prompt,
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
    st.session_state[usage_key] = {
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
        st.error("The model returned no text.")
        return
    try:
        values = _parse_upload_gpt_response(answer)
    except ValueError as error:
        st.error(f"Could not populate the upload fields: {error}")
        st.code(answer)
        return

    st.session_state[response_key] = answer
    st.session_state[_UPLOAD_GPT_PENDING_VALUES_KEY] = values
    st.rerun()


def _render_upload_tab() -> None:
    success_id = st.session_state.pop(
        "paintings_world_upload_success",
        None,
    )
    if st.session_state.pop(_UPLOAD_RESET_PENDING_KEY, False):
        _reset_upload_form_state()
    image_widget_generation = st.session_state.setdefault(
        _UPLOAD_IMAGE_WIDGET_GENERATION_KEY,
        0,
    )
    if success_id is not None:
        st.toast("Painting added successfully.", duration=3)

    st.subheader("Add a painting")
    image_widget_key = f"paintings_world_upload_image_{image_widget_generation}"
    field_widget_keys = tuple(
        f"{field_key}_{image_widget_generation}"
        for field_key in _UPLOAD_GPT_FIELD_KEYS
    )
    if _upload_form_has_content(image_widget_generation):
        if st.button(
            "Restart upload",
            key="paintings_world_upload_restart",
        ):
            _reset_upload_form_state()
            st.rerun()

    pending_values = st.session_state.pop(
        _UPLOAD_GPT_PENDING_VALUES_KEY,
        None,
    )
    if pending_values is not None:
        for field_key, value in zip(field_widget_keys, pending_values):
            st.session_state[field_key] = value

    st.caption("Supported image formats: JPG, PNG, and WEBP.")
    uploaded_file = st.file_uploader(
        "Drop an image here or browse",
        type=["jpg", "jpeg", "png", "webp"],
        key=image_widget_key,
    )
    image_bytes = uploaded_file.getvalue() if uploaded_file is not None else b""
    image_is_valid = False
    if uploaded_file is not None:
        try:
            validate_image_upload(image_bytes)
        except ValueError as error:
            st.error(f"Could not use this image: {error}")
        else:
            image_is_valid = True

    left_column, right_column = st.columns(2)
    with left_column:
        polish_title = st.text_input(
            "Polish title *",
            key=field_widget_keys[0],
        )
        english_title = st.text_input(
            "English title *",
            key=field_widget_keys[1],
        )
        artist = st.text_input(
            "Artist *",
            key=field_widget_keys[2],
        )
    with right_column:
        category = st.text_input(
            "Style / category *",
            key=field_widget_keys[3],
        )
        subcategory = st.text_input(
            "Style / subcategory (optional)",
            key=field_widget_keys[4],
        )
        year = st.text_input(
            "Year painted *",
            key=field_widget_keys[5],
        )

    details = PaintingDetails(
        polish_title=polish_title,
        english_title=english_title,
        artist=artist,
        category=category,
        subcategory=subcategory,
        year=year,
    )

    if st.button(
        "Upload painting",
        type="primary",
        key="paintings_world_upload_submit",
    ):
        try:
            result = add_painting(
                image_bytes,
                details,
            )
        except ExactDuplicateError as error:
            st.error(
                "A painting with the same Polish or English title is already "
                "in the database."
            )
            _show_similar_paintings(error.paintings)
        except SimilarTitlesError as error:
            st.session_state["paintings_world_pending_upload"] = {
                "image_bytes": image_bytes,
                "details": details,
                "matches": error.paintings,
            }
        except (OSError, ValueError) as error:
            st.error(f"Could not upload the painting: {error}")
        else:
            st.session_state["paintings_world_upload_success"] = result.painting_id
            st.session_state[_UPLOAD_RESET_PENDING_KEY] = True
            _clear_painting_data_caches()
            st.rerun()

    if image_is_valid:
        _render_upload_gpt(image_widget_generation)

    pending = st.session_state.get("paintings_world_pending_upload")
    if pending is None:
        return

    st.warning(
        "I found this in the database, are you sure you want to proceed?"
    )
    _show_similar_paintings(pending["matches"])
    confirm_column, cancel_column = st.columns(2)
    with confirm_column:
        if st.button(
            "Yes, add to database",
            type="primary",
            key="paintings_world_upload_confirm",
        ):
            try:
                result = add_painting(
                    pending["image_bytes"],
                    pending["details"],
                    confirm_similar=True,
                )
            except ExactDuplicateError as error:
                st.session_state.pop("paintings_world_pending_upload", None)
                st.error(
                    "A painting with the same Polish or English title is "
                    "already in the database."
                )
                _show_similar_paintings(error.paintings)
            except (OSError, ValueError) as error:
                st.error(f"Could not upload the painting: {error}")
            else:
                st.session_state.pop("paintings_world_pending_upload", None)
                st.session_state["paintings_world_upload_success"] = (
                    result.painting_id
                )
                st.session_state[_UPLOAD_RESET_PENDING_KEY] = True
                _clear_painting_data_caches()
                st.rerun()
    with cancel_column:
        if st.button(
            "Cancel",
            key="paintings_world_upload_cancel",
        ):
            st.session_state.pop("paintings_world_pending_upload", None)
            st.rerun()


def render() -> None:
    st.markdown(_FEEDBACK_STYLE, unsafe_allow_html=True)

    try:
        paintings = load_paintings()
        images = load_painting_images()
        quiz_history = load_quiz_history()
        learning_history = load_learning_history()
    except (
        OSError,
        ValueError,
        KeyError,
        zipfile.BadZipFile,
        ElementTree.ParseError,
    ) as error:
        st.error(f"Could not load the paintings page: {error}")
        return

    paintings_by_id = {painting.painting_id: painting for painting in paintings}
    available_paintings = tuple(
        painting for painting in paintings if painting.painting_id in images
    )
    if not available_paintings:
        st.error(
            "No paintings have a matching image. Check the image files in "
            r"G:\Paintings_World."
        )
        return
    if len(available_paintings) != len(paintings):
        st.warning(
            f"{len(paintings) - len(available_paintings)} inventory paintings "
            "do not have a matching image and are excluded from sessions."
        )

    available_ids = tuple(item.painting_id for item in available_paintings)
    quiz_tab, learn_tab, upload_tab, browse_tab = st.tabs(
        ["Quiz", "Learn", "Upload database", "Browse database"],
        key="paintings_world_tabs",
        on_change="rerun",
    )
    with quiz_tab:
        if quiz_tab.open:
            _render_quiz_history(
                quiz_history,
                st.session_state.get("paintings_world_current_quiz_id"),
            )
            _render_quiz_tab(
                paintings_by_id,
                images,
                available_ids,
                quiz_history,
            )
    with learn_tab:
        if learn_tab.open:
            _render_learning_history(
                learning_history,
                st.session_state.get(
                    "paintings_world_current_learn_session_id"
                ),
            )
            _render_learning_tab(
                paintings_by_id,
                images,
                available_paintings,
                learning_history,
            )
    with upload_tab:
        if upload_tab.open:
            _render_upload_tab()
    with browse_tab:
        if browse_tab.open:
            _render_browse_tab(paintings, images)
