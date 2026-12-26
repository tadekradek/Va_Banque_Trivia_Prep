from pathlib import Path
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from features.paintings_world import ui as paintings_world_ui


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
PAGES = [
    ("polish_kings.py", "Polish Kings"),
    ("united_states_of_america.py", "United States of America"),
    ("paintings_poland.py", "Paintings (Poland)"),
    ("dates_in_polish_history.py", "Dates in Polish History"),
    ("day_in_calendar_in_polish_history.py", "Day in Calendar in Polish History"),
    ("ii_world_war.py", "II World War"),
    ("which_book_world.py", "Which book is that? (World)"),
    ("which_book_poland.py", "Which book is that? (Poland)"),
    ("greek_mythology.py", "Greek Mythology"),
    ("opera.py", "Opera"),
    ("classical_music.py", "Classical Music"),
]


@pytest.mark.parametrize(("filename", "title"), PAGES)
def test_placeholder_page(filename, title):
    app = AppTest.from_file(APP_PATH).run().switch_page(f"pages/{filename}").run()
    assert not app.exception
    assert app.title[0].value == title
    assert "placeholder" in app.info[0].value


def test_paintings_world_page_loads():
    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/paintings_world.py")
        .run()
    )
    assert not app.exception
    assert app.title[0].value == "Paintings (World)"
    assert [tab.label for tab in app.tabs] == [
        "Quiz",
        "Learn",
        "Upload database",
        "Browse database",
    ]
    assert [expander.label for expander in app.sidebar.expander] == [
        "Painting quiz history"
    ]

    app.session_state["paintings_world_tabs"] = "Learn"
    app.run()
    assert not app.exception
    assert [expander.label for expander in app.sidebar.expander] == [
        "Learn browsing history"
    ]
    assert [selectbox.label for selectbox in app.selectbox] == ["Category"]
    assert any(button.label == "Start" for button in app.button)

    app.session_state["paintings_world_tabs"] = "Upload database"
    app.run()
    assert not app.exception
    assert any(
        text_input.label == "Polish title *"
        for text_input in app.text_input
    )
    assert any(button.label == "Upload painting" for button in app.button)
    assert not any(button.label == "Restart upload" for button in app.button)
    next(
        text_input
        for text_input in app.text_input
        if text_input.label == "Polish title *"
    ).set_value("Draft painting")
    app.run()
    assert app.session_state["paintings_world_upload_image_widget_generation"] == 0
    assert any(button.label == "Restart upload" for button in app.button)
    next(
        button for button in app.button if button.label == "Restart upload"
    ).click().run()
    assert not app.exception
    assert next(
        text_input
        for text_input in app.text_input
        if text_input.label == "Polish title *"
    ).value == ""
    assert app.session_state["paintings_world_upload_image_widget_generation"] == 1
    assert not any(button.label == "Restart upload" for button in app.button)

    app.session_state["paintings_world_tabs"] = "Browse database"
    app.run()
    assert not app.exception
    assert any(
        text_input.label == "Filter Polish Title"
        for text_input in app.text_input
    )
    assert any(
        text_input.label == "Filter Year"
        for text_input in app.text_input
    )
    assert [multiselect.label for multiselect in app.multiselect] == [
        "Filter Artist",
        "Filter Main Group",
    ]
    assert not any(button.label == "x" for button in app.button)
    assert any(
        "Apply at least one filter above" in info.value
        for info in app.info
    )

    next(
        text_input
        for text_input in app.text_input
        if text_input.label == "Filter Polish Title"
    ).set_value("Bachus i Ariadna")
    app.run()
    assert not app.exception
    clear_filter_button = next(
        button for button in app.button if button.label == "Clear filtering"
    )
    clear_filter_button.click().run()
    assert not app.exception
    assert next(
        text_input
        for text_input in app.text_input
        if text_input.label == "Filter Polish Title"
    ).value == ""
    assert not any(button.label == "x" for button in app.button)

    next(
        text_input
        for text_input in app.text_input
        if text_input.label == "Filter Polish Title"
    ).set_value("Bachus i Ariadna")
    app.run()
    assert not app.exception
    assert any(
        button.label == "x"
        for button in app.button
    )
    painting_button = next(
        button
        for button in app.button
        if button.label not in ("x", "Clear filtering", "Upload painting")
    )
    painting_title = painting_button.label
    painting_button.click().run()
    assert not app.exception
    assert app.get("dialog")
    assert any(
        text_input.value == painting_title and text_input.disabled
        for text_input in app.text_input
    )
    assert any(
        text_input.label == "Artist" and text_input.disabled
        for text_input in app.text_input
    )
    assert any(
        "paintings-world-image-frame-centered" in markdown.value
        for markdown in app.markdown
    )


def test_around_the_world_map_defaults_to_guess_country():
    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/around_the_world_map.py")
        .run()
    )

    assert not app.exception
    assert app.title[0].value == "Around the World Map"
    assert app.session_state["maps_tab_selection"] == "Guess Country"
    assert [radio.label for radio in app.radio] == [
        "Around the World Map Tabs"
    ]
    assert app.subheader[0].value == "Guess Country"
    assert app.selectbox[0].value == "Europe"
    assert app.button[0].label == "Start quiz"
    assert any("full-screen map" in caption.value for caption in app.caption)

    app.session_state["maps_tab_selection"] = "Guess Capitals"
    app.run()

    assert not app.exception
    assert any(
        info.value == "This game mode is coming soon."
        for info in app.info
    )


def test_successful_upload_resets_form_and_shows_toast(monkeypatch):
    monkeypatch.setattr(
        paintings_world_ui,
        "add_painting",
        lambda *_args, **_kwargs: SimpleNamespace(painting_id="42"),
    )
    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/paintings_world.py")
        .run()
    )
    app.session_state["paintings_world_tabs"] = "Upload database"
    app.run()

    for label, value in (
        ("Polish title *", "Test Polish title"),
        ("English title *", "Test English title"),
        ("Artist *", "Test artist"),
        ("Style / category *", "Test category"),
        ("Style / subcategory (optional)", "Test subcategory"),
        ("Year painted *", "1900"),
    ):
        next(text_input for text_input in app.text_input if text_input.label == label).set_value(
            value
        )
    app.run()
    next(
        button for button in app.button if button.label == "Upload painting"
    ).click().run()

    assert not app.exception
    assert all(
        text_input.value == ""
        for text_input in app.text_input
        if text_input.label in {
            "Polish title *",
            "English title *",
            "Artist *",
            "Style / category *",
            "Style / subcategory (optional)",
            "Year painted *",
        }
    )
    assert app.session_state["paintings_world_upload_image_widget_generation"] == 1
    assert not any(button.label == "Restart upload" for button in app.button)


def test_free_chat_page_loads_with_blank_context_and_instructions():
    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/free_chat.py")
        .run()
    )

    assert not app.exception
    assert app.title[0].value == "Flexible GPT"
    assert any(
        chat_input.placeholder == "Send a message"
        for chat_input in app.chat_input
    )
    assert [selectbox.label for selectbox in app.selectbox] == [
        "Model",
        "Prompt cache options",
        "Reasoning effort",
        "Text verbosity",
    ]
    assert app.selectbox[0].value == "gpt-6-luna"
    assert app.selectbox[1].value == "explicit"
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.label == "Maximum output tokens"
    ).value == 1200
    assert app.session_state["free_chat_instructions"] == ""
    assert app.session_state["free_chat_model_context"] == ""
    next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == "free_chat_prompt_cache_mode"
    ).set_value("implicit").run()
    assert app.session_state["free_chat_kept_prompt_cache_mode"] == "implicit"
    next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == "free_chat_model"
    ).set_value("gpt-5.5").run()
    assert not any(
        selectbox.label == "Prompt cache options"
        for selectbox in app.selectbox
    )
    next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == "free_chat_model"
    ).set_value("gpt-6-luna").run()
    assert next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.label == "Prompt cache options"
    ).value == "implicit"
    assert any(
        expander.label == "Free Chat prompt history"
        for expander in app.sidebar.expander
    )
