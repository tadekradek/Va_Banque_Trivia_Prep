import sqlite3
from pathlib import Path

from streamlit.testing.v1 import AppTest

from features.vabanque_engine_v2 import question_generator_ui
from features.vabanque_engine.question_flow import GeneratedQuestion
from features.vabanque_engine.saved_categories import (
    load_saved_categories,
    save_category,
)
from features.vabanque_engine_v2.category_similarity import (
    SIMILARITY_THRESHOLD,
    find_similar_categories,
    forbidden_answers_from_matches,
)


def _questions(prefix: str) -> tuple[GeneratedQuestion, ...]:
    return tuple(
        GeneratedQuestion(f"Clue {number}", f"{prefix} answer {number}")
        for number in range(1, 6)
    )


def _save_category(
    category: str,
    level_1_hierarchy: str,
    prefix: str,
    database_path: Path,
    csv_path: Path,
) -> None:
    save_category(
        category,
        level_1_hierarchy,
        _questions(prefix),
        database_path=database_path,
        csv_path=csv_path,
    )


def test_similar_categories_use_saved_answers_and_order_by_similarity(
    tmp_path,
):
    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"
    _save_category(
        "Polska > Ustrój Polski > Urzędy",
        "Polska",
        "old",
        database_path,
        csv_path,
    )
    _save_category(
        "Polska > Ustrój Polski > Urzędy",
        "Polska",
        "new",
        database_path,
        csv_path,
    )
    _save_category(
        "Polska > Urzędy administracyjne",
        "Polska",
        "related",
        database_path,
        csv_path,
    )
    _save_category(
        "Sport > Rugby",
        "Sport",
        "unrelated",
        database_path,
        csv_path,
    )

    matches = find_similar_categories(
        "Polska > Ustrój Polski > Urzędy",
        database_path=database_path,
    )

    assert SIMILARITY_THRESHOLD == 0.6
    assert [match.category_path for match in matches] == [
        "Polska > Urzędy",
        "Polska > Urzędy administracyjne",
    ]
    assert matches[0].similarity == 1.0
    assert matches[0].similarity > matches[1].similarity >= 0.6
    assert matches[0].answers == (
        "new answer 5",
        "new answer 4",
        "new answer 3",
        "new answer 2",
        "new answer 1",
        "old answer 5",
        "old answer 4",
        "old answer 3",
        "old answer 2",
        "old answer 1",
    )
    assert forbidden_answers_from_matches(matches) == (
        *matches[0].answers,
        *matches[1].answers,
    )


def test_similar_categories_returns_empty_for_unrelated_category(tmp_path):
    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"
    _save_category(
        "Sport > Rugby",
        "Sport",
        "sport",
        database_path,
        csv_path,
    )

    assert find_similar_categories(
        "Literatura > Sonety",
        database_path=database_path,
    ) == ()


def test_exact_leaf_category_matches_legacy_path_name_and_ui(
    monkeypatch,
    tmp_path,
):
    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"
    _save_category(
        "Nauki przyrodnicze > Biologia",
        "Nauki przyrodnicze",
        "biology",
        database_path,
        csv_path,
    )
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "UPDATE saved_categories SET category = ?",
            ("Nauki przyrodnicze > Biologia",),
        )
    assert load_saved_categories(database_path)[0].category == "Biologia"

    original_find = question_generator_ui.find_similar_categories
    monkeypatch.setattr(
        question_generator_ui,
        "find_similar_categories",
        lambda category_path: original_find(
            category_path,
            database_path=database_path,
        ),
    )
    app = AppTest.from_string(
        """
from features.vabanque_engine_v2.question_generator_ui import (
    render_forbidden_answer_step,
    set_similarity_category_path,
)

set_similarity_category_path("Nauki przyrodnicze > Biologia")
render_forbidden_answer_step()
"""
    ).run()

    assert not app.exception
    assert any(
        expander.label == "Dodaj Zakazane Pytania"
        for expander in app.expander
    )
    next(
        button
        for button in app.button
        if button.label == "Porównaj kategorię z istniejącą bazą danych"
    ).click().run()

    matches = app.session_state[
        question_generator_ui._SIMILAR_CATEGORIES_KEY
    ]
    assert len(matches) == 1
    assert matches[0].category_path == "Nauki przyrodnicze > Biologia"
    assert matches[0].similarity == 1.0
    assert matches[0].answers == tuple(
        f"biology answer {number}"
        for number in range(5, 0, -1)
    )
