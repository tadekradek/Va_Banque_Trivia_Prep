import sqlite3
from pathlib import Path

from streamlit.testing.v1 import AppTest

from features.chemical_elements.data import (
    CHEMICAL_INVENTORY_DATABASE_PATH,
    WORKBOOK_PATH,
    ensure_database,
    get_connected_elements,
    get_element_by_atomic_number,
    get_element_connections,
    get_element_inventory_properties,
    get_element_wikipedia_url,
    get_elements,
)


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_imported_database_preserves_element_relationships(tmp_path):
    database_path = tmp_path / "chemical-elements.sqlite3"
    ensure_database(WORKBOOK_PATH, database_path)

    elements = get_elements(database_path)
    hydrogen = get_element_by_atomic_number(1, database_path)
    oxygen_connections = get_element_connections(8, database_path)
    oxygen_related = get_connected_elements(8, database_path)

    assert len(elements) == 118
    assert hydrogen is not None
    assert hydrogen["symbol"] == "H"
    assert len(oxygen_connections["applications"]) > 0
    assert any(
        compound["wzor"] == "H\u2082O"
        for compound in oxygen_connections["compounds"]
    )
    assert any(element["symbol"] == "H" for element in oxygen_related)


def test_wikipedia_links_cover_all_elements():
    elements = get_elements()
    wikipedia_urls = tuple(
        get_element_wikipedia_url(int(element["Z"]))
        for element in elements
    )

    assert len(wikipedia_urls) == 118
    assert len(set(wikipedia_urls)) == 118
    assert wikipedia_urls[0] == "https://en.wikipedia.org/wiki/Hydrogen"
    assert wikipedia_urls[-1] == "https://en.wikipedia.org/wiki/Oganesson"


def test_chemical_inventory_adds_all_properties_from_column_d():
    elements = {
        int(element["Z"]): element
        for element in get_elements()
    }
    with sqlite3.connect(CHEMICAL_INVENTORY_DATABASE_PATH) as connection:
        headers = tuple(
            row[1] for row in connection.execute('PRAGMA table_info("records")')
        )
        property_columns = headers[3:]
        rows = tuple(
            dict(zip(headers, values))
            for values in connection.execute('SELECT * FROM "records"')
        )

    assert len(rows) == 118
    for row in rows:
        atomic_number = int(row["Liczba atomowa"])
        element = elements[atomic_number]
        assert row["Symbol"] == element["symbol"]
        properties = get_element_inventory_properties(atomic_number)
        assert tuple(label for label, _ in properties) == property_columns
        assert properties[0][1] == row[property_columns[0]].strip()
        assert properties[-1][1] == row[property_columns[-1]].strip()


def test_overview_values_normalize_missing_and_hide_right_side_unknowns():
    from features.chemical_elements.ui import _format_overview_value

    assert _format_overview_value(
        "brak danych",
        hide_polish_unknowns=True,
    ) is None
    assert _format_overview_value(
        " Nieznany ",
        hide_polish_unknowns=True,
    ) is None
    assert _format_overview_value("Not recorded") == "n/a"
    assert _format_overview_value(None) == "n/a"
    assert _format_overview_value(" Not recorded ", hide_polish_unknowns=True) == "n/a"
    assert _format_overview_value("brak danych") == "brak danych"
    assert _format_overview_value("36") == "36"


def test_chemical_elements_quiz_entry_uses_main_page_selection(monkeypatch):
    from features.chemical_elements import quiz_history

    empty_history = quiz_history.QuizHistory(quizzes=(), active_quiz_id=None)
    monkeypatch.setattr(
        quiz_history,
        "load_quiz_history",
        lambda: empty_history,
    )
    monkeypatch.setattr(
        quiz_history,
        "forfeit_active_quiz",
        lambda: empty_history,
    )

    app = AppTest.from_file(APP_PATH).run()

    assert not app.exception
    assert app.session_state["chemical_elements_tab_selection"] == "Learn & Study"
    assert len(
        [
            button
            for button in app.button
            if (button.key or "").startswith("chemical_elements_element_")
        ]
    ) == 118

    app.session_state["chemical_elements_tab_selection"] = "Quiz"
    app.run()

    assert not app.exception
    category_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical-quiz-initial-category-")
    ]
    assert len(category_buttons) == 3
    assert not any(
        (button.key or "").startswith("chemical-quiz-button-")
        for button in app.button
    )
    assert not any(
        number_input.label == "Number of questions"
        for number_input in app.number_input
    )

    category_buttons[0].click().run()

    assert not app.exception
    assert any(
        number_input.label == "Number of questions"
        and number_input.value == 20
        for number_input in app.number_input
    )


def test_chemical_elements_table_is_default_and_clickable(monkeypatch):
    from features.chemical_elements import ui

    original_get_element_connections = ui.get_element_connections
    connection_calls = 0

    def track_connection_lookup(atomic_number):
        nonlocal connection_calls
        connection_calls += 1
        return original_get_element_connections(atomic_number)

    monkeypatch.setattr(ui, "get_element_connections", track_connection_lookup)
    app = AppTest.from_file(APP_PATH).run()

    assert not app.exception
    assert all(title.value != "Chemical Elements Table" for title in app.title)
    assert all(
        caption.value
        != "Select an element to explore its properties and connections."
        for caption in app.caption
    )
    element_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    ]
    assert len(element_buttons) == 118
    assert all(not button.disabled for button in element_buttons)
    assert len(
        [
            button
            for button in app.button
            if (button.key or "").startswith("chemical_family_filter_")
        ]
    ) == 10
    assert {
        button.label
        for button in app.button
        if (button.key or "").startswith("chemical_family_filter_")
    } == {
        "Metale alkaliczne",
        "Metale ziem alkalicznych",
        "Metale przejściowe",
        "Metale bloku p",
        "Półmetale",
        "Pozostałe niemetale",
        "Halogeny",
        "Gazy szlachetne",
        "Lantanowce",
        "Aktynowce",
    }

    oxygen_button = next(
        button
        for button in app.button
        if button.key == "chemical_elements_element_8"
    )
    oxygen_button.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_atomic_number"] == 8
    assert app.get("dialog")
    assert app.get("dialog")[0].proto.dialog.title.endswith(
        " - [Wikipedia link](https://en.wikipedia.org/wiki/Oxygen)"
    )
    overview_markdown = "\n".join(item.value for item in app.markdown)
    summary_markup = next(
        item.value
        for item in app.markdown
        if '<div class="chemical-element-summary-card"' in item.value
    )
    assert "konfiguracja elektronowa" in overview_markdown
    assert 'style="width:100%;height:760px;' in summary_markup
    assert "Reaktywność - silny utleniacz" in summary_markup
    assert summary_markup.count('class="chemical-element-hazard-icon') == 2
    assert 'class="chemical-overview-label">Atomic Number' not in overview_markdown
    assert 'class="chemical-overview-label">Atomic Mass' not in overview_markdown
    assert (
        'class="chemical-overview-label">konfiguracja elektronowa pełna'
        not in overview_markdown
    )
    assert app.dataframe
    assert all(frame.proto.row_height == 44 for frame in app.dataframe)

    quartz_image_button = next(
        button
        for button in app.button
        if button.key == "chemical_mineral_image_7"
    )
    calls_before_image_click = connection_calls
    quartz_image_button.click().run()

    assert not app.exception
    assert connection_calls == calls_before_image_click + 1
    assert app.session_state[
        "chemical_elements_selected_mineral_image_id"
    ] == 7
    assert (
        app.session_state["chemical_elements_selected_mineral_image_name"]
        == "kwarc - kryształ górski"
    )
    assert app.session_state["chemical_elements_active_element_tab"] == "Minerals"
    assert len(app.get("dialog")) == 1
    assert app.get("dialog")[0].proto.dialog.title == "kwarc - kryształ górski"

    app.session_state["chemical_elements_selected_mineral_image_id"] = None
    app.run()

    assert not app.exception
    assert app.session_state["chemical_elements_active_element_dialog"] == 8
    assert app.session_state["chemical_elements_active_element_tab"] == "Minerals"
    assert len(app.get("dialog")) == 1


def test_element_summary_formats_isotopes_in_ascending_superscripts():
    app = AppTest.from_file(APP_PATH).run()
    carbon_button = next(
        button
        for button in app.button
        if button.key == "chemical_elements_element_6"
    )
    carbon_button.click().run()

    summary_markup = next(
        item.value
        for item in app.markdown
        if '<div class="chemical-element-summary-card"' in item.value
    )

    assert not app.exception
    assert "¹²C, ¹⁴C" in summary_markup


def test_family_filters_toggle_multiple_families():
    app = AppTest.from_file(APP_PATH).run()

    alkali_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_alkali-metal"
    )
    alkali_filter.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == (
        "metal alkaliczny",
    )
    element_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    ]
    assert all(
        not button.disabled for button in element_buttons
    )
    assert len(element_buttons) == len(get_elements())
    family_styles = "\n".join(item.value for item in app.markdown)
    assert "background-color: #e5e7eb" in family_styles
    assert (
        '[class*="st-key-chemical-element-alkali-metal-"] button'
        in family_styles
    )
    assert (
        '[class*="st-key-chemical-element-noble-gas-"] button'
        not in family_styles
    )

    noble_gas_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_noble-gas"
    )
    noble_gas_filter.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == (
        "metal alkaliczny",
        "gaz szlachetny",
    )
    element_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    ]
    assert len(element_buttons) == len(get_elements())
    assert all(not button.disabled for button in element_buttons)

    alkali_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_alkali-metal"
    )
    alkali_filter.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == (
        "gaz szlachetny",
    )

    noble_gas_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_noble-gas"
    )
    noble_gas_filter.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == ()
    assert all(
        not button.disabled
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    )


def test_family_selection_keeps_the_single_full_table_visible():
    app = AppTest.from_file(APP_PATH).run()
    lanthanide_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_lanthanide"
    )
    lanthanide_filter.click().run()

    element_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    ]
    assert len(element_buttons) == len(get_elements())
    assert all(not button.disabled for button in element_buttons)
    assert not any(
        (button.key or "").endswith("-overlay") for button in element_buttons
    )

    actinide_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_actinide"
    )
    actinide_filter.click().run()

    element_buttons = [
        button
        for button in app.button
        if (button.key or "").startswith("chemical_elements_element_")
    ]
    assert len(element_buttons) == len(get_elements())
    assert all(not button.disabled for button in element_buttons)


def test_elements_remain_clickable_when_a_family_is_selected():
    app = AppTest.from_file(APP_PATH).run()
    noble_gas_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_noble-gas"
    )
    noble_gas_filter.click().run()

    original_button = next(
        button
        for button in app.button
        if button.key == "chemical_elements_element_10"
    )
    assert not original_button.disabled
    original_button.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_atomic_number"] == 10
    assert app.get("dialog")


def test_family_filters_can_be_reset_with_clear_button():
    app = AppTest.from_file(APP_PATH).run()
    clear_button = next(
        button
        for button in app.button
        if button.key == "chemical_family_filters_reset"
    )
    clear_button.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == ()
    assert any(
        button.key == "chemical_family_filters_reset" for button in app.button
    )
    family_button_positions = [
        index
        for index, button in enumerate(app.button)
        if (button.key or "").startswith("chemical_family_filter_")
    ]
    clear_button_position = next(
        index
        for index, button in enumerate(app.button)
        if button.key == "chemical_family_filters_reset"
    )
    assert clear_button_position > max(family_button_positions)

    alkali_filter = next(
        button
        for button in app.button
        if button.key == "chemical_family_filter_alkali-metal"
    )
    alkali_filter.click().run()

    clear_button = next(
        button
        for button in app.button
        if button.key == "chemical_family_filters_reset"
    )
    clear_button.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_families"] == ()
    assert any(
        button.key == "chemical_family_filters_reset" for button in app.button
    )


def test_display_settings_include_size_and_scale_controls():
    app = AppTest.from_file(APP_PATH).run()
    sliders = {slider.key: slider for slider in app.slider}

    assert sliders["chemical_elements_button_height"].value == 104
    assert sliders["chemical_elements_button_width"].value == 82
    assert sliders["chemical_elements_symbol_font_size"].value == 38
    assert sliders["chemical_elements_table_scale"].value == 100
    assert set(sliders) == {
        "chemical_elements_button_height",
        "chemical_elements_button_width",
        "chemical_elements_symbol_font_size",
        "chemical_elements_table_scale",
    }
    sliders["chemical_elements_button_height"].set_value(300)
    sliders["chemical_elements_button_width"].set_value(400)
    app.run()

    assert not app.exception
    assert app.session_state["chemical_elements_button_height"] == 300
    assert app.session_state["chemical_elements_button_width"] == 400
    assert "chemical_elements_sidebar_width" not in sliders


def test_display_settings_are_available_in_both_quiz_tabs(monkeypatch):
    from features.chemical_elements import quiz_history

    empty_history = quiz_history.QuizHistory(quizzes=(), active_quiz_id=None)
    monkeypatch.setattr(
        quiz_history,
        "load_quiz_history",
        lambda *_args, **_kwargs: empty_history,
    )
    monkeypatch.setattr(
        quiz_history,
        "forfeit_active_quiz",
        lambda *_args, **_kwargs: empty_history,
    )

    app = AppTest.from_file(APP_PATH).run()
    expected_slider_keys = {
        "chemical_elements_button_height",
        "chemical_elements_button_width",
        "chemical_elements_symbol_font_size",
        "chemical_elements_table_scale",
    }

    for tab in ("Guess the element", "Identify the element"):
        app.session_state["chemical_elements_tab_selection"] = tab
        app.run()

        assert not app.exception
        assert {slider.key for slider in app.slider} == expected_slider_keys
