"""Reverse chemical-elements quiz: identify the highlighted element."""

import html
import time
from typing import Any, TypeGuard

import streamlit as st

from features.chemical_elements import data, quiz_history, ui
from features.chemical_elements.guess_the_element import (
    DEFAULT_QUESTION_COUNT,
    QUIZ_OPTIONS,
    render_quiz_styles,
)
from features.chemical_elements.quiz_history import (
    QuizHistory,
    QuizMode,
    QuizQuestionResult,
    QuizRecord,
)
from features.chemical_elements.quiz_history_ui import render_history


_PENDING_MODE_KEY = "chemical_identify_pending_mode"
_PENDING_ACTION_KEY = "chemical_identify_pending_action"
_CHANGE_OPEN_KEY = "chemical_identify_change_category_open"
_CONFIRM_KEY = "chemical_identify_confirm_forfeit"
_SESSION_INITIALIZED_KEY = "chemical_identify_session_initialized"
_FAMILY_SELECTION_KEY = "chemical_identify_selected_families"
_FAMILY_SELECTION_INITIALIZED_KEY = (
    "chemical_identify_family_selection_initialized"
)
_QUESTION_COUNT_KEY = "chemical_identify_question_count"
_CURRENT_QUIZ_ID_KEY = "chemical_identify_current_quiz_id"
_TARGET_KEY = "chemical_identify_target"
_ANSWER_KEY = "chemical-identify-answer"
_ANSWER_ERROR_KEY = "chemical_identify_answer_error"
_INCORRECT_AT_KEY = "chemical_identify_incorrect_at"
_DIALOG_TARGET_KEY = "chemical_identify_dialog_target"
_ACTION_ERROR_KEY = "chemical_identify_action_error"
_HISTORY_PATH = quiz_history.IDENTIFY_HISTORY_PATH
_MODE_SET = frozenset(mode for mode, _ in QUIZ_OPTIONS)


def _mode_is_valid(value: object) -> TypeGuard[QuizMode]:
    return isinstance(value, str) and value in _MODE_SET


def _select_quiz_category(mode: QuizMode, element_count: int) -> None:
    st.session_state[_PENDING_MODE_KEY] = mode
    st.session_state[_QUESTION_COUNT_KEY] = min(
        DEFAULT_QUESTION_COUNT,
        element_count,
    )


def _record_action_error(error: Exception, action: str) -> None:
    st.session_state[_ACTION_ERROR_KEY] = f"Could not {action}: {error}"


def _answer_matches(answer: str, element: dict[str, Any], mode: QuizMode) -> bool:
    normalized_answer = answer.strip().casefold()
    if mode == "symbol":
        accepted_answers = (str(element["symbol"]),)
    elif mode == "element_name":
        accepted_answers = tuple(
            str(name)
            for name in (element.get("nazwa_pl"), element.get("nazwa_en"))
            if name is not None
        )
    elif mode == "atomic_number":
        accepted_answers = (str(element["Z"]),)
    else:
        raise ValueError(f"Unknown identify-the-element quiz mode: {mode}")
    return normalized_answer in {
        accepted.strip().casefold() for accepted in accepted_answers
    }


def _submit_answer(
    quiz_id: str,
    mode: QuizMode,
    target_number: int,
    element: dict[str, Any],
) -> None:
    answer = st.session_state.get(_ANSWER_KEY, "")
    if not isinstance(answer, str) or not answer.strip():
        return

    is_correct = _answer_matches(answer, element, mode)
    try:
        if is_correct:
            quiz_history.record_correct_answer(quiz_id, _HISTORY_PATH)
        else:
            quiz_history.record_incorrect_answer(
                quiz_id,
                answer,
                _HISTORY_PATH,
            )
    except (OSError, ValueError) as error:
        _record_action_error(error, "save answer")
        return
    else:
        if is_correct:
            st.session_state[_DIALOG_TARGET_KEY] = target_number
            st.session_state[_ANSWER_ERROR_KEY] = None
            st.session_state[_INCORRECT_AT_KEY] = None
        else:
            st.session_state[_ANSWER_ERROR_KEY] = "Incorrect answer. Try again."
            st.session_state[_INCORRECT_AT_KEY] = time.monotonic()
    st.session_state[_ANSWER_KEY] = ""


def _give_up(quiz_id: str, target_number: int) -> None:
    try:
        quiz_history.reveal_current_answer(quiz_id, _HISTORY_PATH)
    except (OSError, ValueError) as error:
        _record_action_error(error, "reveal the answer")
    else:
        st.session_state[_DIALOG_TARGET_KEY] = target_number
        st.session_state[_ANSWER_ERROR_KEY] = None
        st.session_state[_INCORRECT_AT_KEY] = None
        st.session_state[_ANSWER_KEY] = ""


def _begin_quiz(
    mode: object,
    elements: tuple[dict[str, Any], ...],
    question_count: int,
) -> None:
    if not _mode_is_valid(mode):
        _record_action_error(ValueError(f"Unknown quiz category: {mode}"), "start quiz")
        return
    try:
        history = quiz_history.start_quiz(
            mode,
            tuple(int(element["Z"]) for element in elements),
            path=_HISTORY_PATH,
            question_count=question_count,
        )
    except (OSError, ValueError) as error:
        _record_action_error(error, "start quiz")
        return

    st.session_state[_CURRENT_QUIZ_ID_KEY] = history.active_quiz_id
    st.session_state[_PENDING_MODE_KEY] = None
    st.session_state[_PENDING_ACTION_KEY] = None
    st.session_state[_CHANGE_OPEN_KEY] = False
    st.session_state[_CONFIRM_KEY] = False
    st.session_state[_TARGET_KEY] = None
    st.session_state[_ANSWER_KEY] = ""
    st.session_state[_ANSWER_ERROR_KEY] = None
    st.session_state[_INCORRECT_AT_KEY] = None
    st.session_state[_DIALOG_TARGET_KEY] = None
    st.rerun()


def _render_category_buttons(
    selected_mode: object,
    elements: tuple[dict[str, Any], ...],
    *,
    in_sidebar: bool,
    key_prefix: str,
) -> object:
    current_selection = selected_mode if _mode_is_valid(selected_mode) else None
    columns = st.sidebar.columns(3) if in_sidebar else st.columns(3)
    for column, (mode, label) in zip(columns, QUIZ_OPTIONS):
        with column:
            st.button(
                label,
                key=f"chemical-identify-{key_prefix}-category-{mode}",
                type="primary" if current_selection == mode else "secondary",
                use_container_width=True,
                on_click=_select_quiz_category,
                args=(mode, len(elements)),
            )
    return current_selection


def _render_initial_selection(
    elements: tuple[dict[str, Any], ...],
) -> None:
    st.subheader("Choose a quiz category")
    selected_mode = _render_category_buttons(
        st.session_state.get(_PENDING_MODE_KEY),
        elements,
        in_sidebar=False,
        key_prefix="initial",
    )
    if not _mode_is_valid(selected_mode):
        return

    quiz_elements = ui.render_quiz_family_filters(
        elements,
        selection_key=_FAMILY_SELECTION_KEY,
        initialized_key=_FAMILY_SELECTION_INITIALIZED_KEY,
        question_count_key=_QUESTION_COUNT_KEY,
        question_count_default=DEFAULT_QUESTION_COUNT,
    )
    if not quiz_elements:
        return

    question_count = st.session_state.get(_QUESTION_COUNT_KEY)
    if (
        type(question_count) is not int
        or not 1 <= question_count <= len(quiz_elements)
    ):
        st.session_state[_QUESTION_COUNT_KEY] = min(
            DEFAULT_QUESTION_COUNT,
            len(quiz_elements),
        )
    st.number_input(
        "Number of questions",
        min_value=1,
        max_value=len(quiz_elements),
        step=1,
        key=_QUESTION_COUNT_KEY,
        on_change=ui.notify_if_quiz_question_limit_reached,
        args=(_QUESTION_COUNT_KEY, len(quiz_elements)),
    )
    with st.container(key="chemical-identify-initial-start"):
        if st.button(
            "Start quiz",
            key="chemical-identify-start-initial",
            type="primary",
            use_container_width=True,
        ):
            question_count = st.session_state.get(_QUESTION_COUNT_KEY)
            if type(question_count) is int:
                _begin_quiz(selected_mode, quiz_elements, question_count)
            else:
                st.error("The number of quiz questions must be an integer.")


def _render_answer_box(
    quiz: QuizRecord,
    target_number: int,
    target: dict[str, Any],
    result: QuizQuestionResult,
) -> None:
    resolved = result.solved or result.revealed
    with st.sidebar.container(key="chemical-quiz-current-clue"):
        st.text_input(
            "Your answer",
            key=_ANSWER_KEY,
            label_visibility="collapsed",
            placeholder="",
            max_chars=64,
            disabled=resolved,
            on_change=(
                None
                if resolved
                else _submit_answer
            ),
            args=(quiz.quiz_id, quiz.mode, target_number, target),
        )
    if not resolved:
        st.sidebar.button(
            "Submit answer",
            key=f"chemical-identify-submit-{quiz.quiz_id}-{quiz.current_index}",
            type="primary",
            on_click=_submit_answer,
            args=(quiz.quiz_id, quiz.mode, target_number, target),
            use_container_width=True,
        )
        if st.session_state.get(_ANSWER_ERROR_KEY):
            st.sidebar.error(st.session_state[_ANSWER_ERROR_KEY])
        st.sidebar.button(
            "Give up",
            key=f"chemical-identify-give-up-{quiz.quiz_id}",
            on_click=_give_up,
            args=(quiz.quiz_id, target_number),
            use_container_width=True,
        )


def _render_feedback(
    quiz: QuizRecord,
    result: QuizQuestionResult,
) -> None:
    if not result.solved and not result.revealed:
        return

    with st.container(key="chemical-quiz-answer-footer"):
        message_column, next_column = st.columns([7, 3], gap="small")
        with message_column:
            message = "Correct!" if result.solved else "Answer revealed."
            st.markdown(
                f'<div class="chemical-quiz-answer-feedback">{message}</div>',
                unsafe_allow_html=True,
            )
            previous_answers = ", ".join(
                dict.fromkeys(result.incorrect_answers)
            )
            if result.solved and not result.incorrect_answers:
                previous_content = (
                    "<strong>Correctly guessed at first attempt</strong>"
                )
            else:
                previous_content = (
                    "<strong>Your previous incorrect answers:</strong>"
                    f"&nbsp;{html.escape(previous_answers or 'None')}"
                )
            st.markdown(
                '<div class="chemical-quiz-previous-answers">'
                f"{previous_content}</div>",
                unsafe_allow_html=True,
            )
        with next_column:
            if st.button(
                "Next guess ->",
                key=f"chemical-identify-next-{quiz.quiz_id}-{quiz.current_index}",
                type="primary",
                use_container_width=True,
            ):
                try:
                    quiz_history.advance_quiz(quiz.quiz_id, _HISTORY_PATH)
                except (OSError, ValueError) as error:
                    st.error(f"Could not advance the quiz: {error}")
                else:
                    st.session_state[_ANSWER_KEY] = ""
                    st.session_state[_ANSWER_ERROR_KEY] = None
                    st.session_state[_INCORRECT_AT_KEY] = None
                    st.session_state[_DIALOG_TARGET_KEY] = None
                    st.rerun()


@st.dialog("Are you sure?", width="small", dismissible=False)
def _confirm_forfeit(
    mode: QuizMode,
    elements: tuple[dict[str, Any], ...],
    question_count: int,
    action: str,
) -> None:
    prompt = (
        "Are you sure you want to restart the quiz?"
        if action == "restart"
        else "Are you sure you want to forfeit current quiz?"
    )
    st.write(prompt)
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key="chemical-identify-confirm-yes",
            type="primary",
            use_container_width=True,
        ):
            _begin_quiz(mode, elements, question_count)
    with no_column:
        if st.button(
            "No",
            key="chemical-identify-confirm-no",
            use_container_width=True,
        ):
            st.session_state[_CONFIRM_KEY] = False
            st.session_state[_PENDING_MODE_KEY] = None
            st.session_state[_PENDING_ACTION_KEY] = None
            if action == "change_category":
                st.session_state[_CHANGE_OPEN_KEY] = False
            st.rerun()


def _render_sidebar(
    history: QuizHistory,
    elements: tuple[dict[str, Any], ...],
    elements_by_number: dict[int, dict[str, Any]],
) -> None:
    active_quiz = next(
        (
            quiz
            for quiz in history.quizzes
            if quiz.quiz_id == history.active_quiz_id
        ),
        None,
    )
    if active_quiz is not None:
        progress = min(
            active_quiz.current_index + 1,
            len(active_quiz.element_order),
        )
        st.sidebar.caption(
            f"Quiz progress: {progress}/{len(active_quiz.element_order)}"
        )
        target_number = active_quiz.element_order[active_quiz.current_index]
        target = elements_by_number[target_number]
        result = active_quiz.results[active_quiz.current_index]
        _render_answer_box(active_quiz, target_number, target, result)

        restart_column, change_column = st.sidebar.columns(2)
        with restart_column:
            if st.button(
                "Restart quiz",
                key="chemical-identify-restart",
                use_container_width=True,
                disabled=not ui.filter_elements_by_families(
                    elements,
                    ui.get_quiz_selected_families(
                        _FAMILY_SELECTION_KEY,
                        _FAMILY_SELECTION_INITIALIZED_KEY,
                    ),
                ),
            ):
                quiz_elements = ui.filter_elements_by_families(
                    elements,
                    ui.get_quiz_selected_families(
                        _FAMILY_SELECTION_KEY,
                        _FAMILY_SELECTION_INITIALIZED_KEY,
                    ),
                )
                st.session_state[_PENDING_MODE_KEY] = active_quiz.mode
                st.session_state[_PENDING_ACTION_KEY] = "restart"
                st.session_state[_QUESTION_COUNT_KEY] = min(
                    len(active_quiz.element_order),
                    len(quiz_elements),
                )
                st.session_state[_CHANGE_OPEN_KEY] = False
                st.session_state[_CONFIRM_KEY] = True
        with change_column:
            if st.button(
                "Change quiz category",
                key="chemical-identify-change-category",
                use_container_width=True,
            ):
                change_is_open = not st.session_state.get(_CHANGE_OPEN_KEY, False)
                st.session_state[_CHANGE_OPEN_KEY] = change_is_open
                st.session_state[_PENDING_MODE_KEY] = None
                if change_is_open:
                    st.session_state[_QUESTION_COUNT_KEY] = min(
                        DEFAULT_QUESTION_COUNT,
                        len(elements),
                    )

        if st.session_state.get(_CHANGE_OPEN_KEY, False):
            selected_mode = _render_category_buttons(
                st.session_state.get(_PENDING_MODE_KEY),
                elements,
                in_sidebar=True,
                key_prefix="change",
            )
            if _mode_is_valid(selected_mode):
                quiz_elements = ui.render_quiz_family_filters(
                    elements,
                    selection_key=_FAMILY_SELECTION_KEY,
                    initialized_key=_FAMILY_SELECTION_INITIALIZED_KEY,
                    question_count_key=_QUESTION_COUNT_KEY,
                    in_sidebar=True,
                    question_count_default=DEFAULT_QUESTION_COUNT,
                )
                if quiz_elements:
                    question_count = st.session_state.get(_QUESTION_COUNT_KEY)
                    if (
                        type(question_count) is not int
                        or not 1 <= question_count <= len(quiz_elements)
                    ):
                        st.session_state[_QUESTION_COUNT_KEY] = min(
                            DEFAULT_QUESTION_COUNT,
                            len(quiz_elements),
                        )
                    st.sidebar.number_input(
                        "Number of questions",
                        min_value=1,
                        max_value=len(quiz_elements),
                        step=1,
                        key=_QUESTION_COUNT_KEY,
                        on_change=ui.notify_if_quiz_question_limit_reached,
                        args=(_QUESTION_COUNT_KEY, len(quiz_elements)),
                    )
                    with st.sidebar.container(
                        key="chemical-identify-change-start"
                    ):
                        if st.button(
                            "Start quiz",
                            key="chemical-identify-start-change",
                            type="primary",
                            use_container_width=True,
                        ):
                            st.session_state[_PENDING_ACTION_KEY] = "change_category"
                            st.session_state[_CONFIRM_KEY] = True

    render_history(
        history,
        _HISTORY_PATH,
        key_prefix="chemical-identify",
        expander_label="Identify the element quiz history",
    )


def render() -> None:
    """Render the Identify the element tab."""
    try:
        data.ensure_database()
        elements = tuple(data.get_elements())
        history = quiz_history.load_quiz_history(_HISTORY_PATH)
        if not st.session_state.get(_SESSION_INITIALIZED_KEY):
            history = quiz_history.forfeit_active_quiz(_HISTORY_PATH)
            st.session_state[_SESSION_INITIALIZED_KEY] = True
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not load the identify-the-element quiz: {error}")
        return
    if not elements:
        st.error("No chemical elements are available for the quiz.")
        return

    elements_by_number = {int(element["Z"]): element for element in elements}
    active_quiz = next(
        (
            quiz
            for quiz in history.quizzes
            if quiz.quiz_id == history.active_quiz_id
        ),
        None,
    )
    if active_quiz is not None:
        missing_numbers = set(active_quiz.element_order) - set(elements_by_number)
        if missing_numbers:
            st.error(
                "The active quiz references elements missing from the database: "
                + ", ".join(map(str, sorted(missing_numbers)))
            )
            return
        st.session_state[_CURRENT_QUIZ_ID_KEY] = active_quiz.quiz_id
        st.session_state[_TARGET_KEY] = active_quiz.element_order[
            active_quiz.current_index
        ]
    else:
        st.session_state[_CURRENT_QUIZ_ID_KEY] = None
        st.session_state[_TARGET_KEY] = None
        st.session_state[_ANSWER_KEY] = ""
        st.session_state[_ANSWER_ERROR_KEY] = None
        st.session_state[_INCORRECT_AT_KEY] = None
        st.session_state[_DIALOG_TARGET_KEY] = None

    incorrect_at = st.session_state.get(_INCORRECT_AT_KEY)
    if not isinstance(incorrect_at, (int, float)):
        incorrect_at = None
    incorrect_number = (
        st.session_state.get(_TARGET_KEY)
        if incorrect_at is not None
        else None
    )
    render_quiz_styles(
        incorrect_number,
        incorrect_at,
        None,
        wrong_answer_duration=0.8,
    )
    action_error = st.session_state.pop(_ACTION_ERROR_KEY, None)
    if action_error:
        st.error(action_error)

    _render_sidebar(history, elements, elements_by_number)
    (
        button_height,
        button_width,
        symbol_font_size,
        table_scale,
    ) = ui.render_display_settings()
    if st.session_state.get(_CONFIRM_KEY):
        pending_mode = st.session_state.get(_PENDING_MODE_KEY)
        pending_action = st.session_state.get(_PENDING_ACTION_KEY)
        question_count = st.session_state.get(_QUESTION_COUNT_KEY)
        if (
            not _mode_is_valid(pending_mode)
            or pending_action not in {"change_category", "restart"}
            or (pending_action == "change_category" and active_quiz is None)
        ):
            st.session_state[_CONFIRM_KEY] = False
        elif type(question_count) is not int:
            st.session_state[_CONFIRM_KEY] = False
        else:
            quiz_elements = (
                ui.filter_elements_by_families(
                    elements,
                    ui.get_quiz_selected_families(
                        _FAMILY_SELECTION_KEY,
                        _FAMILY_SELECTION_INITIALIZED_KEY,
                    ),
                )
                if pending_action in {"change_category", "restart"}
                else elements
            )
            if not quiz_elements:
                st.session_state[_CONFIRM_KEY] = False
            else:
                _confirm_forfeit(
                    pending_mode,
                    quiz_elements,
                    question_count,
                    pending_action,
                )

    action_error = st.session_state.pop(_ACTION_ERROR_KEY, None)
    if action_error:
        st.error(action_error)

    if active_quiz is None:
        latest_quiz = history.quizzes[-1] if history.quizzes else None
        if latest_quiz is not None and latest_quiz.status == "completed":
            st.success(
                f"Quiz completed: {len(latest_quiz.element_order)}/"
                f"{len(latest_quiz.element_order)} elements."
            )
        _render_initial_selection(elements)
        return

    target_number = active_quiz.element_order[active_quiz.current_index]
    target = elements_by_number[target_number]
    current_result = active_quiz.results[active_quiz.current_index]
    ui.render_quiz_periodic_table(
        elements,
        button_height=button_height,
        button_width=button_width,
        symbol_font_size=symbol_font_size,
        table_scale=table_scale,
        quiz_locked=True,
        highlighted_number=target_number,
    )

    if (
        st.session_state.get(_DIALOG_TARGET_KEY) == target_number
        or current_result.solved
        or current_result.revealed
    ):
        ui.show_element_dialog(
            target,
            render_footer=lambda: _render_feedback(active_quiz, current_result),
        )
