from __future__ import annotations

import csv
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest
from openpyxl import Workbook
from streamlit.testing.v1 import AppTest

from features.free_chat import ui as free_chat_ui
from features.vabanque_engine.context_history import (
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine import ui
from features.vabanque_engine.data import (
    Domain,
    QuestionType,
    default_question_type_weights,
    load_answer_types_by_category,
    load_domains,
    load_question_types,
)
from features.vabanque_engine.generation import (
    generate_categories,
    rebalance_weights,
)
from shared.tabular_database import import_csv, import_workbook


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_load_question_types_uses_effective_weight_percentages(tmp_path):
    source_path = tmp_path / "question_types.csv"
    database_path = tmp_path / "question_types.sqlite3"
    with source_path.open("w", encoding="utf-8", newline="") as source_file:
        writer = csv.writer(source_file)
        writer.writerow(
            (
                "type_id",
                "family_id",
                "type_name",
                "family_weight_pct",
                "effective_weight_pct",
                "mechanism_description",
            )
        )
        writer.writerow(("A01", "A", "Fact", 60, 40, "Direct fact question"))
        writer.writerow(("A02", "A", "Definition", 60, 20, "Define a term"))
        writer.writerow(("B01", "B", "Context", 40, 40, "Use context"))

    import_csv(
        source_path,
        database_path,
        indexes=("type_id", "family_id"),
    )

    question_types = load_question_types(database_path)

    assert default_question_type_weights(question_types) == {
        "A01": 0.4,
        "A02": 0.2,
        "B01": 0.4,
    }


def test_load_domains_preserves_parent_relationships(tmp_path):
    source_path = tmp_path / "domains.csv"
    database_path = tmp_path / "domains.sqlite3"
    with source_path.open("w", encoding="utf-8", newline="") as source_file:
        writer = csv.writer(source_file)
        writer.writerow(
            (
                "domain_id",
                "parent_domain_id",
                "domain_name",
                "domain_path",
                "hierarchy_level",
            )
        )
        writer.writerow(("ROOT", "", "Root", "Root", 1))
        writer.writerow(("CHILD", "ROOT", "Child", "Root > Child", 2))
        writer.writerow(("LEAF", "CHILD", "Leaf", "Root > Child > Leaf", 3))

    import_csv(
        source_path,
        database_path,
        indexes=("domain_id", "parent_domain_id"),
    )

    domains = load_domains(database_path)

    assert [(domain.domain_id, domain.parent_domain_id) for domain in domains] == [
        ("ROOT", None),
        ("CHILD", "ROOT"),
        ("LEAF", "CHILD"),
    ]


@pytest.mark.parametrize(
    ("new_weight", "expected"),
    (
        (0.5, {"SCI": 0.5, "HIST": 0.25, "GEO": 0.25}),
        (0.3, {"SCI": 0.3, "HIST": 0.35, "GEO": 0.35}),
    ),
)
def test_rebalance_weights_distributes_change_equally(new_weight, expected):
    result = rebalance_weights(
        {"SCI": 0.4, "HIST": 0.3, "GEO": 0.3},
        "SCI",
        new_weight,
    )

    assert result == pytest.approx(expected)
    assert sum(result.values()) == pytest.approx(1.0)


def test_rebalance_weights_redistributes_around_zero_bound():
    result = rebalance_weights(
        {"SCI": 0.2, "HIST": 0.1, "GEO": 0.7},
        "SCI",
        0.5,
    )

    assert result == pytest.approx({"SCI": 0.5, "HIST": 0.0, "GEO": 0.5})


def test_generate_categories_draws_unique_roots_and_descends_by_probability():
    domains = (
        Domain("A", None, "A", "A", 1),
        Domain("A2", "A", "A2", "A > A2", 2),
        Domain("A3", "A2", "A3", "A > A2 > A3", 3),
        Domain("B", None, "B", "B", 1),
        Domain("B2", "B", "B2", "B > B2", 2),
    )

    result = generate_categories(
        domains,
        {"A": 0.5, "B": 0.5},
        {"A": 1.0, "B": 1.0},
        {"A": 1.0, "B": 1.0},
        2,
        rng=Random(10),
    )

    assert {category.level1.domain_id for category in result} == {"A", "B"}
    by_root = {category.level1.domain_id: category for category in result}
    assert by_root["A"].path == domains[:3]
    assert by_root["B"].path == domains[3:5]


def test_load_answer_types_by_category_reads_nonempty_cells(tmp_path):
    source_path = tmp_path / "type_of_question.xlsx"
    database_path = tmp_path / "type_of_question.sqlite3"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(
        ("ID", "Grupa", "Kategoria", "Typ_01", "Typ_02", "Typ_03")
    )
    worksheet.append(
        (1, "Sztuki", "Style i kierunki", "Nazwa stylu", None, "Muzeum")
    )
    workbook.save(source_path)

    import_workbook(source_path, database_path)

    assert load_answer_types_by_category(database_path) == {
        "Style i kierunki": ("Nazwa stylu", "Muzeum"),
    }


def test_answer_type_options_use_category_and_hierarchy():
    domains = (
        Domain("ART", None, "Sztuka", "Sztuka", 1),
        Domain("STYLE", "ART", "Style i kierunki", "Sztuka > Style", 2),
        Domain("BAUHAUS", "STYLE", "Bauhaus", "Sztuka > Style > Bauhaus", 3),
        Domain("DESIGN", "ART", "Design i moda", "Sztuka > Design", 2),
    )
    answer_types_by_category = {
        "Style i kierunki": ("Nazwa stylu", "Muzeum"),
        "Design i moda": ("Ubranie", "Projektantka"),
    }

    assert ui._answer_type_options_for_category(
        ("Style i kierunki", "Sztuka"),
        domains,
        answer_types_by_category,
    ) == ("Nazwa stylu", "Muzeum")
    assert ui._answer_type_options_for_category(
        ("Bauhaus", "Sztuka"),
        domains,
        answer_types_by_category,
    ) == ("Nazwa stylu", "Muzeum")
    assert ui._answer_type_options_for_category(
        ("Sztuka", "Sztuka"),
        domains,
        answer_types_by_category,
    ) == ("Nazwa stylu", "Muzeum", "Ubranie", "Projektantka")


def test_answer_types_are_drawn_with_replacement():
    available_types = (
        "Modelka",
        "Projektantka",
        "Miasto",
        "Muzeum",
        "Ubranie",
    )
    answer_types = ui._select_answer_types(
        available_types,
        rng=Random(2),
    )

    assert len(answer_types) == 5
    assert set(answer_types) <= set(available_types)
    assert len(set(answer_types)) < len(answer_types)


def test_answer_types_are_unrestricted_without_available_types():
    assert ui._select_answer_types((), rng=Random(2)) == (
        "dowolny typ odpowiedzi",
    ) * 5


def test_vabanque_engine_page_generates_categories(monkeypatch, tmp_path):
    domains = (
        Domain("A", None, "Category A", "Category A", 1),
        Domain("A2", "A", "Subcategory A", "Category A > Subcategory A", 2),
        Domain("A3", "A2", "Topic A", "Category A > Subcategory A > Topic A", 3),
        Domain("B", None, "Category B", "Category B", 1),
        Domain("B2", "B", "Subcategory B", "Category B > Subcategory B", 2),
    )
    monkeypatch.setattr(ui, "load_domains", lambda: domains)
    question_types = (
        QuestionType("A01", "A", "Fact", 60, 40, "Direct fact question"),
        QuestionType("A02", "A", "Definition", 60, 20, "Define a term"),
        QuestionType("B01", "B", "Context", 40, 40, "Use context"),
    )
    monkeypatch.setattr(
        ui,
        "load_question_types",
        lambda: question_types,
    )
    monkeypatch.setattr(ui, "load_answer_types_by_category", lambda: {})
    model_outputs = iter(
        (
            '{"clue":"Bot 2 clue","answer":"Bot 2 answer"}',
            '{"clue":"Bot 3 clue","answer":"Bot 3 answer"}',
        )
    )

    def fake_create_response(**_kwargs):
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text=next(model_outputs),
            usage=SimpleNamespace(
                input_tokens=1,
                output_tokens=1,
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(
        free_chat_ui,
        "load_dotenv",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        free_chat_ui,
        "record_prompt",
        lambda *_args: SimpleNamespace(prompt_id="test"),
    )
    monkeypatch.setattr(
        free_chat_ui,
        "save_prompt_response",
        lambda *_args: None,
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    context_history_path = tmp_path / "model-context-versions.json"
    monkeypatch.setattr(
        ui,
        "add_model_context_version",
        lambda content: add_model_context_version(
            content,
            context_history_path,
        ),
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/vabanque_engine.py")
        .run()
    )
    assert not app.exception
    assert app.title[0].value == "Vabanque Engine"
    assert [
        subheader.value
        for subheader in app.subheader
        if subheader.value.startswith("Question ")
    ] == [f"Question {number}/5" for number in range(1, 6)]
    assert len(
        [
            text_area
            for text_area in app.text_area
            if text_area.key.endswith("_input_draft")
        ]
    ) == 5
    assert all(
        "Typ Odpowiedzi: {{type_of_answer}}" in text_area.value
        for text_area in app.text_area
        if text_area.key.endswith("_input_draft")
    )
    assert sum(
        selectbox.label == "OpenAI model" for selectbox in app.selectbox
    ) == 1
    assert sum(
        number_input.label == "Maximum output tokens"
        for number_input in app.number_input
    ) == 1
    sidebar_expander_labels = [
        expander.label for expander in app.sidebar.expander
    ]
    question_five_history_index = sidebar_expander_labels.index(
        "Question 5/5 prompt history"
    )
    assert sidebar_expander_labels[question_five_history_index + 1] == (
        "Model Context versions"
    )
    next(
        button for button in app.button if button.label == "▼ Model context"
    ).click().run()
    assert any(
        button.label == "Update model Context" for button in app.button
    )
    context_key = "vabanque_question_generation_gpt_model_context"
    original_context = app.session_state[context_key]
    next(
        text_area for text_area in app.text_area
        if text_area.key == context_key
    ).set_value("Updated context for UI test")
    app.run()
    next(
        button for button in app.button
        if button.label == "Update model Context"
    ).click().run()
    assert app.session_state[
        "vabanque_question_generation_gpt_model_context_value"
    ] == "Updated context for UI test"
    assert load_model_context_history(context_history_path).versions[-1].content == (
        "Updated context for UI test"
    )
    next(
        text_area for text_area in app.text_area
        if text_area.key == context_key
    ).set_value(original_context)
    app.run()
    next(
        button for button in app.button
        if button.label == "Update model Context"
    ).click().run()
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.label == "Number of categories"
    ).value == 1
    category_count = next(
        number_input
        for number_input in app.number_input
        if number_input.label == "Number of categories"
    )
    category_count.set_value(2)
    app.run()
    app.switch_page("pages/free_chat.py").run()
    app.switch_page("pages/vabanque_engine.py").run()
    assert not app.exception
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.label == "Number of categories"
    ).value == 2
    assert "Jesteś autorem pytań" in app.session_state[
        "vabanque_question_generation_gpt_model_context"
    ]
    assert app.session_state[
        "vabanque_question_generation_gpt_instructions"
    ] == ""
    assert any(expander.label == "Phase 2 Generation" for expander in app.expander)
    assert all(
        "{{generated_category}}" in text_area.value
        for text_area in app.text_area
        if text_area.key.endswith("_input_draft")
    )
    assert app.session_state["vabanque_engine_question_type_weights"] == {
        "A01": 0.4,
        "A02": 0.2,
        "B01": 0.4,
    }

    category_a_weight = next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque_engine_level1_A_input"
    )
    category_a_weight.set_value(0.7)
    app.run()
    weights = {
        number_input.key: number_input.value
        for number_input in app.number_input
        if number_input.key
        in {
            "vabanque_engine_level1_A_input",
            "vabanque_engine_level1_B_input",
        }
    }
    assert weights == pytest.approx(
        {
            "vabanque_engine_level1_A_input": 0.7,
            "vabanque_engine_level1_B_input": 0.3,
        }
    )

    level2_probability = next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque_engine_level2_A_input"
    )
    level2_probability.set_value(0.0)
    app.run()
    assert app.session_state["vabanque_engine_level2_probabilities"]["A"] == 0.0

    next(
        button for button in app.button if button.label == "Generate categories"
    ).click().run()

    assert not app.exception
    assert any(
        subheader.value == "Generated category draw"
        for subheader in app.subheader
    )
    next(
        button
        for button in app.button
        if button.label == "Provide Category and Type of Answers to Agents"
    ).click().run()
    provided_category = app.session_state[
        "vabanque_engine_provided_category"
    ]
    provided_category_context = app.session_state[
        "vabanque_engine_provided_category_context"
    ]
    provided_answer_types = app.session_state[
        "vabanque_engine_provided_answer_types"
    ]
    assert provided_category_context[0] == provided_category
    assert provided_category_context[1] in {"Category A", "Category B"}
    assert len(provided_answer_types) == 5
    for question_number in range(1, 6):
        draft = app.session_state[
            f"{ui._question_key_prefix(question_number)}_input_draft"
        ]
        assert f"Kategoria: {provided_category}" in draft
        assert "{{generated_category}}" not in draft
        assert (
            f"Typ Odpowiedzi: {provided_answer_types[question_number - 1]}"
            in draft
        )
    app.session_state["vabanque_question_generation_gpt_messages"] = [
        {
            "role": "assistant",
            "content": (
                '{"clue":"Bot 1 clue","answer":"Bot 1 answer"}'
            ),
        }
    ]
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_send_to_next"
    ).click().run()
    question_2_prompt = app.session_state[
        "vabanque_question_generation_gpt_2_input_draft"
    ]
    assert "Bot 1 clue" in question_2_prompt
    assert "Bot 2 clue" in app.session_state[
        "vabanque_question_generation_gpt_2_messages"
    ][-1]["content"]

    next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_2_send_to_next"
    ).click().run()
    question_3_prompt = app.session_state[
        "vabanque_question_generation_gpt_3_input_draft"
    ]
    assert "Bot 1 clue" in question_3_prompt
    assert "Bot 2 clue" in question_3_prompt
    assert "Bot 3 clue" in app.session_state[
        "vabanque_question_generation_gpt_3_messages"
    ][-1]["content"]

    app.session_state["vabanque_question_generation_gpt_messages"] = [
        {
            "role": "assistant",
            "content": (
                '{"clue":"Pierwsza wskazówka","answer":"Pierwsza odpowiedź"}'
            ),
        }
    ]
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_send_to_next"
    ).click().run()
    question_2_prompt = app.session_state[
        "vabanque_question_generation_gpt_2_input_draft"
    ]
    assert "Poprzednie Pytania:" in question_2_prompt
    assert "Pierwsza wskazówka" in question_2_prompt

    app.session_state["vabanque_question_generation_gpt_2_messages"] = [
        {
            "role": "assistant",
            "content": (
                '{"clue":"Druga wskazówka","answer":"Druga odpowiedź"}'
            ),
        }
    ]
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_2_send_to_next"
    ).click().run()
    question_3_prompt = app.session_state[
        "vabanque_question_generation_gpt_3_input_draft"
    ]
    assert "Pierwsza wskazówka" in question_3_prompt
    assert "Druga wskazówka" in question_3_prompt
