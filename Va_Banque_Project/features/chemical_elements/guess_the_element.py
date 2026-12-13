"""Guess the element quiz and its sidebar controls."""

import html
import time
from typing import Any, TypeGuard

import streamlit as st

from features.chemical_elements import data, quiz_history, ui
from features.chemical_elements.quiz_history import (
    QuizHistory,
    QuizMode,
    QuizQuestionResult,
    QuizRecord,
)
from features.chemical_elements.quiz_history_ui import render_history


QUIZ_OPTIONS: tuple[tuple[QuizMode, str], ...] = (
    ("symbol", "Identify  \nby symbol"),
    ("element_name", "Identify  \nby element name"),
    ("atomic_number", "Identify  \nby atomic number"),
)
_QUIZ_OPTIONS = QUIZ_OPTIONS
DEFAULT_QUESTION_COUNT = 20
_DEFAULT_QUESTION_COUNT = DEFAULT_QUESTION_COUNT
_PENDING_MODE_KEY = "chemical_elements_quiz_pending_mode"
_PENDING_ACTION_KEY = "chemical_elements_quiz_pending_action"
_CHANGE_CATEGORY_OPEN_KEY = "chemical_elements_quiz_change_category_open"
_CONFIRM_FORFEIT_KEY = "chemical_elements_quiz_confirm_forfeit"
_QUIZ_SESSION_INITIALIZED_KEY = "chemical_elements_quiz_session_initialized"
_FAMILY_SELECTION_KEY = "chemical_elements_guess_quiz_selected_families"
_FAMILY_SELECTION_INITIALIZED_KEY = (
    "chemical_elements_guess_quiz_family_selection_initialized"
)
_QUESTION_COUNT_KEY = "chemical_elements_quiz_question_count"
_CURRENT_QUIZ_ID_KEY = "chemical_elements_quiz_current_id"
_TARGET_KEY = "chemical_elements_quiz_target"
_INCORRECT_KEY = "chemical_elements_quiz_incorrect"
_INCORRECT_AT_KEY = "chemical_elements_quiz_incorrect_at"
_DIALOG_TARGET_KEY = "chemical_elements_quiz_dialog_target"
_ACTION_ERROR_KEY = "chemical_elements_quiz_action_error"
_LEGACY_SESSION_KEYS = (
    "chemical_elements_quiz_mode",
    "chemical_elements_quiz_active",
    "chemical_elements_quiz_revealed",
)
_WRONG_ANSWER_DURATION = 1.6


def render_quiz_styles(
    incorrect_number: int | None,
    incorrect_at: float | None,
    answer_number: int | None,
    wrong_answer_duration: float = _WRONG_ANSWER_DURATION,
) -> None:
    incorrect_rule = ""
    revealed_rule = ""
    if incorrect_number is not None and incorrect_at is not None:
        remaining = wrong_answer_duration - (time.monotonic() - incorrect_at)
        if remaining > 0:
            incorrect_rule = f"""
            .st-key-chemical-periodic-table
            .st-key-chemical-quiz-element-{incorrect_number}
            .stButton button::after {{
                content: "";
                position: absolute;
                z-index: 1;
                inset: 0;
                background: #ff0000;
                pointer-events: none;
                animation: chemical-quiz-wrong-answer
                    {remaining:.3f}s steps(1, end) forwards;
            }}
            """
    if answer_number is not None:
        revealed_rule = f"""
        .st-key-chemical-periodic-table
        .st-key-chemical-quiz-element-{answer_number}
        .stButton button,
        .st-key-chemical-periodic-table
        .st-key-chemical-quiz-element-{answer_number}
        .stButton button:hover {{
            background-color: #34a853 !important;
            border-color: #23803d !important;
            color: #ffffff !important;
        }}
        """

    st.markdown(
        f"""
        <style>
        @keyframes chemical-quiz-wrong-answer {{
            from {{ opacity: 1; }}
            to {{ opacity: 0; }}
        }}
        .st-key-chemical-quiz-current-clue .chemical-quiz-sidebar-clue {{
            display: flex;
            width: 100%;
            min-height: 4.5rem;
            box-sizing: border-box;
            align-items: center;
            justify-content: center;
            border-radius: 6px;
            background: rgba(25, 25, 25, 0.9);
            color: #ffffff;
            font-size: 2rem;
            font-weight: 900;
            line-height: 1.15;
            text-align: center;
            overflow-wrap: anywhere;
            padding: 0.5rem;
        }}
        [data-testid="stSidebar"]
        .st-key-chemical-quiz-change-category-symbol .stButton button,
        [data-testid="stSidebar"]
        .st-key-chemical-quiz-change-category-element_name .stButton button,
        [data-testid="stSidebar"]
        .st-key-chemical-quiz-change-category-atomic_number .stButton button {{
            height: 5rem !important;
            min-height: 5rem !important;
            max-height: 5rem !important;
            box-sizing: border-box;
            line-height: 1.15;
            white-space: normal;
        }}
        [data-testid="stSidebar"]
        .st-key-chemical-identify-change-category-symbol .stButton button,
        [data-testid="stSidebar"]
        .st-key-chemical-identify-change-category-element_name .stButton button,
        [data-testid="stSidebar"]
        .st-key-chemical-identify-change-category-atomic_number .stButton button {{
            height: 5rem !important;
            min-height: 5rem !important;
            max-height: 5rem !important;
            box-sizing: border-box;
            line-height: 1.15;
            white-space: normal;
        }}
        .st-key-chemical-identify-answer input {{
            min-height: 4.5rem !important;
            box-sizing: border-box;
            border: 1px solid rgba(255, 255, 255, 0.55) !important;
            border-radius: 6px !important;
            background: rgba(25, 25, 25, 0.9) !important;
            color: #ffffff !important;
            font-size: 2rem !important;
            font-weight: 900 !important;
            text-align: center;
        }}
        .st-key-chemical-identify-answer input::placeholder {{
            color: rgba(255, 255, 255, 0.7) !important;
        }}
        .st-key-chemical-quiz-initial-start .stButton button,
        .st-key-chemical-quiz-change-start .stButton button,
        .st-key-chemical-identify-initial-start .stButton button,
        .st-key-chemical-identify-change-start .stButton button {{
            background: #238636 !important;
            border-color: #1f6e2f !important;
            color: #ffffff !important;
            font-weight: 700;
        }}
        .chemical-quiz-answer-feedback {{
            width: 100%;
            height: 3.2rem;
            box-sizing: border-box;
            display: flex;
            align-items: center;
            justify-content: center;
            border: 1px solid #218838;
            border-radius: 0.4rem;
            background: #d4edda;
            color: #155724;
            font-weight: 800;
            text-align: center;
        }}
        .st-key-chemical-quiz-answer-footer .stButton button {{
            height: 6.9rem !important;
            min-height: 6.9rem !important;
            max-height: 6.9rem !important;
            box-sizing: border-box;
            font-size: 1rem !important;
            font-weight: 900 !important;
        }}
        .st-key-chemical-quiz-answer-footer .stButton button p {{
            font-size: 300% !important;
            font-weight: 900 !important;
            line-height: 1.05 !important;
        }}
        .chemical-quiz-previous-answers {{
            min-height: 3.2rem;
            box-sizing: border-box;
            display: flex;
            align-items: center;
            padding: 0.8rem 1rem;
            border: 1px solid rgba(255, 255, 255, 0.35);
            border-radius: 0.4rem;
            margin-top: 0.5rem;
        }}
        {incorrect_rule}
        {revealed_rule}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _record_action_error(error: Exception, action: str) -> None:
    st.session_state[_ACTION_ERROR_KEY] = f"Could not {action}: {error}"


def _submit_guess(atomic_number: int) -> None:
    quiz_id = st.session_state.get(_CURRENT_QUIZ_ID_KEY)
    target_number = st.session_state.get(_TARGET_KEY)
    if not isinstance(quiz_id, str) or not isinstance(target_number, int):
        _record_action_error(ValueError("There is no active quiz question."), "save answer")
        return

    try:
        if atomic_number == target_number:
            quiz_history.record_correct_answer(quiz_id)
        else:
            quiz_history.record_incorrect_guess(quiz_id, atomic_number)
    except (OSError, ValueError) as error:
        _record_action_error(error, "save answer")
        return

    if atomic_number == target_number:
        st.session_state[_INCORRECT_KEY] = None
        st.session_state[_INCORRECT_AT_KEY] = None
        st.session_state[_DIALOG_TARGET_KEY] = target_number
    else:
        st.session_state[_INCORRECT_KEY] = atomic_number
        st.session_state[_INCORRECT_AT_KEY] = time.monotonic()


def _give_up(quiz_id: str) -> None:
    target_number = st.session_state.get(_TARGET_KEY)
    try:
        quiz_history.reveal_current_answer(quiz_id)
    except (OSError, ValueError) as error:
        _record_action_error(error, "reveal the answer")
    else:
        st.session_state[_INCORRECT_KEY] = None
        st.session_state[_INCORRECT_AT_KEY] = None
        st.session_state[_DIALOG_TARGET_KEY] = target_number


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
            question_count=question_count,
        )
    except (OSError, ValueError) as error:
        _record_action_error(error, "start quiz")
        return

    st.session_state[_CURRENT_QUIZ_ID_KEY] = history.active_quiz_id
    st.session_state[_PENDING_MODE_KEY] = None
    st.session_state[_PENDING_ACTION_KEY] = None
    st.session_state[_CHANGE_CATEGORY_OPEN_KEY] = False
    st.session_state[_CONFIRM_FORFEIT_KEY] = False
    st.session_state[_TARGET_KEY] = None
    st.session_state[_INCORRECT_KEY] = None
    st.session_state[_INCORRECT_AT_KEY] = None
    st.session_state[_DIALOG_TARGET_KEY] = None
    st.rerun()


def _mode_is_valid(value: object) -> TypeGuard[QuizMode]:
    return isinstance(value, str) and value in quiz_history.QUIZ_MODES


def _select_quiz_category(mode: QuizMode, element_count: int) -> None:
    st.session_state[_PENDING_MODE_KEY] = mode
    st.session_state[_QUESTION_COUNT_KEY] = min(
        _DEFAULT_QUESTION_COUNT,
        element_count,
    )


def _render_category_buttons(
    selected_mode: object,
    elements: tuple[dict[str, Any], ...],
    *,
    in_sidebar: bool,
    key_prefix: str,
) -> object:
    current_selection = selected_mode if _mode_is_valid(selected_mode) else None
    columns = st.sidebar.columns(3) if in_sidebar else st.columns(3)
    for column, (mode, label) in zip(columns, _QUIZ_OPTIONS):
        with column:
            st.button(
                label,
                key=f"chemical-quiz-{key_prefix}-category-{mode}",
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
        question_count_default=_DEFAULT_QUESTION_COUNT,
    )
    if not quiz_elements:
        return

    question_count = st.session_state.get(_QUESTION_COUNT_KEY)
    if (
        type(question_count) is not int
        or not 1 <= question_count <= len(quiz_elements)
    ):
        st.session_state[_QUESTION_COUNT_KEY] = min(
            _DEFAULT_QUESTION_COUNT,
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
    with st.container(key="chemical-quiz-initial-start"):
        if st.button(
            "Start quiz",
            key="chemical-quiz-start-initial",
            type="primary",
            use_container_width=True,
        ):
            question_count = st.session_state.get(_QUESTION_COUNT_KEY)
            if type(question_count) is not int:
                st.error("The number of quiz questions must be an integer.")
            else:
                _begin_quiz(selected_mode, quiz_elements, question_count)


def _render_quiz_sidebar(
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
        current_result = active_quiz.results[active_quiz.current_index]
        with st.sidebar.container(key="chemical-quiz-current-clue"):
            st.markdown(
                '<div class="chemical-quiz-sidebar-clue">'
                f"{html.escape(format_quiz_clue(target, active_quiz.mode))}"
                "</div>",
                unsafe_allow_html=True,
            )
        if not current_result.solved and not current_result.revealed:
            st.sidebar.button(
                "Give up",
                key=f"chemical-quiz-give-up-{active_quiz.quiz_id}",
                on_click=_give_up,
                args=(active_quiz.quiz_id,),
                use_container_width=True,
            )

        restart_column, change_column = st.sidebar.columns(2)
        with restart_column:
            if st.button(
                "Restart quiz",
                key="chemical-quiz-restart",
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
                st.session_state[_CHANGE_CATEGORY_OPEN_KEY] = False
                st.session_state[_CONFIRM_FORFEIT_KEY] = True
        with change_column:
            if st.button(
                "Change quiz category",
                key="chemical-quiz-change-category",
                use_container_width=True,
            ):
                change_is_open = not st.session_state.get(
                    _CHANGE_CATEGORY_OPEN_KEY,
                    False,
                )
                st.session_state[_CHANGE_CATEGORY_OPEN_KEY] = change_is_open
                st.session_state[_PENDING_MODE_KEY] = None
                if change_is_open:
                    st.session_state[_QUESTION_COUNT_KEY] = min(
                        _DEFAULT_QUESTION_COUNT,
                        len(elements),
                    )

        if st.session_state.get(_CHANGE_CATEGORY_OPEN_KEY, False):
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
                    question_count_default=_DEFAULT_QUESTION_COUNT,
                )
                if quiz_elements:
                    question_count = st.session_state.get(_QUESTION_COUNT_KEY)
                    if (
                        type(question_count) is not int
                        or not 1 <= question_count <= len(quiz_elements)
                    ):
                        st.session_state[_QUESTION_COUNT_KEY] = min(
                            _DEFAULT_QUESTION_COUNT,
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
                    with st.sidebar.container(key="chemical-quiz-change-start"):
                        if st.button(
                            "Start quiz",
                            key="chemical-quiz-start-change",
                            type="primary",
                            use_container_width=True,
                        ):
                            st.session_state[_PENDING_ACTION_KEY] = "change_category"
                            st.session_state[_CONFIRM_FORFEIT_KEY] = True

    render_history(
        history,
        quiz_history.HISTORY_PATH,
        key_prefix="chemical-quiz",
        expander_label="Chemical elements quiz history",
    )


def format_quiz_clue(element: dict[str, Any], mode: QuizMode) -> str:
    if mode == "symbol":
        return str(element["symbol"])
    if mode == "element_name":
        return str(element["nazwa_pl"])
    if mode == "atomic_number":
        return str(element["Z"])
    if mode == "atomic_mass":
        atomic_mass = element.get("masa_atomowa_u")
        if atomic_mass is None or not str(atomic_mass).strip():
            return "n/a"
        return f"{atomic_mass} u"
    raise ValueError(f"Unknown chemical elements quiz mode: {mode}")


def _render_answer_feedback(
    quiz: QuizRecord,
    result: QuizQuestionResult,
    elements_by_number: dict[int, dict[str, Any]],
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
            current_guesses = tuple(dict.fromkeys(result.incorrect_guesses))
            current_symbols = ", ".join(
                str(elements_by_number[guess]["symbol"])
                for guess in current_guesses
                if guess in elements_by_number
            )
            current_text = html.escape(current_symbols or "None")
            if result.solved and not result.incorrect_guesses:
                previous_content = (
                    "<strong>Correctly guessed at first attempt</strong>"
                )
            else:
                previous_content = (
                    "<strong>Your previous incorrect answers:</strong>"
                    f"&nbsp;{current_text}"
                )
            st.markdown(
                '<div class="chemical-quiz-previous-answers">'
                f"{previous_content}</div>",
                unsafe_allow_html=True,
            )
        with next_column:
            if st.button(
                "Next guess ->",
                key=f"chemical-quiz-next-{quiz.quiz_id}-{quiz.current_index}",
                type="primary",
                use_container_width=True,
            ):
                try:
                    quiz_history.advance_quiz(quiz.quiz_id)
                except (OSError, ValueError) as error:
                    st.error(f"Could not advance the quiz: {error}")
                else:
                    st.session_state[_INCORRECT_KEY] = None
                    st.session_state[_INCORRECT_AT_KEY] = None
                    st.session_state[_DIALOG_TARGET_KEY] = None
                    st.rerun()


@st.dialog("Are you sure?", width="small", dismissible=False)
def _confirm_forfeit_quiz(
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
            key="chemical-quiz-confirm-forfeit-yes",
            type="primary",
            use_container_width=True,
        ):
            _begin_quiz(mode, elements, question_count)
    with no_column:
        if st.button(
            "No",
            key="chemical-quiz-confirm-forfeit-no",
            use_container_width=True,
        ):
            st.session_state[_CONFIRM_FORFEIT_KEY] = False
            st.session_state[_PENDING_MODE_KEY] = None
            st.session_state[_PENDING_ACTION_KEY] = None
            if action == "change_category":
                st.session_state[_CHANGE_CATEGORY_OPEN_KEY] = False
            st.rerun()


def render() -> None:
    """Render the quiz table and navigation controls."""
    for key in _LEGACY_SESSION_KEYS:
        st.session_state.pop(key, None)

    try:
        data.ensure_database()
        elements = tuple(data.get_elements())
        history = quiz_history.load_quiz_history()
        if not st.session_state.get(_QUIZ_SESSION_INITIALIZED_KEY):
            history = quiz_history.forfeit_active_quiz()
            st.session_state[_QUIZ_SESSION_INITIALIZED_KEY] = True
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Could not load the chemical-elements quiz: {error}")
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
        if active_quiz.current_index < len(active_quiz.element_order):
            st.session_state[_TARGET_KEY] = active_quiz.element_order[
                active_quiz.current_index
            ]
    else:
        st.session_state[_CURRENT_QUIZ_ID_KEY] = None
        st.session_state[_TARGET_KEY] = None
        st.session_state[_INCORRECT_KEY] = None
        st.session_state[_INCORRECT_AT_KEY] = None
        st.session_state[_DIALOG_TARGET_KEY] = None

    style_answer_number = None
    if active_quiz is not None:
        active_target_number = active_quiz.element_order[active_quiz.current_index]
        active_result = active_quiz.results[active_quiz.current_index]
        if active_result.solved or active_result.revealed:
            style_answer_number = active_target_number
    render_quiz_styles(
        st.session_state.get(_INCORRECT_KEY),
        st.session_state.get(_INCORRECT_AT_KEY),
        style_answer_number,
    )

    action_error = st.session_state.pop(_ACTION_ERROR_KEY, None)
    if action_error:
        st.error(action_error)

    _render_quiz_sidebar(history, elements, elements_by_number)
    (
        button_height,
        button_width,
        symbol_font_size,
        table_scale,
    ) = ui.render_display_settings()

    if st.session_state.get(_CONFIRM_FORFEIT_KEY):
        pending_mode = st.session_state.get(_PENDING_MODE_KEY)
        pending_action = st.session_state.get(_PENDING_ACTION_KEY)
        question_count = st.session_state.get(_QUESTION_COUNT_KEY)
        if (
            not _mode_is_valid(pending_mode)
            or pending_action not in {"change_category", "restart"}
            or (pending_action == "change_category" and active_quiz is None)
        ):
            st.session_state[_CONFIRM_FORFEIT_KEY] = False
        elif type(question_count) is not int:
            st.session_state[_CONFIRM_FORFEIT_KEY] = False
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
                st.session_state[_CONFIRM_FORFEIT_KEY] = False
            else:
                _confirm_forfeit_quiz(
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
    answer_number = (
        target_number
        if current_result.solved or current_result.revealed
        else None
    )
    dialog_target = st.session_state.get(_DIALOG_TARGET_KEY)
    if answer_number is not None:
        dialog_target = target_number
        st.session_state[_DIALOG_TARGET_KEY] = target_number
    else:
        dialog_target = None
        st.session_state[_DIALOG_TARGET_KEY] = None

    ui.render_quiz_periodic_table(
        elements,
        button_height=button_height,
        button_width=button_width,
        symbol_font_size=symbol_font_size,
        table_scale=table_scale,
        on_element_click=_submit_guess,
        quiz_locked=answer_number is not None,
    )

    if dialog_target is not None:
        ui.show_element_dialog(
            target,
            render_footer=lambda: _render_answer_feedback(
                active_quiz,
                current_result,
                elements_by_number,
            ),
        )
