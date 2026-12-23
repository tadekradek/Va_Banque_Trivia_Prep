from __future__ import annotations

import csv
from pathlib import Path
from random import Random
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from features.free_chat import ui as free_chat_ui
from features.vabanque_engine.answer_types import (
    draw_answer_types,
    parse_answer_type_groups,
)
from features.vabanque_engine.context_history import (
    add_model_context_version,
    load_model_context_history,
)
from features.vabanque_engine.calibration_ladders import CalibrationLadder
from features.vabanque_engine import ui
from features.vabanque_engine.data import (
    Domain,
    QuestionType,
    default_question_type_weights,
    load_domains,
    load_question_types,
)
from features.vabanque_engine.generation import (
    default_level1_weights,
    generate_categories,
    random_level1_weights,
    rebalance_weights,
)
from shared.tabular_database import import_csv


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
                "waga",
            )
        )
        writer.writerow(("ROOT", "", "Root", "Root", 1, 5))
        writer.writerow(("CHILD", "ROOT", "Child", "Root > Child", 2, 3))
        writer.writerow(("LEAF", "CHILD", "Leaf", "Root > Child > Leaf", 3, 2))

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
    assert [domain.waga for domain in domains] == [5.0, 3.0, 2.0]


def test_default_level1_weights_follow_waga_proportionally():
    domains = (
        Domain("A", None, "A", "A", 1, 7),
        Domain("B", None, "B", "B", 1, 5),
        Domain("C", None, "C", "C", 1, 0),
    )

    weights = default_level1_weights(domains)

    assert weights == {
        "A": 0.583333,
        "B": 0.416667,
        "C": 0.0,
    }
    assert sum(weights.values()) == pytest.approx(1.0)


def test_random_level1_weights_are_reproducible_and_normalized():
    domain_ids = ("A", "B", "C")

    weights = random_level1_weights(domain_ids, rng=Random(10))

    assert weights == random_level1_weights(domain_ids, rng=Random(10))
    assert all(weight > 0 for weight in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights != pytest.approx(
        {"A": 1 / 3, "B": 1 / 3, "C": 1 / 3}
    )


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


def test_parse_answer_type_groups_validates_and_preserves_probabilities():
    groups = parse_answer_type_groups(
        """
        {
          "groups": [
            {"name": "Names", "probability": 0.7, "types": ["Person", "Place"]},
            {"name": "Numbers", "probability": 0.3, "types": ["Year"]}
          ]
        }
        """
    )

    assert [(group.name, group.probability, group.types) for group in groups] == [
        ("Names", 0.7, ("Person", "Place")),
        ("Numbers", 0.3, ("Year",)),
    ]


def test_parse_answer_type_groups_accepts_percentage_context_format():
    groups = parse_answer_type_groups(
        """
        {
          "groups": [
            {
              "group_name": "Names",
              "selection_probability": 60,
              "types": ["Person", "Place"]
            },
            {
              "group_name": "Numbers",
              "selection_probability": 40,
              "types": ["Year"]
            }
          ]
        }
        """
    )

    assert [(group.name, group.probability) for group in groups] == [
        ("Names", 0.6),
        ("Numbers", 0.4),
    ]


@pytest.mark.parametrize(
    "content",
    (
        '{"groups":[{"name":"A","probability":0.6,"types":["One"]}]}',
        '{"groups":[{"name":"A","probability":true,"types":["One"]}]}',
        '{"groups":[{"name":"A","probability":1,"types":[]}]}',
        '{"groups":[{"name":"A","probability":1,"types":["One","One"]}]}',
        '{"groups":[{"group_name":"A","selection_probability":99,'
        '"types":["One"]}]}',
        '{"groups":[{"group_name":"A","selection_probability":100.0,'
        '"types":["One"]}]}',
    ),
)
def test_parse_answer_type_groups_rejects_invalid_groups(content):
    with pytest.raises(ValueError):
        parse_answer_type_groups(content)


def test_draw_answer_types_uses_group_probabilities_and_uniform_types():
    groups = parse_answer_type_groups(
        """
        {
          "groups": [
            {"name": "Names", "probability": 0.8, "types": ["Person", "Place"]},
            {"name": "Numbers", "probability": 0.2, "types": ["Year"]}
          ]
        }
        """
    )

    draws = draw_answer_types(groups, 20_000, rng=Random(42))
    name_group_draws = [
        answer_type for group, answer_type in draws if group == "Names"
    ]

    assert sum(group == "Names" for group, _ in draws) / len(draws) == pytest.approx(
        0.8,
        abs=0.015,
    )
    assert name_group_draws.count("Person") / len(name_group_draws) == pytest.approx(
        0.5,
        abs=0.02,
    )
    assert set(answer_type for _, answer_type in draws) == {
        "Person",
        "Place",
        "Year",
    }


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
    calibration_sample_calls = []

    def fake_sample_calibration_ladders(level_1_hierarchy):
        calibration_sample_calls.append(level_1_hierarchy)
        sample_number = len(calibration_sample_calls)
        return (
            CalibrationLadder(
                level_1_hierarchy,
                f"Sample {sample_number}",
                ("Level 1", "Level 2", "Level 3", "Level 4", "Level 5"),
            ),
        )

    monkeypatch.setattr(
        ui,
        "sample_calibration_ladders",
        fake_sample_calibration_ladders,
    )
    model_outputs = iter(
        (
            '{"status":"bez_twistu","powod":"No applicable twist."}',
            (
                '{"groups":['
                '{"group_name":"Names","selection_probability":60,'
                '"types":["Person","Place"]},'
                '{"group_name":"Numbers","selection_probability":40,'
                '"types":["Year"]}'
                ']}'
            ),
            '{"clue":"Bot 2 clue","answer":"Bot 2 answer"}',
            '{"clue":"Bot 3 clue","answer":"Bot 3 answer"}',
        )
    )
    model_inputs = []
    cleared_history_paths = []

    def fake_create_response(**kwargs):
        model_inputs.append(kwargs["input"])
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
    monkeypatch.setattr(
        ui,
        "clear_prompt_history",
        lambda path: cleared_history_paths.append(path),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    context_history_path = tmp_path / "model-context-versions.json"
    type_context_history_path = (
        tmp_path / "type-answer-model-context-versions.json"
    )
    category_tweaker_context_history_path = (
        tmp_path / "category-tweaker-model-context-versions.json"
    )
    initial_type_context = load_model_context_history(
        ui.TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH
    ).versions[-1].content
    initial_category_tweaker_context = load_model_context_history(
        ui.CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH
    ).versions[-1].content
    monkeypatch.setattr(
        ui,
        "TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH",
        type_context_history_path,
    )
    monkeypatch.setattr(
        ui,
        "CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH",
        category_tweaker_context_history_path,
    )

    def save_context_version(content, path=None):
        return add_model_context_version(
            content,
            path if path is not None else context_history_path,
        )

    monkeypatch.setattr(
        ui,
        "add_model_context_version",
        save_context_version,
    )
    save_context_version(initial_type_context, type_context_history_path)
    save_context_version(
        initial_category_tweaker_context,
        category_tweaker_context_history_path,
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/vabanque_engine.py")
        .run()
    )
    assert not app.exception
    assert app.title[0].value == "Vabanque Engine v1"
    assert [
        subheader.value
        for subheader in app.subheader
        if subheader.value.startswith("Question ")
    ] == [f"Question {number}/5" for number in range(1, 6)]
    assert len(
        [
            text_area
            for text_area in app.text_area
            if (
                text_area.key.startswith("vabanque_question_generation_gpt")
                and text_area.key.endswith("_input_draft")
            )
        ]
    ) == 5
    assert sum(
        button.label == "Clear conversation and questions history"
        for button in app.button
    ) == 5
    assert all(
        "Typ Odpowiedzi: {{type_of_answer}}" in text_area.value
        for text_area in app.text_area
        if (
            text_area.key.startswith("vabanque_question_generation_gpt")
            and text_area.key.endswith("_input_draft")
        )
    )
    assert sum(
        selectbox.label == "Model" for selectbox in app.selectbox
    ) == 3
    assert sum(
        number_input.label == "Maximum output tokens"
        for number_input in app.number_input
    ) == 3
    assert any(
        expander.label == "Category Tweaker"
        for expander in app.expander
    )
    assert any(
        expander.label == "Type of Answers Generator GPT"
        for expander in app.expander
    )
    assert any(
        expander.label == "Question Generator GPT"
        for expander in app.expander
    )
    assert not next(
        expander
        for expander in app.expander
        if expander.label == "Question Generator GPT"
    ).proto.expanded
    type_settings_prefix = "vabanque_type_answers_generator_settings"
    assert app.session_state[
        f"{type_settings_prefix}_model_context"
    ] == initial_type_context
    assert app.session_state[f"{type_settings_prefix}_instructions"] == ""
    category_tweaker_settings_prefix = "vabanque_category_tweaker_settings"
    assert app.session_state[
        f"{category_tweaker_settings_prefix}_model_context"
    ] == initial_category_tweaker_context
    assert (
        app.session_state[f"{category_tweaker_settings_prefix}_instructions"]
        == ""
    )
    assert not any(
        button.label == "Send category to twister"
        for button in app.button
    )
    assert any(
        text_area.key == "vabanque_type_answers_generator_input_draft"
        and "Kategoria: {{generated_category}}" in text_area.value
        for text_area in app.text_area
    )
    sidebar_expander_labels = [
        expander.label for expander in app.sidebar.expander
    ]
    assert "Category Tweaker Context Versions" in sidebar_expander_labels
    assert "Type of Answers Generator Context Versions" in sidebar_expander_labels
    question_five_history_index = sidebar_expander_labels.index(
        "Question 5/5 prompt history"
    )
    assert sidebar_expander_labels[question_five_history_index + 1] == (
        "Questions Generator Context Versions"
    )
    next(
        button
        for button in app.button
        if button.key == f"{category_tweaker_settings_prefix}_toggle_context"
    ).click().run()
    category_context_key = (
        f"{category_tweaker_settings_prefix}_model_context"
    )
    next(
        text_area
        for text_area in app.text_area
        if text_area.key == category_context_key
    ).set_value("Updated Category Tweaker context")
    next(
        button
        for button in app.button
        if button.key == f"{category_tweaker_settings_prefix}_update_context"
    ).click()
    app.run()
    assert app.session_state[category_context_key] == (
        "Updated Category Tweaker context"
    )
    assert load_model_context_history(
        category_tweaker_context_history_path
    ).versions[-1].content == "Updated Category Tweaker context"
    next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_toggle_context"
    ).click().run()
    assert any(
        button.label == "Update model Context" for button in app.button
    )
    context_key = "vabanque_question_generation_gpt_model_context"
    original_context = app.session_state[context_key]
    context_text_area = next(
        text_area
        for text_area in app.text_area
        if text_area.key == context_key
    )
    update_context_button = next(
        button
        for button in app.button
        if button.key == "vabanque_question_generation_gpt_update_context"
    )
    context_text_area.set_value("Updated context for UI test")
    update_context_button.click()
    app.run()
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
        if (
            text_area.key.startswith("vabanque_question_generation_gpt")
            and text_area.key.endswith("_input_draft")
        )
    )
    assert app.session_state["vabanque_engine_question_type_weights"] == {
        "A01": 0.4,
        "A02": 0.2,
        "B01": 0.4,
    }
    assert app.session_state["vabanque_engine_level2_probabilities"]["A"] == 1.0
    assert app.session_state["vabanque_engine_level3_probabilities"]["A"] == 1.0
    assert next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_automatic_population_level2_probability"
    ).value == 1.0
    assert next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_automatic_population_level3_probability"
    ).value == 1.0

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
        if button.label == "Send category to twister"
    ).click().run()
    assert any(
        element.value == "Sent successfully." for element in app.success
    )
    original_category = app.session_state[
        "vabanque_engine_category_tweaker_input_category_context"
    ][0]
    tweaker_prompt_key = "vabanque_category_tweaker_input_draft"
    assert app.session_state[tweaker_prompt_key] == original_category
    probability_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque_engine_category_tweaker_probability"
    )
    assert probability_slider.value == 0.0
    probability_slider.set_value(1.0)
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_perform_category_twist"
    ).click().run()
    assert not app.exception
    assert app.session_state[
        "vabanque_engine_category_tweaker_outcome"
    ] == "no_twist"
    assert app.session_state[
        "vabanque_engine_category_tweaker_final_category_context"
    ][0] == original_category
    assert any(
        element.value == "Twister was not performed."
        for element in app.info
    )
    assert not any(
        "bez_twistu" in element.value for element in app.code
    )
    assert not any(
        caption.value.startswith("Token usage ·")
        for caption in app.caption
    )
    assert model_inputs[0][0]["content"] == "Updated Category Tweaker context"
    assert model_inputs[0][1]["content"] == original_category
    assert any(
        button.key
        == "vabanque_engine_send_category_to_type_answers_generator"
        for button in app.button
    )
    assert not any(
        button.key
        == "vabanque_engine_send_twisted_category_to_question_generators"
        for button in app.button
    )
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_send_category_to_type_answers_generator"
    ).click().run()
    generated_category = app.session_state[
        "vabanque_engine_type_answer_category_context"
    ][0]
    generator_prompt_key = "vabanque_type_answers_generator_input_draft"
    assert f"Kategoria: {generated_category}" in app.session_state[
        generator_prompt_key
    ]
    assert generated_category == original_category
    assert "Dodatkowa zasada:" not in app.session_state[generator_prompt_key]
    assert "vabanque_engine_provided_category" not in app.session_state
    assert not any(
        button.key == "vabanque_engine_draw_types" for button in app.button
    )
    assert not any(
        button.key == "vabanque_engine_send_types_to_question_generators"
        for button in app.button
    )
    generate_button_index = next(
        index
        for index, button in enumerate(app.button)
        if button.key == "vabanque_engine_generate_types"
    )
    phase2_button_index = next(
        index
        for index, button in enumerate(app.button)
        if button.key == "vabanque_engine_distribute_question_types_equally"
    )
    assert phase2_button_index < generate_button_index

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_generate_types"
    ).click().run()
    assert not app.exception
    assert app.session_state[
        "vabanque_engine_type_answer_generated_response"
    ]
    assert any(
        caption.value.startswith("Token usage · input: 1")
        for caption in app.caption
    )
    assert app.session_state[
        "vabanque_engine_drawn_answer_type_groups"
    ]
    assert "vabanque_engine_drawn_answer_type_draws" not in app.session_state
    assert any(
        button.key == "vabanque_engine_draw_types" for button in app.button
    )
    assert not any(
        button.key == "vabanque_engine_send_types_to_question_generators"
        for button in app.button
    )
    assert sum(
        selectbox.label == "Model" for selectbox in app.selectbox
    ) == 3
    assert model_inputs[1][0]["content"] == initial_type_context
    assert any(
        message["content"] == f"Kategoria: {generated_category}"
        for message in model_inputs[1]
    )
    assert "Jesteś autorem pytań" in app.session_state[
        "vabanque_question_generation_gpt_model_context"
    ]
    next(
        button
        for button in app.button
        if button.key == f"{type_settings_prefix}_toggle_context"
    ).click().run()
    type_context_text_area = next(
        text_area
        for text_area in app.text_area
        if text_area.key == f"{type_settings_prefix}_model_context"
    )
    type_update_context_button = next(
        button
        for button in app.button
        if button.key == f"{type_settings_prefix}_update_context"
    )
    type_context_text_area.set_value("Updated Type of Answers context")
    type_update_context_button.click()
    app.run()
    assert app.session_state[
        f"{type_settings_prefix}_model_context"
    ] == "Updated Type of Answers context"
    assert load_model_context_history(
        type_context_history_path
    ).versions[-1].content == "Updated Type of Answers context"
    assert "Type of Answers Generator Context Versions" in [
        expander.label for expander in app.sidebar.expander
    ]

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_draw_types"
    ).click().run()
    assert not app.exception
    drawn_groups = app.session_state[
        "vabanque_engine_drawn_answer_type_groups"
    ]
    answer_type_draws = app.session_state[
        "vabanque_engine_drawn_answer_type_draws"
    ]
    assert len(answer_type_draws) == 5
    assert any(
        button.key == "vabanque_engine_send_types_to_question_generators"
        for button in app.button
    )
    assert {group.name for group in drawn_groups} == {"Names", "Numbers"}
    assert all(
        answer_type in next(
            group.types for group in drawn_groups if group.name == group_name
        )
        for group_name, answer_type in answer_type_draws
    )

    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_send_types_to_question_generators"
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
    provided_groups = app.session_state[
        "vabanque_engine_provided_answer_type_groups"
    ]
    provided_answer_type_draws = app.session_state[
        "vabanque_engine_provided_answer_type_draws"
    ]
    assert provided_category_context[0] == provided_category
    assert provided_category_context[1] in {"Category A", "Category B"}
    assert len(provided_answer_types) == 5
    assert len(provided_answer_type_draws) == 5
    assert len(calibration_sample_calls) == 5
    assert len(set(calibration_sample_calls)) == 1
    assert calibration_sample_calls[0] == provided_category_context[1]
    assert {group.name for group in provided_groups} == {"Names", "Numbers"}
    for question_number in range(1, 6):
        draft = app.session_state[
            f"{ui._question_key_prefix(question_number)}_input_draft"
        ]
        assert f"Kategoria: {provided_category}" in draft
        assert "Dodatkowa zasada:" not in draft
        assert "{{generated_category}}" not in draft
        assert (
            f"Typ Odpowiedzi: {provided_answer_types[question_number - 1]}"
            in draft
        )
        assert f'"category": "Sample {question_number}"' in draft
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

    question_2_key_prefix = ui._question_key_prefix(2)
    app.session_state[ui._previous_questions_state_key(2)] = [
        {"clue": "Stale clue", "answer": "Stale answer"}
    ]
    app.session_state[f"{question_2_key_prefix}_messages"] = [
        {"role": "assistant", "content": "Stale conversation"}
    ]
    app.run()
    next(
        button
        for button in app.button
        if button.key == f"{question_2_key_prefix}_clear_conversation"
    ).click().run()
    assert app.session_state[f"{question_2_key_prefix}_messages"] == []
    assert (
        ui._previous_questions_state_key(2) not in app.session_state
    )
    assert (
        "Poprzednie Pytania:\n{{previous_questions}}"
        in app.session_state[f"{question_2_key_prefix}_input_draft"]
    )
    assert cleared_history_paths[-1].name == (
        "vabanque_question_2_of_5_prompts.json"
    )

def test_twisted_category_bypasses_type_answer_generator(monkeypatch):
    domains = (
        Domain("A", None, "Category A", "Category A", 1),
    )
    question_types = (
        QuestionType("A01", "A", "Fact", 100, 100, "Direct fact question"),
    )
    monkeypatch.setattr(ui, "load_domains", lambda: domains)
    monkeypatch.setattr(ui, "load_question_types", lambda: question_types)
    calibration_sample_calls = []

    def fake_sample_calibration_ladders(level_1_hierarchy):
        calibration_sample_calls.append(level_1_hierarchy)
        sample_number = len(calibration_sample_calls)
        return (
            CalibrationLadder(
                level_1_hierarchy,
                f"Twist sample {sample_number}",
                ("Level 1", "Level 2", "Level 3", "Level 4", "Level 5"),
            ),
        )

    monkeypatch.setattr(
        ui,
        "sample_calibration_ladders",
        fake_sample_calibration_ladders,
    )
    twist_response = (
        '{"status":"ok","kategoria":"Twisted category",'
        '"dla_generatora":{"zasada":"Every answer starts with M.",'
        '"zakazy":["Do not repeat answers.","Do not reveal answers."]}}'
    )
    model_inputs = []

    def fake_create_response(**kwargs):
        model_inputs.append(kwargs["input"])
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text=twist_response,
            usage=SimpleNamespace(
                input_tokens=1,
                output_tokens=1,
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(free_chat_ui, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        free_chat_ui,
        "record_prompt",
        lambda *_args: SimpleNamespace(prompt_id="test"),
    )
    monkeypatch.setattr(free_chat_ui, "save_prompt_response", lambda *_args: None)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/vabanque_engine.py")
        .run()
    )
    assert not app.exception
    next(
        button
        for button in app.button
        if button.label == "Generate categories"
    ).click().run()
    next(
        button
        for button in app.button
        if button.label == "Send category to twister"
    ).click().run()
    next(
        slider
        for slider in app.slider
        if slider.key == "vabanque_engine_category_tweaker_probability"
    ).set_value(1.0)
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_perform_category_twist"
    ).click().run()

    assert len(model_inputs) == 1
    assert any(element.value == twist_response for element in app.code)
    assert any(
        caption.value.startswith("Token usage · input:")
        for caption in app.caption
    )
    assert any(
        button.key
        == "vabanque_engine_send_twisted_category_to_question_generators"
        for button in app.button
    )
    assert not any(
        button.key
        == "vabanque_engine_send_category_to_type_answers_generator"
        for button in app.button
    )
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_send_twisted_category_to_question_generators"
    ).click().run()
    assert any(
        element.value == "Sent successfully." for element in app.success
    )

    assert app.session_state["vabanque_engine_provided_category"] == (
        "Twisted category"
    )
    assert "vabanque_engine_type_answer_category_context" not in app.session_state
    assert "vabanque_engine_provided_answer_types" not in app.session_state
    assert calibration_sample_calls == ["Category A"] * 5
    for question_number in range(1, 6):
        draft = app.session_state[
            f"{ui._question_key_prefix(question_number)}_input_draft"
        ]
        assert "Kategoria: Twisted category" in draft
        assert "Dodatkowa zasada: Every answer starts with M." in draft
        assert (
            'Zakazy: ["Do not repeat answers.", "Do not reveal answers."]'
            in draft
        )
        assert "Typ Odpowiedzi:" not in draft
        assert f'"category": "Twist sample {question_number}"' in draft
    question_context = app.session_state[
        "vabanque_question_generation_gpt_model_context"
    ]
    assert "Dodatkowa zasada i zakazy twistu kategorii" in question_context
    assert "Every answer starts with M." not in question_context

    next(
        button
        for button in app.button
        if button.label == "Generate categories"
    ).click().run()
    next(
        button
        for button in app.button
        if button.label == "Send category to twister"
    ).click().run()
    next(
        slider
        for slider in app.slider
        if slider.key == "vabanque_engine_category_tweaker_probability"
    ).set_value(0.0)
    app.run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_perform_category_twist"
    ).click().run()

    assert len(model_inputs) == 1
    assert any(
        element.value == "Twister was not performed." for element in app.info
    )
    assert not app.code
    assert not any(
        caption.value.startswith("Token usage ·")
        for caption in app.caption
    )
    assert any(
        button.key
        == "vabanque_engine_send_category_to_type_answers_generator"
        for button in app.button
    )
    assert not any(
        button.key
        == "vabanque_engine_send_twisted_category_to_question_generators"
        for button in app.button
    )


def test_question_generator_expands_when_agent_has_messages():
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine.ui import _has_question_agent_conversation

with st.expander(
    "Question Generator GPT",
    expanded=_has_question_agent_conversation(),
):
    st.write("Question agents")
"""
    ).run()

    assert not app.exception
    assert not app.expander[0].proto.expanded

    first_agent_key_prefix = ui._question_key_prefix(1)
    app.session_state[f"{first_agent_key_prefix}_messages"] = [
        {"role": "assistant", "content": "Generated question"}
    ]
    app.run()

    assert not app.exception
    assert app.expander[0].proto.expanded


def test_first_question_agent_stays_open_and_hides_user_message(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(free_chat_ui, "load_dotenv", lambda *_args, **_kwargs: None)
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
    monkeypatch.setattr(
        free_chat_ui,
        "create_response",
        lambda **_kwargs: SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text='{"clue":"Generated clue","answer":"Generated answer"}',
            usage=SimpleNamespace(
                input_tokens=1,
                output_tokens=1,
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        ),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    history_path = tmp_path / "question-1-history.json"
    app = AppTest.from_string(
        f"""
import streamlit as st
from pathlib import Path
from features.free_chat.ui import OpenAIChatSettings, render
from features.vabanque_engine.ui import _has_question_agent_conversation
from features.vabanque_engine.ui import _mark_question_generator_as_expanded

with st.expander(
    "Question Generator GPT",
    expanded=_has_question_agent_conversation(),
):
    render(
        title="Question 1/5",
        key_prefix="test_question_agent",
        default_prompt="Agent prompt that should not appear in chat",
        history_path=Path(r"{history_path}"),
        history_title="Question 1/5",
        settings=OpenAIChatSettings(
            model="gpt-4o-mini",
            max_output_tokens=1000,
            reasoning_effort="",
            verbosity="",
            instructions="",
            context_message="",
        ),
        show_user_messages=False,
        on_response=_mark_question_generator_as_expanded,
    )
"""
    ).run()

    assert not app.exception
    assert not app.expander[0].proto.expanded
    next(
        button
        for button in app.button
        if button.key == "test_question_agent_send"
    ).click().run()

    assert not app.exception
    assert app.expander[0].proto.expanded
    assert [message.name for message in app.chat_message] == ["assistant"]
    displayed_markdown = [element.value for element in app.markdown]
    assert any("Generated answer" in value for value in displayed_markdown)
    assert not any(
        "Agent prompt that should not appear in chat" in value
        for value in displayed_markdown
    )
