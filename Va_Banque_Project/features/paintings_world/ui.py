import base64
import hashlib
from io import BytesIO
import json
import os
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import streamlit as st
from dotenv import load_dotenv
from openai import APIError
from openai.types.responses import ResponseInputParam, ToolParam
from PIL import Image, ImageOps

from features.paintings_world.data import (
    Painting,
    load_painting_images,
    load_paintings,
)
from features.paintings_world.history import (
    QuizHistory,
    advance_quiz,
    clear_quiz_history,
    delete_quiz,
    load_quiz_history,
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
    validate_image_upload,
)
from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from shared.chatbot_instructions import load_chatbot_instructions
from services.ai import create_response, response_citations, response_statistics
from shared.config import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    MODEL_OPTIONS,
    PROJECT_DIR,
)


_QUIZ_HINT_INSTRUCTIONS_FILE = "paintings_world_quiz_tab_chat_1_hint.txt"
_QUIZ_REVEALED_INSTRUCTIONS_FILE = (
    "paintings_world_quiz_tab_chat_1_revealed.txt"
)
_LEARN_INSTRUCTIONS_FILE = "paintings_world_learn_tab_chat_1.txt"
_UPLOAD_INSTRUCTIONS_FILE = "paintings_world_upload_database_tab_chat_1.txt"
_UPLOAD_CHAT_FIELD_KEYS = (
    "paintings_world_upload_polish_title",
    "paintings_world_upload_english_title",
    "paintings_world_upload_artist",
    "paintings_world_upload_category",
    "paintings_world_upload_subcategory",
    "paintings_world_upload_year",
)
_IMAGE_MAX_SIZE = (800, 600)
_IMAGE_MIME_TYPES = {
    "BMP": "image/bmp",
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}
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


def _fit_image(image: Image.Image) -> Image.Image:
    return _fit_oriented_image(ImageOps.exif_transpose(image))


def _fit_oriented_image(image: Image.Image) -> Image.Image:
    fitted_image = image.copy()
    fitted_image.thumbnail(_IMAGE_MAX_SIZE, Image.Resampling.LANCZOS)
    return fitted_image


@st.cache_data(show_spinner=False)
def _load_display_image(
    image_path: str,
    modified_at_ns: int,
) -> tuple[str, str]:
    del modified_at_ns
    with Image.open(image_path) as source:
        image_format = source.format or "JPEG"
        oriented_image = ImageOps.exif_transpose(source)
        fitted_image = _fit_oriented_image(oriented_image)
        output = BytesIO()
        save_options = {"quality": 90} if image_format.upper() == "JPEG" else {}
        fitted_image.save(output, format=image_format, **save_options)
    mime_type = _IMAGE_MIME_TYPES.get(image_format.upper())
    if mime_type is None:
        raise ValueError(f"Unsupported painting image format: {image_format}")
    encoded_image = base64.b64encode(output.getvalue()).decode("ascii")
    return mime_type, encoded_image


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


def _render_quiz_history(history: QuizHistory, current_quiz_id: str | None) -> None:
    with st.sidebar.expander("Painting quiz history", expanded=False):
        if not history.quizzes:
            st.caption("No painting quizzes saved yet.")
        else:
            for quiz in reversed(history.quizzes):
                time_label = quiz.started_at[:16].replace("T", " ")
                details_column, delete_column = st.columns([5, 1])
                with details_column:
                    active_label = (
                        " · active"
                        if quiz.quiz_id == current_quiz_id
                        else ""
                    )
                    st.caption(
                        f"{time_label} UTC{active_label} · "
                        f"{len(quiz.painting_ids)} paintings"
                    )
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
                st.session_state["paintings_world_confirm_clear"] = True
            if st.session_state.get("paintings_world_confirm_clear", False):
                st.warning("This will delete every saved quiz and reset display counts.")
                confirm_column, cancel_column = st.columns(2)
                with confirm_column:
                    if st.button(
                        "Confirm clear",
                        key="paintings_world_confirm_clear_button",
                        type="primary",
                    ):
                        try:
                            clear_quiz_history()
                        except OSError as error:
                            st.error(f"Could not clear quiz history: {error}")
                        else:
                            st.session_state["paintings_world_confirm_clear"] = False
                            st.session_state["paintings_world_chat"] = {}
                            st.rerun()
                with cancel_column:
                    if st.button(
                        "Cancel",
                        key="paintings_world_cancel_clear",
                    ):
                        st.session_state["paintings_world_confirm_clear"] = False
                        st.rerun()


def _render_learning_history(history: LearningHistory) -> None:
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
                        if session.session_id == history.active_session_id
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
                st.session_state["paintings_world_confirm_clear_learn"] = True
            if st.session_state.get(
                "paintings_world_confirm_clear_learn", False
            ):
                st.warning("This will delete all saved Learn browsing history.")
                confirm_column, cancel_column = st.columns(2)
                with confirm_column:
                    if st.button(
                        "Confirm clear",
                        key="paintings_world_confirm_clear_learn_button",
                        type="primary",
                    ):
                        try:
                            clear_learning_history()
                        except OSError as error:
                            st.error(f"Could not clear Learn history: {error}")
                        else:
                            st.session_state[
                                "paintings_world_confirm_clear_learn"
                            ] = False
                            st.rerun()
                with cancel_column:
                    if st.button(
                        "Cancel",
                        key="paintings_world_cancel_clear_learn",
                    ):
                        st.session_state[
                            "paintings_world_confirm_clear_learn"
                        ] = False
                        st.rerun()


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


def _check_title_answer(painting: Painting, item_key: str) -> None:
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


def _check_artist_answer(painting: Painting, item_key: str) -> None:
    feedback_key = f"{item_key}_artist_feedback"
    is_correct = matches_answer(
        st.session_state.get(f"{item_key}_artist_input", ""),
        painting.artist,
    )
    st.session_state[feedback_key] = "correct" if is_correct else "incorrect"
    st.session_state[f"{feedback_key}_time"] = time.monotonic()
    if is_correct:
        st.session_state[f"{item_key}_artist_solved"] = True


def _render_guessing(painting: Painting, item_key: str) -> bool:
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
            args=(painting, item_key),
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
            args=(painting, item_key),
            use_container_width=True,
        )
    _render_feedback(
        st.session_state.get(artist_feedback_key),
        st.session_state.get(f"{artist_feedback_key}_time"),
    )

    if not is_revealed:
        if st.button(
            "Reveal",
            key=f"paintings_world_reveal_{item_key}",
            use_container_width=True,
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
    st.subheader("Ask about this painting")
    st.caption(
        "Before revealing the answer, the assistant can only give non-identifying "
        "hints. Reveal the painting to ask it anything about the artwork."
        if not answers_revealed
        else "The assistant can now answer questions using the painting inventory "
        "and broader art-history knowledge."
    )
    with st.expander("Chat settings", expanded=False):
        model = st.selectbox(
            "OpenAI model",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(DEFAULT_MODEL),
            key="paintings_world_model",
        )
        max_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=DEFAULT_MAX_OUTPUT_TOKENS,
            step=100,
            key="paintings_world_max_tokens",
        )

    all_chat = st.session_state.setdefault("paintings_world_chat", {})
    messages = all_chat.setdefault(item_key, [])
    with st.container(key="paintings_world_chat_controls"):
        if st.button(
            "Clear conversation",
            key=f"paintings_world_clear_chat_{item_key}",
        ):
            all_chat[item_key] = []
            st.rerun()

    for message in messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
            usage = message.get("usage")
            if usage:
                input_tokens = usage["input_tokens"]
                output_tokens = usage["output_tokens"]
                st.caption(
                    "Tokens used · "
                    f"input: {input_tokens if input_tokens is not None else 'unavailable'} · "
                    f"output: {output_tokens if output_tokens is not None else 'unavailable'}"
                )

    question = st.chat_input(
        "Ask for a hint" if not answers_revealed else "Ask about the painting",
        key=f"paintings_world_chat_input_{item_key}",
        max_chars=MAX_MESSAGE_CHARS,
    )
    if not question:
        return
    question = question.strip()
    if not question:
        st.error("Enter a question.")
        return

    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        st.error("OPENAI_API_KEY is missing. Add it to the repository .env file.")
        return

    inventory_reference = "\n".join(
        [
            f"- Polish title: {painting.polish_title}",
            f"- English title: {painting.english_title}",
            f"- Artist: {painting.artist}",
            *[
                f"- {label}: {value}"
                for label, value in painting.details
            ],
        ]
    )
    context_message = (
        "Private painting reference for your answer:\n"
        f"{inventory_reference}"
    )
    try:
        instructions = load_chatbot_instructions(instructions_file)
    except (OSError, ValueError) as error:
        st.error(f"Could not load chatbot instructions: {error}")
        return
    with st.spinner("Contacting OpenAI..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions,
                input=[
                    {"role": "user", "content": context_message},
                    *build_context(messages, question),
                ],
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

    messages.extend(
        [
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer, "usage": stats},
        ]
    )
    st.rerun()


def _render_painting_image(painting_id: str, image_path: Path) -> bool:
    try:
        mime_type, encoded_image = _load_display_image(
            str(image_path),
            image_path.stat().st_mtime_ns,
        )
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not prepare painting image {painting_id}: {error}")
        return False
    st.markdown(
        '<div class="paintings-world-image-frame">'
        f'<img src="data:{mime_type};base64,{encoded_image}" '
        f'alt="Painting {painting_id}">'
        "</div>",
        unsafe_allow_html=True,
    )
    return True


def _render_quiz_tab(
    paintings_by_id: dict[str, Painting],
    images: dict[str, Path],
    available_ids: tuple[str, ...],
    history: QuizHistory,
) -> None:
    current_quiz_id = st.session_state.get("paintings_world_current_quiz_id")
    if current_quiz_id and not any(
        quiz.quiz_id == current_quiz_id for quiz in history.quizzes
    ):
        current_quiz_id = None
        st.session_state["paintings_world_current_quiz_id"] = None

    if current_quiz_id is None:
        st.title("Paintings (World)")
        st.caption("Identify the title and artist.")
        if st.button(
            "Start quiz",
            key="paintings_world_start_quiz",
            type="primary",
        ):
            try:
                updated_history = start_quiz(available_ids)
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
    with st.container(key="paintings_world_stage"):
        image_column, answer_column = st.columns([800, 420], gap="medium")
        with image_column:
            if not _render_painting_image(
                painting_id,
                images[painting_id],
            ):
                return

        with answer_column:
            answers_revealed = _render_guessing(painting, item_key)
            if answers_revealed:
                if st.button(
                    "Next painting →",
                    key=f"paintings_world_next_{active_quiz.quiz_id}_{step}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        advance_quiz(available_ids, quiz_id=active_quiz.quiz_id)
                    except (OSError, ValueError) as error:
                        _show_history_error(error)
                    else:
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
            if item.session_id == history.active_session_id
        ),
        None,
    )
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
            category_ids = tuple(
                painting.painting_id
                for painting in available_paintings
                if painting.category == category
            )
            try:
                start_learning_session(category, category_ids)
            except (OSError, ValueError) as error:
                st.error(f"Could not start Learn session: {error}")
            else:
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


def _extract_upload_field_updates(answer: str) -> dict[str, str] | None:
    marker = "PAINTING_FIELDS_JSON:"
    marker_position = answer.rfind(marker)
    if marker_position < 0:
        return None

    payload = answer[marker_position + len(marker) :].strip()
    try:
        field_values = json.loads(payload)
    except json.JSONDecodeError:
        return None
    if (
        not isinstance(field_values, list)
        or len(field_values) != len(_UPLOAD_CHAT_FIELD_KEYS)
        or any(not isinstance(value, str) for value in field_values)
    ):
        return None
    return {
        key: value.strip()
        for key, value in zip(_UPLOAD_CHAT_FIELD_KEYS, field_values)
        if value.strip()
    }


def _build_upload_chat_request_input(
    question: str,
) -> ResponseInputParam:
    return [{"role": "user", "content": question}]


def _render_upload_chat(image_bytes: bytes) -> None:
    image_key = hashlib.sha256(image_bytes).hexdigest()[:16]
    conversation_key = f"upload_{image_key}"
    all_conversations = st.session_state.setdefault(
        "paintings_world_upload_chat",
        {},
    )
    messages = all_conversations.setdefault(conversation_key, [])

    st.subheader("Asystent do uzupełniania bazy danych")
    with st.expander("Chat settings", expanded=False):
        model = st.selectbox(
            "OpenAI model",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(DEFAULT_MODEL),
            key="paintings_world_upload_model",
        )
        max_tokens = st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=DEFAULT_MAX_OUTPUT_TOKENS,
            step=100,
            key="paintings_world_upload_max_tokens",
        )

    with st.container(key="paintings_world_upload_chat_controls"):
        if st.button(
            "Clear conversation",
            key=f"paintings_world_upload_clear_chat_{image_key}",
        ):
            all_conversations[conversation_key] = []
            st.rerun()

    for message_index, message in enumerate(messages):
        with st.chat_message(message["role"]):
            st.write(message["content"])
            usage = message.get("usage")
            if usage:
                input_tokens = usage["input_tokens"]
                output_tokens = usage["output_tokens"]
                st.caption(
                    "Tokens used · "
                    f"input: {input_tokens if input_tokens is not None else 'unavailable'} · "
                    f"output: {output_tokens if output_tokens is not None else 'unavailable'}"
                )
            citations = message.get("citations", [])
            if citations:
                st.caption("Źródła:")
                for citation_index, citation in enumerate(citations):
                    st.link_button(
                        citation["title"],
                        citation["url"],
                        key=(
                            f"paintings_world_upload_source_{image_key}_"
                            f"{message_index}_{citation_index}"
                        ),
                        use_container_width=False,
                    )
            if message.get("field_update_error"):
                st.warning(
                    "The answer did not include a valid field list, so the "
                    "text boxes were not updated."
                )

    question = st.chat_input(
        "Podaj tytuł obrazu, żeby znaleźć informacje do podania w bazie danych",
        key=f"paintings_world_upload_chat_input_{image_key}",
        max_chars=MAX_MESSAGE_CHARS,
    )
    if not question:
        return
    question = question.strip()
    if not question:
        st.error("Enter a question.")
        return

    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        st.error("OPENAI_API_KEY is missing. Add it to the repository .env file.")
        return

    try:
        instructions = load_chatbot_instructions(_UPLOAD_INSTRUCTIONS_FILE)
    except (OSError, ValueError) as error:
        st.error(f"Could not load chatbot instructions: {error}")
        return
    web_search_tools: list[ToolParam] = [
        {"type": "web_search", "search_context_size": "low"}
    ]
    with st.spinner("Contacting OpenAI..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions,
                input=_build_upload_chat_request_input(question),
                max_output_tokens=int(max_tokens),
                tools=web_search_tools,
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

    field_updates = _extract_upload_field_updates(answer)
    if field_updates:
        pending_updates = st.session_state.setdefault(
            "paintings_world_upload_pending_field_updates",
            {},
        )
        pending_updates.update(field_updates)
    messages.extend(
        [
            {"role": "user", "content": question},
            {
                "role": "assistant",
                "content": answer,
                "usage": stats,
                "citations": response_citations(response),
                "field_update_error": field_updates is None,
            },
        ]
    )
    st.rerun()


def _render_upload_tab() -> None:
    pending_field_updates = st.session_state.pop(
        "paintings_world_upload_pending_field_updates",
        {},
    )
    for key, value in pending_field_updates.items():
        st.session_state[key] = value

    st.subheader("Add a painting")
    st.caption("Supported image formats: JPG, PNG, and WEBP.")
    uploaded_file = st.file_uploader(
        "Drop an image here or browse",
        type=["jpg", "jpeg", "png", "webp"],
        key="paintings_world_upload_image",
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
            key="paintings_world_upload_polish_title",
        )
        english_title = st.text_input(
            "English title *",
            key="paintings_world_upload_english_title",
        )
        artist = st.text_input(
            "Artist *",
            key="paintings_world_upload_artist",
        )
    with right_column:
        category = st.text_input(
            "Style / category *",
            key="paintings_world_upload_category",
        )
        subcategory = st.text_input(
            "Style / subcategory (optional)",
            key="paintings_world_upload_subcategory",
        )
        year = st.text_input(
            "Year painted *",
            key="paintings_world_upload_year",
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
            _clear_painting_data_caches()
            st.rerun()

    success_id = st.session_state.pop(
        "paintings_world_upload_success",
        None,
    )
    if success_id is not None:
        st.success(f"Painting added successfully.")

    if image_is_valid:
        _render_upload_chat(image_bytes)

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
    quiz_tab, learn_tab, upload_tab = st.tabs(
        ["Quiz", "Learn", "Upload database"],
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
            _render_learning_history(learning_history)
            _render_learning_tab(
                paintings_by_id,
                images,
                available_paintings,
                learning_history,
            )
    with upload_tab:
        if upload_tab.open:
            _render_upload_tab()
