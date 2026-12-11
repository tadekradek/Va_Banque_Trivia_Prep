"""Shared history controls for chemical-elements quiz variants."""

from pathlib import Path

import streamlit as st

from features.chemical_elements import quiz_history
from features.chemical_elements.quiz_history import QuizHistory, QuizRecord


_MODE_LABELS = {
    "symbol": "Identify by symbol",
    "element_name": "Identify by element name",
    "atomic_number": "Identify by atomic number",
    "atomic_mass": "Identify by atomic mass",
}


@st.dialog("Quiz statistics", width="medium", dismissible=True)
def _show_quiz_history_dialog(quiz: QuizRecord) -> None:
    statistics = quiz_history.quiz_statistics(quiz)
    started_at = quiz.started_at[:16].replace("T", " ")
    st.caption(f"{_MODE_LABELS[quiz.mode]} · {started_at} UTC")
    st.write(f"Status: {quiz.status.capitalize()}")
    st.write(
        "Elements presented: "
        f"{statistics.elements_presented}/{statistics.total_elements}"
    )
    st.write(f"Elements completed: {statistics.elements_completed}")
    st.write(f"Correct on first try: {statistics.correct_first_try}")
    st.write(
        "Solved after incorrect answers: "
        f"{statistics.solved_after_incorrect_guesses}"
    )
    st.write(f"Answers revealed: {statistics.revealed}")
    st.write(f"Incorrect attempts: {statistics.incorrect_attempts}")


@st.dialog("Clear chemical-elements quiz history", width="small")
def _confirm_clear_quiz_history(path: Path, key_prefix: str) -> None:
    st.write("Are you sure you want to remove all chemical-elements quiz history?")
    yes_column, no_column = st.columns(2)
    with yes_column:
        if st.button(
            "Yes",
            key=f"{key_prefix}-history-clear-yes",
            type="primary",
            use_container_width=True,
        ):
            try:
                quiz_history.clear_quiz_history(path)
            except (OSError, ValueError) as error:
                st.error(f"Could not clear quiz history: {error}")
            else:
                st.rerun()
    with no_column:
        if st.button(
            "No",
            key=f"{key_prefix}-history-clear-no",
            use_container_width=True,
        ):
            st.rerun()


def render_history(
    history: QuizHistory,
    path: Path,
    *,
    key_prefix: str,
    expander_label: str,
) -> None:
    with st.sidebar.expander(expander_label, expanded=False):
        if not history.quizzes:
            st.caption("No chemical-elements quizzes saved yet.")
            return

        status_labels = {
            "active": "active",
            "completed": "completed",
            "forfeited": "forfeited",
        }
        for quiz in reversed(history.quizzes):
            details_column, delete_column = st.columns([5, 1])
            statistics = quiz_history.quiz_statistics(quiz)
            time_label = quiz.started_at[:16].replace("T", " ")
            label = (
                f"{_MODE_LABELS[quiz.mode]} · {time_label} UTC · "
                f"{statistics.elements_presented}/{statistics.total_elements} · "
                f"{status_labels[quiz.status]}"
            )
            with details_column:
                if st.button(
                    label,
                    key=f"{key_prefix}-history-open-{quiz.quiz_id}",
                    use_container_width=True,
                ):
                    _show_quiz_history_dialog(quiz)
            with delete_column:
                if st.button(
                    "x",
                    key=f"{key_prefix}-history-delete-{quiz.quiz_id}",
                    help="Delete this quiz history entry",
                ):
                    try:
                        quiz_history.delete_quiz(quiz.quiz_id, path)
                    except (OSError, ValueError) as error:
                        st.error(f"Could not delete the quiz: {error}")
                    else:
                        st.rerun()

        if st.button(
            "Clear all quiz history",
            key=f"{key_prefix}-history-clear",
        ):
            _confirm_clear_quiz_history(path, key_prefix)
