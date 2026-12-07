from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"
PAGES = [
    ("polish_kings.py", "Polish Kings"),
    ("chemical_elements_table.py", "Chemical Elements Table"),
    ("united_states_of_america.py", "United States of America"),
    ("paintings_world.py", "Paintings (World)"),
    ("paintings_poland.py", "Paintings (Poland)"),
    ("dates_in_polish_history.py", "Dates in Polish History"),
    ("around_the_world_map.py", "Around the World Map"),
    ("day_in_calendar_in_polish_history.py", "Day in Calendar in Polish History"),
    ("ii_world_war.py", "II World War"),
    ("music_trivia.py", "Music Trivia"),
    ("which_book_world.py", "Which book is that? (World)"),
    ("which_book_poland.py", "Which book is that? (Poland)"),
]


@pytest.mark.parametrize(("filename", "title"), PAGES)
def test_placeholder_page(filename, title):
    app = AppTest.from_file(APP_PATH).run().switch_page(f"pages/{filename}").run()
    assert not app.exception
    assert app.title[0].value == title
    assert "placeholder" in app.info[0].value
