import pytest
from streamlit.testing.v1 import AppTest


@pytest.mark.parametrize(
    ("module", "function", "question"),
    [
        (
            "features.free_chat.ui",
            "_confirm_clear_prompt_history",
            "Are you sure you want to remove whole Flexible GPT history?",
        ),
        (
            "features.paintings_world.ui",
            "_confirm_clear_quiz_history",
            "Are you sure you want to remove whole Quiz history?",
        ),
        (
            "features.paintings_world.ui",
            "_confirm_clear_learning_history",
            "Are you sure you want to remove whole Learn history?",
        ),
    ],
)
def test_clear_history_opens_yes_no_dialog(module, function, question):
    app = AppTest.from_string(
        f"""
import streamlit as st
from {module} import {function}

if st.button("Open confirmation"):
    {function}()
"""
    ).run()
    app.button[0].click().run()

    assert not app.exception
    assert app.get("dialog")
    assert any(question in element.value for element in app.markdown)
    assert any(button.label == "Yes" for button in app.button)
    no_button = next(button for button in app.button if button.label == "No")
    no_button.click().run()
    assert not app.get("dialog")


def test_free_chat_history_entry_opens_in_dismissible_dialog():
    app = AppTest.from_string(
        """
from features.free_chat.history import PromptRecord
from features.free_chat.ui import _show_prompt_record

_show_prompt_record(
    PromptRecord(
        prompt_id="prompt-1",
        submitted_at="2026-12-09T12:00:00+00:00",
        prompt="What is a black hole?",
        response="A black hole is a region of spacetime.",
    )
)
"""
    ).run()

    assert not app.exception
    assert app.get("dialog")
    assert any("What is a black hole?" in element.value for element in app.markdown)
    assert any(
        "A black hole is a region of spacetime." in element.value
        for element in app.markdown
    )


@pytest.mark.parametrize(
    ("module", "callback", "pending_key"),
    [
        (
            "features.vabanque_engine.ui",
            "_queue_model_context_restore",
            "_MODEL_CONTEXT_RESTORE_PENDING_KEY",
        ),
        (
            "features.vabanque_engine_v2.question_generator_ui",
            "_queue_context_restore",
            "_CONTEXT_RESTORE_PENDING_KEY",
        ),
        (
            "features.vabanque_engine_v2.ui",
            "_queue_type_answer_context_restore",
            "_TYPE_ANSWER_HISTORY_RESTORE_PENDING_KEY",
        ),
    ],
)
def test_context_version_restore_updates_main_app_from_dialog(
    module,
    callback,
    pending_key,
):
    app = AppTest.from_string(
        f"""
import streamlit as st
from {module} import {callback}, {pending_key} as pending_key

if "model_context" not in st.session_state:
    st.session_state["model_context"] = "Current context"

@st.dialog("Model context version")
def show_version():
    st.button(
        "Restore this version",
        on_click={callback},
        args=("Historical context",),
    )

if st.button("Open context version"):
    show_version()

restored_context = st.session_state.pop(pending_key, None)
if restored_context is not None:
    st.session_state["model_context"] = restored_context
st.text_area("Model context", key="model_context")
"""
    ).run()
    app.button[0].click().run()
    restore_button = next(
        button for button in app.button if button.label == "Restore this version"
    )
    restore_button.click().run()

    assert not app.exception
    assert next(
        text_area
        for text_area in app.text_area
        if text_area.key == "model_context"
    ).value == "Historical context"


def test_free_chat_history_button_starts_with_prompt_and_uses_x_delete():
    app = AppTest.from_string(
        """
from features.free_chat.history import PromptHistory, PromptRecord
from features.free_chat.ui import _render_prompt_history

_render_prompt_history(
    PromptHistory(
        prompts=(
            PromptRecord(
                prompt_id="prompt-1",
                submitted_at="2026-12-09T12:00:00+00:00",
                prompt="  Summarize this painting\\n in Polish ",
                response=None,
            ),
        )
    )
)
"""
    ).run()

    history_button = next(
        button
        for button in app.button
        if button.key == "free_chat_open_prompt_prompt-1"
    )
    assert history_button.label.startswith("Summarize this painting in Polish")
    delete_button = next(
        button
        for button in app.button
        if button.key == "free_chat_delete_prompt_prompt-1"
    )
    assert delete_button.label == "x"


def test_quiz_history_entry_opens_popup_with_saved_performance():
    app = AppTest.from_string(
        """
from features.paintings_world.history import (
    QuizHistory,
    QuizItemResult,
    QuizRecord,
)
from features.paintings_world.ui import _render_quiz_history

quiz = QuizRecord(
    quiz_id="quiz-1",
    started_at="2026-12-09T12:00:00+00:00",
    painting_ids=("painting-a", "painting-b", "painting-c"),
    categories=("Renaissance",),
    painting_order=("painting-a", "painting-b", "painting-c"),
    total_available_items=3,
    results=(
        QuizItemResult(
            title_solved=True,
            artist_solved=True,
            polish_title="Title A",
            artist_name="Artist A",
        ),
        QuizItemResult(
            title_solved=True,
            artist_solved=True,
            title_had_incorrect_answer=True,
            polish_title="Title B",
            artist_name="Artist B",
        ),
        QuizItemResult(
            revealed=True,
            polish_title="Title C",
            artist_name="Artist C",
        ),
    ),
)
_render_quiz_history(QuizHistory((quiz,), "quiz-1"), "quiz-1")
"""
    ).run()
    history_button = next(
        button
        for button in app.button
        if button.key == "paintings_world_open_quiz_quiz-1"
    )
    history_button.click().run()

    assert not app.exception
    assert app.get("dialog")
    assert any("Renaissance" in caption.value for caption in app.caption)
    assert any(
        "Available paintings in the selected quiz: 3" in element.value
        for element in app.markdown
    )
    assert any(
        "Knew on the first attempt: 1" in element.value
        for element in app.markdown
    )
    assert any("Authors: Artist A" in caption.value for caption in app.caption)
    assert any("Items revealed: 1" in element.value for element in app.markdown)
    assert any(
        "Did not know at all before reveal: 1" in element.value
        for element in app.markdown
    )
    assert any(
        "Initially missed, eventually identified: 1" in element.value
        for element in app.markdown
    )


def test_quiz_shows_item_progress_above_title():
    app = AppTest.from_string(
        """
from features.paintings_world.data import Painting
from features.paintings_world.ui import _render_guessing

_render_guessing(
    Painting(
        painting_id="painting-a",
        polish_title="Polish title",
        english_title="English title",
        artist="Artist",
        category="Renaissance",
        details=(),
    ),
    "test-quiz-item",
    "quiz-1",
    1,
    4,
)
"""
    ).run()

    assert not app.exception
    assert any(caption.value == "2/4 paintings" for caption in app.caption)
