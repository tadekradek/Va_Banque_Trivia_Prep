from pathlib import Path

from streamlit.testing.v1 import AppTest

from features.chemical_elements.data import (
    WORKBOOK_PATH,
    ensure_database,
    get_connected_elements,
    get_element_by_atomic_number,
    get_element_connections,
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
    assert len(
        [
            button
            for button in app.button
            if (button.key or "").startswith("chemical_family_filter_")
        ]
    ) == 10

    oxygen_button = next(
        button
        for button in app.button
        if button.key == "chemical_elements_element_8"
    )
    oxygen_button.click().run()

    assert not app.exception
    assert app.session_state["chemical_elements_selected_atomic_number"] == 8
    assert app.get("dialog")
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


def test_family_filters_can_be_reset_with_clear_button():
    app = AppTest.from_file(APP_PATH).run()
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
    assert all(
        button.key != "chemical_family_filters_reset" for button in app.button
    )


def test_display_settings_allow_independent_larger_dimensions():
    app = AppTest.from_file(APP_PATH).run()
    sliders = {slider.key: slider for slider in app.slider}

    sliders["chemical_elements_button_height"].set_value(300)
    sliders["chemical_elements_button_width"].set_value(400)
    sliders["chemical_elements_family_scale"].set_value(2.0)
    app.run()

    assert not app.exception
    assert app.session_state["chemical_elements_button_height"] == 300
    assert app.session_state["chemical_elements_button_width"] == 400
    assert app.session_state["chemical_elements_family_scale"] == 2.0
    assert "chemical_elements_sidebar_width" not in sliders
