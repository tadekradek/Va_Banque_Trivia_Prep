import csv
import json
import sqlite3
from random import Random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from features.free_chat import ui as free_chat_ui
from features.vabanque_engine.data import Domain
from features.vabanque_engine.generation import GeneratedCategory
from features.vabanque_engine import ui as v1_ui
from features.vabanque_engine.context_history import load_model_context_history
from features.vabanque_engine_v2 import (
    answer_types as v2_answer_types,
)
from features.vabanque_engine_v2 import (
    calibration_ladders as v2_calibration_ladders,
)
from features.vabanque_engine_v2.category_similarity import SimilarCategory
from features.vabanque_engine_v2 import custom_category as v2_custom_category
from features.vabanque_engine_v2 import (
    custom_category_ui as v2_custom_category_ui,
)
from features.vabanque_engine_v2 import (
    automatic_population as v2_automatic_population,
)
from features.vabanque_engine_v2 import data as v2_data
from features.vabanque_engine_v2 import (
    question_generation as v2_question_generation,
)
from features.vabanque_engine_v2 import question_flow as v2_question_flow
from features.vabanque_engine_v2 import (
    question_generator_ui as v2_question_generator_ui,
)
from features.vabanque_engine_v2 import types_database as v2_types_database
from features.vabanque_engine_v2 import ui as v2_ui
from scripts.report_v2_answer_class_distribution import build_report


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def _write_source_files(directory: Path) -> tuple[Path, Path]:
    categories_path = directory / "answer_class_distributions.csv"
    weights_path = directory / "v1_domains.csv"
    distribution_headers = (
        "domain_id",
        "domain_path",
        "hierarchy_level",
        "ocena",
        "dominujaca_klasa",
        "dominujaca_waga",
        "rozklad",
        "rozklad_json",
    )
    categories = (
        ("ROOT", "Root", 1, "open", "person", 40),
        ("CHILD", "Root > Child", 2, "open", "place", 50),
        ("LEAF", "Root > Child > Leaf", 3, "open", "term", 60),
    )
    with categories_path.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as source_file:
        writer = csv.writer(source_file)
        writer.writerow(distribution_headers)
        for domain_id, domain_path, level, grade, answer_class, weight in categories:
            writer.writerow(
                (
                    domain_id,
                    domain_path,
                    level,
                    grade,
                    answer_class,
                    weight,
                    f"{answer_class} {weight}",
                    f'{{"{answer_class}": {weight}}}',
                )
            )

    with weights_path.open("w", encoding="utf-8", newline="") as source_file:
        writer = csv.writer(source_file)
        writer.writerow(
            (
                "domain_id",
                "parent_domain_id",
                "domain_name",
                "domain_path",
                "hierarchy_level",
                "waga",
                "polska",
            )
        )
        writer.writerows(
            (
                ("ROOT", "", "Root", "Root", 1, 7, 0),
                ("CHILD", "ROOT", "Child", "Root > Child", 2, 5, 0),
                ("LEAF", "CHILD", "Leaf", "Root > Child > Leaf", 3, 3, 0),
            )
        )
    return categories_path, weights_path


def _isolate_v2_type_answer_files(
    monkeypatch,
    directory: Path,
) -> tuple[Path, Path]:
    context_path = directory / "prompt_b.txt"
    context_path.write_text("Default V2 type-answer context", encoding="utf-8")
    context_history_path = directory / "type-answer-context-versions.json"
    prompt_history_path = directory / "type-answer-prompts.json"
    monkeypatch.setattr(v2_ui, "_TYPE_ANSWER_CONTEXT_PATH", context_path)
    monkeypatch.setattr(
        v2_ui,
        "_TYPE_ANSWER_CONTEXT_HISTORY_PATH",
        context_history_path,
    )
    monkeypatch.setattr(
        v2_ui,
        "_TYPE_ANSWER_PROMPT_HISTORY_PATH",
        prompt_history_path,
    )
    monkeypatch.setattr(
        v2_ui,
        "_TYPE_DATABASE_PATH",
        directory / "types_db.json",
    )
    monkeypatch.setattr(
        v2_ui,
        "TYPE_ANSWER_GENERATION_LOG_PATH",
        directory / "type-generation-log.jsonl",
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "sample_calibration_references",
        Mock(
            return_value=(
                v2_calibration_ladders.CalibrationReference(
                    "OTHER-ROOT",
                    "Other",
                    "Other example",
                    ("One", "Two", "Three", "Four", "Five"),
                ),
            )
        ),
    )
    question_context_path = directory / "question-generator-context.txt"
    question_context_path.write_text(
        "Default V2 question-generator context",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "QUESTION_GENERATOR_CONTEXT_PATH",
        question_context_path,
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "QUESTION_GENERATOR_CONTEXT_HISTORY_PATH",
        directory / "question-generator-context-versions.json",
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "_PROMPT_HISTORY_DIRECTORY",
        directory / "prompt-history",
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "QUESTION_GENERATION_LOG_PATH",
        directory / "question-log.jsonl",
    )
    return context_history_path, prompt_history_path


def test_v2_database_joins_v1_waga_under_probability_column(tmp_path):
    categories_path, weights_path = _write_source_files(tmp_path)
    database_path = tmp_path / "answer_classes.sqlite3"

    v2_data.import_phase1_database(
        categories_path,
        weights_path,
        database_path,
    )

    with sqlite3.connect(database_path) as connection:
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(records)")
        }
        rows = connection.execute(
            """
            SELECT domain_id, waga_prawdopodobienstwa_wylosowania
            FROM records ORDER BY hierarchy_level
            """
        ).fetchall()
        metadata = dict(
            connection.execute(
                "SELECT key, value FROM dataset_metadata"
            ).fetchall()
        )

    assert "waga" not in columns
    assert "waga_prawdopodobienstwa_wylosowania" in columns
    assert rows == [("ROOT", "7.0"), ("CHILD", "5.0"), ("LEAF", "3.0")]
    assert metadata["weight_source_filename"] == weights_path.name


def test_v2_loader_reads_type_answer_prompt_fields(tmp_path):
    categories_path, weights_path = _write_source_files(tmp_path)
    database_path = tmp_path / "answer_classes.sqlite3"
    v2_data.import_phase1_database(
        categories_path,
        weights_path,
        database_path,
    )

    prompt_context = v2_data.load_answer_type_prompt_context(
        "CHILD",
        database_path,
    )

    assert prompt_context == v2_data.AnswerTypePromptContext(
        domain_id="CHILD",
        domain_path="Root > Child",
        ocena="open",
        rozklad="place 50",
    )


def test_custom_category_examples_match_database_shape_and_distinct_branches(
    tmp_path,
):
    database_path = tmp_path / "custom-categories.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE records (
                domain_id TEXT,
                domain_path TEXT,
                hierarchy_level TEXT,
                ocena TEXT,
                dominujaca_klasa TEXT,
                dominujaca_waga TEXT,
                rozklad TEXT,
                rozklad_json TEXT
            )
            """
        )
        rows = []
        for root_index in range(10):
            root = f"Root {root_index}"
            rows.extend(
                (
                    (
                        f"ROOT{root_index}",
                        root,
                        "1",
                        "narzucająca",
                        "osoba",
                        "100",
                        "osoba 100",
                        '{"osoba": 100}',
                    ),
                    (
                        f"CHILD{root_index}",
                        f"{root} > Child {root_index}",
                        "2",
                        "narzucająca",
                        "osoba",
                        "100",
                        "osoba 100",
                        '{"osoba": 100}',
                    ),
                    (
                        f"LEAF{root_index}",
                        f"{root} > Child {root_index} > Leaf {root_index}",
                        "3",
                        "narzucająca",
                        "osoba",
                        "100",
                        "osoba 100",
                        '{"osoba": 100}',
                    ),
                )
            )
        connection.executemany(
            "INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )

    examples = v2_custom_category.sample_custom_category_examples(
        database_path,
        rng=Random(17),
    )

    assert [row["hierarchy_level"] for row in examples] == (
        [1] * 3 + [2] * 4 + [3] * 3
    )
    assert len(
        {
            str(row["domain_path"]).split(">", 1)[0].strip()
            for row in examples
        }
    ) == 10
    expected_fields = (
        "domain_id",
        "domain_path",
        "hierarchy_level",
        "ocena",
        "dominujaca_klasa",
        "dominujaca_waga",
        "rozklad",
        "rozklad_json",
    )
    assert all(tuple(row) == expected_fields for row in examples)
    prompt = v2_custom_category.build_custom_category_prompt(
        "Test topic",
        examples,
    )
    serialized_rows = prompt.partition("Przykłady z bazy:\n")[2].splitlines()
    assert len(serialized_rows) == 10
    assert all(
        tuple(json.loads(row)) == expected_fields for row in serialized_rows
    )


def test_custom_category_response_is_database_row_shaped_and_consistent():
    payload = {
        "domain_id": "SCI-BIOLOGIA-PTAKI-W-POLSCE",
        "domain_path": (
            "Nauki przyrodnicze > Biologia > Ptaki w Polsce"
        ),
        "hierarchy_level": 3,
        "ocena": "średnia",
        "dominujaca_klasa": "organizm (gatunek)",
        "dominujaca_waga": 50,
        "rozklad": (
            "organizm (gatunek) 50; miejsce 30; termin/pojęcie 20"
        ),
        "rozklad_json": {
            "organizm (gatunek)": 50,
            "miejsce": 30,
            "termin/pojęcie": 20,
        },
    }

    prompt_context = v2_custom_category.parse_custom_category_response(
        json.dumps(payload, ensure_ascii=False)
    )

    assert prompt_context.domain_id == payload["domain_id"]
    assert prompt_context.domain_path == payload["domain_path"]
    assert prompt_context.answer_class_distribution == (
        ("organizm (gatunek)", 50),
        ("miejsce", 30),
        ("termin/pojęcie", 20),
    )

    payload["rozklad"] = "organizm (gatunek) 50; miejsce 50"
    with pytest.raises(ValueError, match="distribution fields do not match"):
        v2_custom_category.parse_custom_category_response(
            json.dumps(payload, ensure_ascii=False)
        )


def test_custom_category_ui_sends_examples_and_transfers_valid_output(
    monkeypatch,
    tmp_path,
):
    examples = []
    for level, root_index in (
        *((1, index) for index in range(3)),
        *((2, index) for index in range(3, 7)),
        *((3, index) for index in range(7, 10)),
    ):
        root = f"Root {root_index}"
        path_parts = [root]
        if level >= 2:
            path_parts.append(f"Child {root_index}")
        if level == 3:
            path_parts.append(f"Leaf {root_index}")
        examples.append(
            {
                "domain_id": f"EXAMPLE-{root_index}",
                "domain_path": " > ".join(path_parts),
                "hierarchy_level": level,
                "ocena": "narzucająca",
                "dominujaca_klasa": "osoba",
                "dominujaca_waga": 100,
                "rozklad": "osoba 100",
                "rozklad_json": {"osoba": 100},
            }
        )
    monkeypatch.setattr(
        v2_custom_category_ui,
        "sample_custom_category_examples",
        Mock(return_value=tuple(examples)),
    )
    context_path = tmp_path / "custom-category-context.txt"
    context_path.write_text("Custom category context", encoding="utf-8")
    monkeypatch.setattr(
        v2_custom_category_ui,
        "CUSTOM_CATEGORY_MODEL_CONTEXT_PATH",
        context_path,
    )
    monkeypatch.setattr(
        v2_custom_category_ui,
        "CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH",
        tmp_path / "custom-category-context-versions.json",
    )
    prompt_history_path = tmp_path / "custom-category-prompts.json"
    monkeypatch.setattr(
        v2_custom_category_ui,
        "CUSTOM_CATEGORY_PROMPT_HISTORY_PATH",
        prompt_history_path,
    )
    monkeypatch.setattr(
        v2_ui,
        "_TYPE_DATABASE_PATH",
        tmp_path / "custom-types-db.json",
    )
    response_payload = {
        "domain_id": "SCI-BIOLOGIA-PTAKI-W-POLSCE",
        "domain_path": (
            "Nauki przyrodnicze > Biologia > Ptaki w Polsce"
        ),
        "hierarchy_level": 3,
        "ocena": "średnia",
        "dominujaca_klasa": "organizm (gatunek)",
        "dominujaca_waga": 50,
        "rozklad": (
            "organizm (gatunek) 50; miejsce 30; termin/pojęcie 20"
        ),
        "rozklad_json": {
            "organizm (gatunek)": 50,
            "miejsce": 30,
            "termin/pojęcie": 20,
        },
    }
    model_requests = []

    def fake_create_response(**kwargs):
        model_requests.append(kwargs)
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text=json.dumps(response_payload, ensure_ascii=False),
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=20,
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(free_chat_ui, "load_dotenv", Mock())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2.custom_category_ui import render
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2 import ui as engine_ui

def transfer(context, main_category_id):
    engine_ui._send_category_to_type_answer_generator(
        context,
        main_category_id,
    )
    st.session_state["transferred_custom_category"] = context
    st.session_state["transferred_custom_category_root"] = main_category_id

render(
    (
        Domain(
            "SCI",
            None,
            "Nauki przyrodnicze",
            "Nauki przyrodnicze",
            1,
            1,
        ),
    ),
    on_send_to_type_answer=transfer,
)
"""
    ).run()
    assert not app.exception
    next(
        field for field in app.text_input if field.label == "Category title"
    ).set_value("Birds in Poland").run()
    next(
        button
        for button in app.button
        if button.label == "Send category and examples to generator"
    ).click().run()

    assert not app.exception
    assert len(model_requests) == 1
    sent_prompt = model_requests[0]["input"][-1]["content"]
    assert sent_prompt == v2_custom_category.build_custom_category_prompt(
        "Birds in Poland",
        tuple(examples),
    )
    assert any(metric.label == "GPT-6 Luna API cost" for metric in app.metric)
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_custom_category_generator_send_to_type_answer"
    ).click().run()

    assert not app.exception
    transferred_context = app.session_state["transferred_custom_category"]
    assert transferred_context.domain_path == response_payload["domain_path"]
    assert transferred_context.answer_class_distribution == (
        ("organizm (gatunek)", 50),
        ("miejsce", 30),
        ("termin/pojęcie", 20),
    )
    assert app.session_state["transferred_custom_category_root"] == "SCI"
    assert (
        app.session_state[v2_ui._TYPE_ANSWER_CATEGORY_CONTEXT_KEY]
        == transferred_context
    )
    assert (
        "Ptaki w Polsce"
        in app.session_state["vabanque_engine_v2_type_answer_gpt_input_draft"]
    )


def test_v2_loader_builds_parent_paths_and_category_weights(tmp_path):
    categories_path, weights_path = _write_source_files(tmp_path)
    database_path = tmp_path / "answer_classes.sqlite3"
    v2_data.import_phase1_database(
        categories_path,
        weights_path,
        database_path,
    )

    domains = v2_data.load_domains(database_path)

    assert [
        (
            domain.domain_id,
            domain.parent_domain_id,
            domain.domain_name,
            domain.hierarchy_level,
            domain.waga,
        )
        for domain in domains
    ] == [
        ("ROOT", None, "Root", 1, 7.0),
        ("CHILD", "ROOT", "Child", 2, 5.0),
        ("LEAF", "CHILD", "Leaf", 3, 3.0),
    ]


def test_v2_import_rejects_mismatched_v1_domain_weight_source(tmp_path):
    categories_path, weights_path = _write_source_files(tmp_path)
    weights_path.write_text(
        weights_path.read_text(encoding="utf-8").replace(
            "Root > Child",
            "Different > Child",
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="does not match V2 domain"):
        v2_data.import_phase1_database(
            categories_path,
            weights_path,
            tmp_path / "answer_classes.sqlite3",
        )


def test_v2_phase1_controls_keep_independent_state_and_adjust_probabilities(
    monkeypatch,
    tmp_path,
):
    _isolate_v2_type_answer_files(monkeypatch, tmp_path)
    domains = (
        Domain("ROOT1", None, "Root 1", "Root 1", 1, 7),
        Domain("CHILD1", "ROOT1", "Child 1", "Root 1 > Child 1", 2, 5),
        Domain(
            "LEAF1",
            "CHILD1",
            "Leaf 1",
            "Root 1 > Child 1 > Leaf 1",
            3,
            3,
        ),
        Domain("ROOT2", None, "Root 2", "Root 2", 1, 3),
    )
    monkeypatch.setattr(v2_ui, "load_domains", lambda: domains)
    monkeypatch.setattr(
        v2_ui,
        "load_answer_type_prompt_context",
        lambda domain_id: v2_data.AnswerTypePromptContext(
            domain_id,
            "Root 1",
            "open",
            "person 40",
        ),
    )
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2 import question_generator_ui, ui

if "test_old_v2_token_defaults_seeded" not in st.session_state:
    for prefix in (
        ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX,
        question_generator_ui._SETTINGS_KEY_PREFIX,
    ):
        for token_setting in ("max_tokens", "anthropic_max_tokens"):
            st.session_state[f"{prefix}_{token_setting}"] = 1200
            st.session_state[f"{prefix}_kept_{token_setting}"] = 1200
    st.session_state["test_old_v2_token_defaults_seeded"] = True

ui.render()
"""
    ).run()

    assert not app.exception
    assert any(box.label == "Phase 1 Generation" for box in app.expander)
    assert {slider.key for slider in app.slider} >= {
        "vabanque_engine_v2_level1_ROOT1_slider",
        "vabanque_engine_v2_level2_ROOT1_slider",
        "vabanque_engine_v2_level3_ROOT1_slider",
    }
    assert any(button.label == "Distribute equally" for button in app.button)
    assert app.session_state["vabanque_engine_v2_level1_weights"] == {
        "ROOT1": 0.7,
        "ROOT2": 0.3,
    }
    assert not any(
        key.startswith("vabanque_engine_level1_")
        for key in app.session_state
    )

    next(
        button
        for button in app.button
        if button.label == "Distribute equally"
    ).click().run()
    assert app.session_state["vabanque_engine_v2_level1_weights"] == {
        "ROOT1": 0.5,
        "ROOT2": 0.5,
    }

    next(
        slider
        for slider in app.slider
        if slider.key == "vabanque_engine_v2_level2_ROOT1_slider"
    ).set_value(0.8).run()
    assert app.session_state[
        "vabanque_engine_v2_level2_probabilities"
    ]["ROOT1"] == 0.8
    assert app.session_state["vabanque_engine_v2_level2_ROOT1_input"] == 0.8

    next(
        slider
        for slider in app.slider
        if slider.key == "vabanque_engine_v2_level2_bulk_slider"
    ).set_value(0.1).run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_apply_level2_adjustment"
    ).click().run()
    assert app.session_state[
        "vabanque_engine_v2_level2_probabilities"
    ] == pytest.approx({"ROOT1": 0.9, "ROOT2": 1.0})

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_categories"
    ).click().run()
    assert len(
        app.session_state["vabanque_engine_v2_generated_categories"]
    ) == 1


def test_v2_type_answer_generator_uses_category_fields_and_context_history(
    monkeypatch,
    tmp_path,
):
    context_history_path, prompt_history_path = _isolate_v2_type_answer_files(
        monkeypatch,
        tmp_path,
    )
    domains = (
        Domain("ROOT", None, "Root", "Root", 1, 1),
    )
    monkeypatch.setattr(v2_ui, "load_domains", lambda: domains)
    monkeypatch.setattr(
        v2_ui,
        "load_answer_type_prompt_context",
        lambda domain_id: v2_data.AnswerTypePromptContext(
            domain_id,
            "Root > Child",
            "well-known",
            "person 60%; place 40%",
        ),
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "find_similar_categories",
        lambda _category_path: (
            SimilarCategory(
                "Root > Similar Child",
                0.9,
                ("Ada Lovelace",),
            ),
        ),
    )

    response_text = (
        '{"analysis":"Osoby dominują w tej kategorii.",'
        '"category_brief":"Osoby związane z kategorią.",'
        '"avoid":["zbyt niszowe postacie","niejednoznaczne fakty"],'
        '"groups":[{"group_name":"People","selection_probability":100,'
        '"types":[{"type":"Writer","form":"osoba",'
        '"answer_shape":"nazwisko lub pełne imię i nazwisko",'
        '"selection_probability":60},{"type":"Explorer","form":"osoba",'
        '"answer_shape":"nazwisko lub pełne imię i nazwisko",'
        '"selection_probability":40}]}]}'
    )
    model_requests = []

    def fake_create_response(**kwargs):
        model_requests.append(kwargs)
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text=response_text,
            usage=SimpleNamespace(
                input_tokens=12,
                output_tokens=7,
                output_tokens_details=SimpleNamespace(reasoning_tokens=2),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(
        free_chat_ui,
        "load_dotenv",
        Mock(),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2 import ui, question_generator_ui

st.session_state[
    f"{question_generator_ui._SETTINGS_KEY_PREFIX}_kept_prompt_cache_mode"
] = "explicit"
st.session_state[
    f"{question_generator_ui._SETTINGS_KEY_PREFIX}_prompt_cache_mode"
] = "explicit"

ui.render()
st.session_state["test_automatic_question_cache_mode"] = (
    ui._automatic_question_settings("low").prompt_cache_mode
)
st.session_state["test_automatic_type_cache_mode"] = (
    ui._automatic_type_settings("low").prompt_cache_mode
)
"""
    ).run()
    assert not app.exception
    assert app.session_state[v2_ui._LEVEL2_PROBABILITIES_KEY]["ROOT"] == 1.0
    assert app.session_state[v2_ui._LEVEL3_PROBABILITIES_KEY]["ROOT"] == 1.0
    assert next(
        slider
        for slider in app.slider
        if slider.key == v2_ui._AUTOMATIC_LEVEL2_PROBABILITY_KEY
    ).value == 1.0
    assert next(
        slider
        for slider in app.slider
        if slider.key == v2_ui._AUTOMATIC_LEVEL3_PROBABILITY_KEY
    ).value == 1.0
    assert app.session_state[
        f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_max_tokens"
    ] == 1500
    assert app.session_state[
        f"{v2_question_generator_ui._SETTINGS_KEY_PREFIX}_max_tokens"
    ] == 1500
    assert app.session_state[
        f"{v2_question_generator_ui._SETTINGS_KEY_PREFIX}_kept_prompt_cache_mode"
    ] == "implicit"
    assert app.session_state[
        f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_kept_prompt_cache_mode"
    ] == "explicit"
    assert app.session_state["test_automatic_question_cache_mode"] == "implicit"
    assert app.session_state["test_automatic_type_cache_mode"] == "explicit"
    assert any(
        subheader.value == "Question 1/5"
        for subheader in app.subheader
    )

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_categories"
    ).click().run()
    assert any(
        button.label == "Porównaj kategorię z istniejącą bazą danych"
        for button in app.button
    )
    next(
        button
        for button in app.button
        if button.label == "Porównaj kategorię z istniejącą bazą danych"
    ).click().run()
    assert (
        app.session_state[
            v2_question_generator_ui._SIMILARITY_CHECKED_PATH_KEY
        ]
        == "Root > Child"
    )
    assert (
        v2_question_generator_ui._PENDING_TYPES_KEY
        not in app.session_state
    )
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_send_category_to_type_answer_generator"
    ).click().run()
    assert any(
        "successfully sent" in message.value
        for message in app.success
    )
    assert (
        app.session_state[
            v2_question_generator_ui._SIMILARITY_CHECKED_PATH_KEY
        ]
        == "Root > Child"
    )

    prompt_key = f"{v2_ui._TYPE_ANSWER_KEY_PREFIX}_input_draft"
    expected_prompt = (
        "Kategoria: Child\n"
        "Hierarchia: Root > Child\n"
        "Poziom 1: Root\n"
        "Wylosowany poziom: 2\n"
        "Ocena kategorii: well-known\n"
        "Rozkład klas odpowiedzi: person 60%; place 40%"
    )
    assert app.session_state[prompt_key] == expected_prompt
    assert (
        app.session_state[
            f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
        ]
        == "Default V2 type-answer context"
    )

    context_key = (
        f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_model_context"
    )
    next(
        button
        for button in app.button
        if button.key == f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_toggle_context"
    ).click().run()
    next(
        text_area
        for text_area in app.text_area
        if text_area.key == context_key
    ).set_value("Updated V2 type-answer context")
    app.run()
    next(
        button
        for button in app.button
        if button.key == f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_update_context"
    ).click().run()
    assert load_model_context_history(
        context_history_path
    ).versions[-1].content == "Updated V2 type-answer context"

    next(
        button
        for button in app.button
        if button.key == f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_restore_context"
    ).click().run()
    assert app.session_state[context_key] == "Default V2 type-answer context"

    app.session_state[v2_ui._TYPE_ANSWER_HISTORY_RESTORE_PENDING_KEY] = (
        "Updated V2 type-answer context"
    )
    app.run()
    assert app.session_state[context_key] == "Updated V2 type-answer context"
    next(
        button
        for button in app.button
        if button.key == f"{v2_ui._TYPE_ANSWER_SETTINGS_KEY_PREFIX}_restore_context"
    ).click().run()
    assert app.session_state[context_key] == "Default V2 type-answer context"

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_types"
    ).click().run()
    assert not app.exception
    assert app.session_state[
        v2_ui._TYPE_ANSWER_GENERATED_RESPONSE_KEY
    ] == response_text
    assert any(response_text in block.value for block in app.code)
    assert any(
        button.label == "Draw types and send"
        for button in app.button
    )
    assert not app.session_state[
        v2_ui._TYPE_ANSWER_GENERATION_IN_PROGRESS_KEY
    ]
    assert (
        v2_types_database.load_type_database_entry(
            "ROOT",
            v2_ui._TYPE_DATABASE_PATH,
        )
        is None
    )
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_draw_and_send_types"
    ).click().run()
    assert not app.exception
    assert (
        v2_question_generator_ui._PENDING_TYPES_KEY
        in app.session_state
    )
    assert (
        v2_question_generator_ui._CATEGORY_CONTEXT_KEY
        not in app.session_state
    )
    assert app.session_state.get(
        v2_question_generator_ui._SIMILARITY_CATEGORY_PATH_KEY
    ) == "Root > Child"
    assert (
        app.session_state.get(
            v2_question_generator_ui._SIMILARITY_CHECKED_PATH_KEY
        )
        == "Root > Child"
    )
    next(
        button
        for button in app.button
        if button.label == "Wyślij do agentów generujących pytania"
    ).click().run()
    assert not app.exception
    saved_types = v2_types_database.load_type_database_entry(
        "ROOT",
        v2_ui._TYPE_DATABASE_PATH,
    )
    assert saved_types is not None
    assert saved_types.groups[0].group_name == "People"
    assert saved_types.groups[0].types[0].form == "osoba"
    assert saved_types.category_brief == "Osoby związane z kategorią."
    assert saved_types.avoid == (
        "zbyt niszowe postacie",
        "niejednoznaczne fakty",
    )
    question_prompt = app.session_state[
        f"{v2_question_generator_ui._agent_key_prefix(1)}_input_draft"
    ]
    assert "Kategoria: Child" in question_prompt
    assert "Hierarchia: Root > Child" in question_prompt
    assert "Wylosowany poziom: 2" in question_prompt
    assert "Opis kategorii: Osoby związane z kategorią." in question_prompt
    assert "Unikaj: zbyt niszowe postacie; niejednoznaczne fakty" in question_prompt
    assert "Zakazane odpowiedzi: Ada Lovelace" in question_prompt
    assert "Kształt odpowiedzi: nazwisko lub pełne imię i nazwisko" in question_prompt
    assert model_requests[-1]["input"] == [
        {"role": "user", "content": "Default V2 type-answer context"},
        {"role": "user", "content": expected_prompt},
    ]
    assert (
        app.session_state[f"{v2_ui._TYPE_ANSWER_KEY_PREFIX}_messages"][-1][
            "usage"
        ]["reasoning_tokens"]
        == 2
    )
    assert prompt_history_path.is_file()
    assert any("Token usage" in caption.value for caption in app.caption)

    assert app.session_state[v2_ui._TYPE_ANSWER_DRAWS_KEY][0].group_name == "People"
    assert (
        app.session_state[
            v2_question_generator_ui._CATEGORY_CONTEXT_KEY
        ].domain_id
        == "ROOT"
    )
    assert len(app.session_state[v2_ui._TYPE_ANSWER_DRAWS_KEY]) == 5
    type_log = json.loads(
        v2_ui.TYPE_ANSWER_GENERATION_LOG_PATH.read_text(encoding="utf-8")
    )
    assert type_log["analysis"] == "Osoby dominują w tej kategorii."


def test_v2_draw_and_send_does_not_retry_invalid_types(
    monkeypatch,
    tmp_path,
):
    _isolate_v2_type_answer_files(monkeypatch, tmp_path)
    domains = (Domain("ROOT", None, "Root", "Root", 1, 1),)
    monkeypatch.setattr(v2_ui, "load_domains", lambda: domains)
    monkeypatch.setattr(
        v2_ui,
        "load_answer_type_prompt_context",
        lambda domain_id: v2_data.AnswerTypePromptContext(
            domain_id,
            "Root",
            "open",
            "osoba 100%",
        ),
    )
    responses = [
        '{"analysis":"bad form","category_brief":"Osoby z kategorii.",'
        '"avoid":["postać niszowa","fakt niejednoznaczny"],'
        '"groups":[{"group_name":"People",'
        '"selection_probability":100,"types":[{"type":"Writer",'
        '"form":"unknown","answer_shape":"imię i nazwisko",'
        '"selection_probability":100}]}]}',
    ]
    model_requests = []

    def fake_create_response(**kwargs):
        model_requests.append(kwargs)
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text=responses.pop(0),
            usage=SimpleNamespace(
                input_tokens=8,
                output_tokens=5,
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(free_chat_ui, "load_dotenv", Mock())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    app = AppTest.from_string(
        """
from features.vabanque_engine_v2.ui import render

render()
"""
    ).run()
    assert not app.exception

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_categories"
    ).click().run()
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_send_category_to_type_answer_generator"
    ).click().run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_types"
    ).click().run()
    assert len(model_requests) == 1

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_draw_and_send_types"
    ).click().run()

    assert not app.exception
    assert len(model_requests) == 1
    assert not responses
    assert any(
        "Could not draw types from the generated response" in error.value
        for error in app.error
    )
    assert (
        v2_types_database.load_type_database_entry(
            "ROOT",
            v2_ui._TYPE_DATABASE_PATH,
        )
        is None
    )
    assert (
        v2_question_generator_ui._CATEGORY_CONTEXT_KEY
        not in app.session_state
    )


def _write_calibration_fixture_database(directory: Path) -> Path:
    fixture_path = (
        Path(__file__).parent
        / "fixtures"
        / "calibration_ladders_sample.csv"
    )
    with fixture_path.open(encoding="utf-8", newline="") as source_file:
        rows = list(csv.DictReader(source_file))
    columns = tuple(rows[0])
    database_path = directory / "calibration_ladders.sqlite3"
    quoted_columns = ", ".join(f'"{column}" TEXT' for column in columns)
    placeholders = ", ".join("?" for _ in columns)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            f'CREATE TABLE "Sheet1" ({quoted_columns})'
        )
        connection.executemany(
            f'INSERT INTO "Sheet1" VALUES ({placeholders})',
            [
                tuple(row[column] for column in columns)
                for row in rows
            ],
        )
    return database_path


def test_v2_calibration_sampling_excludes_main_category_and_spreads_roots(
    tmp_path,
):
    database_path = _write_calibration_fixture_database(tmp_path)
    root_ids = {
        "alpha": "ROOT-ALPHA",
        "beta": "ROOT-BETA",
        "gamma": "ROOT-GAMMA",
    }

    sample = v2_calibration_ladders.sample_calibration_references(
        "ROOT-ALPHA",
        sample_size=10,
        database_path=database_path,
        categories_database_path=tmp_path / "unused.sqlite3",
        level1_domain_ids=root_ids,
        rng=Random(12),
    )

    assert len(sample) == 2
    assert all(item.main_category_id != "ROOT-ALPHA" for item in sample)
    assert {item.main_category_id for item in sample} == {
        "ROOT-BETA",
        "ROOT-GAMMA",
    }


def test_v2_question_message_omits_empty_lines_and_limits_previous_details():
    ladder = v2_calibration_ladders.CalibrationReference(
        "ROOT-2",
        "Beta",
        "Inventors",
        ("Known", "Major", "Early", "Dispute", "Rare"),
    )

    first_message = v2_question_generation.build_agent_message(
        1,
        generated_category="Child",
        hierarchy="Root > Child",
        selected_level=2,
        category_brief="A short category description.",
        avoid=("niche facts", "ambiguous answers"),
        perspective=" ",
        answer_type="Writers",
        answer_shape="a person's full name",
        calibration_ladders=(ladder,),
    )
    second_message = v2_question_generation.build_agent_message(
        2,
        generated_category="Child",
        hierarchy="Root > Child",
        selected_level=2,
        category_brief="A short category description.",
        avoid=("niche facts", "ambiguous answers"),
        perspective="",
        answer_type="Writers",
        answer_shape="a person's full name",
        calibration_ladders=(ladder,),
        previous_questions=(
            {
                "topic": "Writers",
                "clue": "A full prior clue",
                "answer": "Ada Lovelace",
            },
        ),
    )

    assert "Perspektywa:" not in first_message
    assert "Kategoria: Child" in first_message
    assert "Hierarchia: Root > Child" in first_message
    assert "Wylosowany poziom: 2" in first_message
    assert (
        f"Głębokość: {v2_question_generation.DEPTH_TEXT[2]}"
        in first_message
    )
    assert "każdy dorosły Polak" in first_message
    assert "Opis kategorii: A short category description." in first_message
    assert "Unikaj: niche facts; ambiguous answers" in first_message
    assert "Zakazane odpowiedzi:" not in first_message
    assert "Kształt odpowiedzi: a person's full name" in first_message
    assert "Poprzednie Pytania:" not in first_message
    assert "Skala odniesienia" in first_message
    assert "- Inventors: 1) Known 2) Major 3) Early 4) Dispute 5) Rare" in first_message
    assert "Perspektywa:" not in second_message
    assert "Poprzednie Pytania:" in second_message
    assert "Ada Lovelace" in second_message
    assert "Writers" in second_message
    assert "A full prior clue" not in second_message

    forbidden_message = v2_question_generation.build_agent_message(
        1,
        generated_category="Child",
        hierarchy="Root > Child",
        selected_level=2,
        category_brief="A short category description.",
        avoid=("niche facts", "ambiguous answers"),
        forbidden_answers=("Ada Lovelace", "Grace Hopper"),
        perspective="People",
        answer_type="Writers",
        answer_shape="a person's full name",
        calibration_ladders=(ladder,),
    )
    message_lines = forbidden_message.splitlines()
    avoid_index = next(
        index for index, line in enumerate(message_lines)
        if line.startswith("Unikaj:")
    )
    assert message_lines[avoid_index + 1] == (
        "Zakazane odpowiedzi: Ada Lovelace; Grace Hopper"
    )


@pytest.mark.parametrize(
    ("hierarchy", "category_name"),
    (
        ("Media > Prasa > Magazyny", "Magazyny"),
        ("Nauki ścisłe > Dzieje Nauki", "Dzieje Nauki"),
    ),
)
def test_v2_question_flow_uses_leaf_as_saved_category_name(
    hierarchy,
    category_name,
):
    flow = v2_question_flow.QuestionFlow(
        hierarchy,
        "Level 1",
        (),
        (),
        (),
    )

    assert flow.category_name == category_name


def test_engine_phase1_descend_defaults_upgrade_existing_sessions():
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine.data import Domain
from features.vabanque_engine import ui as engine1
from features.vabanque_engine_v2 import ui as engine2

domain = Domain("ROOT", None, "Root", "Root", 1, 1)
for engine in (engine1, engine2):
    domain_ids = (domain.domain_id,)
    st.session_state[engine._CATEGORY_IDS_KEY] = domain_ids
    st.session_state[engine._CATEGORY_DEFAULT_WEIGHTS_KEY] = (
        (domain.domain_id, domain.waga),
    )
    st.session_state[engine._WEIGHTS_KEY] = {domain.domain_id: 1.0}
    st.session_state[engine._LEVEL2_PROBABILITIES_KEY] = {
        domain.domain_id: 0.5
    }
    st.session_state[engine._LEVEL3_PROBABILITIES_KEY] = {
        domain.domain_id: 0.8
    }
    for level in (2, 3):
        value = 0.5 if level == 2 else 0.8
        for suffix in ("slider", "input"):
            st.session_state[
                engine._control_key(domain.domain_id, level, suffix)
            ] = value
    if engine is engine1:
        automatic_level2_key = (
            engine._AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY
        )
        automatic_level3_key = (
            engine._AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY
        )
    else:
        automatic_level2_key = engine._AUTOMATIC_LEVEL2_PROBABILITY_KEY
        automatic_level3_key = engine._AUTOMATIC_LEVEL3_PROBABILITY_KEY
    st.session_state[automatic_level2_key] = 0.5
    st.session_state[automatic_level3_key] = 0.8
    engine._initialise_controls((domain,))
    engine._render_automatic_population((domain,), (domain,))
"""
    ).run()

    assert not app.exception
    assert app.session_state[v1_ui._LEVEL2_PROBABILITIES_KEY]["ROOT"] == 1.0
    assert app.session_state[v1_ui._LEVEL3_PROBABILITIES_KEY]["ROOT"] == 0.8
    assert app.session_state[v1_ui._AUTOMATIC_POPULATION_LEVEL2_PROBABILITY_KEY] == 1.0
    assert app.session_state[v1_ui._AUTOMATIC_POPULATION_LEVEL3_PROBABILITY_KEY] == 0.8
    assert app.session_state[v2_ui._LEVEL2_PROBABILITIES_KEY]["ROOT"] == 1.0
    assert app.session_state[v2_ui._LEVEL3_PROBABILITIES_KEY]["ROOT"] == 0.8
    assert app.session_state[v2_ui._AUTOMATIC_LEVEL2_PROBABILITY_KEY] == 1.0
    assert app.session_state[v2_ui._AUTOMATIC_LEVEL3_PROBABILITY_KEY] == 0.8


def test_v2_automatic_type_generation_includes_hierarchy_metadata(
    monkeypatch,
    tmp_path,
):
    requests = []
    response = (
        '{"analysis":"","category_brief":"Description",'
        '"avoid":["first","second"],"groups":[{"group_name":"People",'
        '"selection_probability":100,"types":[{"type":"Writer",'
        '"form":"osoba","answer_shape":"full name",'
        '"selection_probability":100}]}]}'
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "_run_chat_request",
        lambda **kwargs: requests.append(kwargs) or response,
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "append_type_generation_log",
        Mock(),
    )
    context = v2_data.AnswerTypePromptContext(
        "LEAF",
        "Root > Child > Leaf",
        "open",
        "person 100%",
    )

    pool = v2_automatic_population._generate_answer_type_groups(
        context,
        SimpleNamespace(context_message="Type context"),
        tmp_path / "history.json",
        "test-key",
        [],
        [],
    )

    assert requests[0]["prompt"] == (
        "Kategoria: Leaf\n"
        "Hierarchia: Root > Child > Leaf\n"
        "Poziom 1: Root\n"
        "Wylosowany poziom: 3\n"
        "Ocena kategorii: open\n"
        "Rozkład klas odpowiedzi: person 100%"
    )
    assert pool.category_brief == "Description"
    assert pool.avoid == ("first", "second")


def test_automatic_population_adds_saved_category_answers_to_agent_prompts(
    monkeypatch,
    tmp_path,
):
    group = v2_answer_types.GeneratedAnswerTypeGroup(
        "People",
        100,
        (
            v2_answer_types.GeneratedAnswerType(
                "Writer",
                "osoba",
                100,
                "full name",
            ),
        ),
    )
    draws = (
        v2_answer_types.DrawnAnswerType(
            "People",
            "Writer",
            "osoba",
            "full name",
        ),
    ) * 5
    prompts = []
    similar_category = SimilarCategory(
        "Root > Similar Leaf",
        0.9,
        ("Ada Lovelace",),
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "find_similar_categories",
        lambda _category_path: (similar_category,),
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "_generate_answer_type_groups",
        lambda *_args, **_kwargs: SimpleNamespace(
            groups=(group,),
            category_brief="A short brief.",
            avoid=("niche facts",),
        ),
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "save_type_database_entry",
        lambda *_args, **_kwargs: SimpleNamespace(
            groups=(group,),
            category_brief="A short brief.",
            avoid=("niche facts",),
        ),
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "draw_answer_types",
        lambda *_args: draws,
    )
    monkeypatch.setattr(
        v2_automatic_population,
        "sample_calibration_references",
        lambda *_args: (),
    )

    def fake_run_chat_request(**kwargs):
        prompts.append(kwargs["prompt"])
        return '{"clue":"A clue","answer":"An answer"}'

    monkeypatch.setattr(
        v2_automatic_population,
        "_run_chat_request",
        fake_run_chat_request,
    )
    monkeypatch.setattr(v2_automatic_population, "_log_question", Mock())

    result = v2_automatic_population.run_automatic_population(
        domains=(Domain("ROOT", None, "Root", "Root", 1, 1),),
        level1_weights={"ROOT": 1.0},
        level2_probability=1.0,
        level3_probability=1.0,
        type_settings=SimpleNamespace(),
        question_settings=SimpleNamespace(
            instructions="Question system context",
        ),
        previous_questions_mode="answers_only",
        type_prompt_history_path=tmp_path / "type_history.json",
        question_prompt_history_directory=tmp_path,
        type_api_key="test-key",
        question_api_key="test-key",
        set_step=Mock(),
        category_context=v2_data.AnswerTypePromptContext(
            "LEAF",
            "Root > Child > Leaf",
            "open",
            "person 100%",
        ),
        save_to_category_inventory=False,
    )

    assert result.record_id is None
    assert len(prompts) == 5
    assert all(
        "Unikaj: niche facts\nZakazane odpowiedzi: Ada Lovelace" in prompt
        for prompt in prompts
    )


@pytest.mark.parametrize(
    ("content", "message"),
    (
        (
            '{"analysis":"ok","category_brief":"Brief",'
            '"avoid":["one","two"],"groups":[{"group_name":"A",'
            '"selection_probability":50,"types":[{"type":"One",'
            '"form":"osoba","answer_shape":"a person",'
            '"selection_probability":100}]},'
            '{"group_name":"B","selection_probability":40,"types":'
            '[{"type":"Two","form":"miejsce",'
            '"answer_shape":"a place","selection_probability":100}]}]}',
            "must sum to 100",
        ),
        (
            '{"analysis":"ok","category_brief":"Brief",'
            '"avoid":["one","two"],"groups":[{"group_name":"A",'
            '"selection_probability":100,"types":[{"type":"One",'
            '"form":"osoba","answer_shape":"a person",'
            '"selection_probability":60},'
            '{"type":"Two","form":"miejsce",'
            '"answer_shape":"a place","selection_probability":30}]}]}',
            "must sum to 100",
        ),
        (
            '{"analysis":"ok","category_brief":"Brief",'
            '"avoid":["one","two"],"groups":[{"group_name":"A",'
            '"selection_probability":100,"types":[{"type":"One",'
            '"form":"not-a-form","answer_shape":"a thing",'
            '"selection_probability":100}]}]}',
            "15 recognized answer forms",
        ),
        ('{"analysis":"ok","question_types":[]}', "groups list"),
        ("", "valid JSON"),
    ),
)
def test_v2_mode_b_answer_type_parser_rejects_invalid_results(
    content,
    message,
):
    with pytest.raises(ValueError, match=message):
        v2_answer_types.parse_generated_answer_type_pool(content)


def test_v2_mode_b_answer_type_parser_accepts_valid_groups():
    pool = v2_answer_types.parse_generated_answer_type_pool(
        '{"analysis":"ignored","category_brief":"People in this category.",'
        '"avoid":["niche subjects","ambiguous cases"],'
        '"groups":[{"group_name":"People",'
        '"selection_probability":100,"types":[{"type":"Writer",'
        '"form":"osoba","answer_shape":"a full name",'
        '"selection_probability":60},'
        '{"type":"Explorer","form":"osoba",'
        '"answer_shape":"a full name","selection_probability":40}]}]}'
    )

    assert pool.groups == (
        v2_answer_types.GeneratedAnswerTypeGroup(
            "People",
            100,
            (
                v2_answer_types.GeneratedAnswerType(
                    "Writer", "osoba", 60, "a full name"
                ),
                v2_answer_types.GeneratedAnswerType(
                    "Explorer", "osoba", 40, "a full name"
                ),
            ),
        ),
    )
    assert pool.category_brief == "People in this category."
    assert pool.avoid == ("niche subjects", "ambiguous cases")
    assert len(v2_answer_types.ANSWER_TYPE_FORMS) == 15
    assert "ignored" not in repr(pool)


@pytest.mark.parametrize(
    ("field", "message"),
    (
        ("category_brief", "category_brief"),
        ("avoid", "avoid list"),
        ("answer_shape", "answer_shape"),
    ),
)
def test_v2_answer_type_parser_requires_new_metadata(field, message):
    payload = {
        "analysis": "",
        "category_brief": "Description",
        "avoid": ["first", "second"],
        "groups": [
            {
                "group_name": "People",
                "selection_probability": 100,
                "types": [
                    {
                        "type": "Writer",
                        "form": "osoba",
                        "answer_shape": "full name",
                        "selection_probability": 100,
                    }
                ],
            }
        ],
    }
    if field == "answer_shape":
        del payload["groups"][0]["types"][0][field]
    else:
        del payload[field]

    with pytest.raises(ValueError, match=message):
        v2_answer_types.parse_generated_answer_type_pool(
            json.dumps(payload)
        )


def test_v2_draw_uses_group_and_nested_type_probabilities():
    pool = v2_answer_types.parse_generated_answer_type_pool(
        '{"analysis":"ignored","category_brief":"People in this category.",'
        '"avoid":["niche subjects","ambiguous cases"],'
        '"groups":[{"group_name":"People",'
        '"selection_probability":70,"types":[{"type":"Writer",'
        '"form":"osoba","answer_shape":"a full name",'
        '"selection_probability":20},'
        '{"type":"Explorer","form":"osoba",'
        '"answer_shape":"a full name","selection_probability":80}]},'
        '{"group_name":"Places",'
        '"selection_probability":30,"types":[{"type":"City",'
        '"form":"miejsce","answer_shape":"a place name",'
        '"selection_probability":100}]}]}'
    )

    class FixedRandom:
        def __init__(self):
            self.selections = iter((0, -1, -1, 0))
            self.weights = []

        def choices(self, population, *, weights, k):
            assert k == 1
            self.weights.append(tuple(weights))
            return [population[next(self.selections)]]

    random_source = FixedRandom()
    draws = v2_answer_types.draw_answer_types(
        pool.groups,
        2,
        rng=random_source,
    )

    assert draws == (
        v2_answer_types.DrawnAnswerType(
            "People", "Explorer", "osoba", "a full name"
        ),
        v2_answer_types.DrawnAnswerType(
            "Places", "City", "miejsce", "a place name"
        ),
    )
    assert random_source.weights == [(70, 30), (20, 80), (70, 30), (100,)]


def test_v2_type_database_survives_clear_generator(tmp_path):
    database_path = tmp_path / "types_db.json"
    groups = (
        v2_answer_types.GeneratedAnswerTypeGroup(
            "People",
            100,
            (
                v2_answer_types.GeneratedAnswerType("Writer", "osoba", 70),
                v2_answer_types.GeneratedAnswerType("Explorer", "osoba", 30),
            ),
        ),
    )
    entry = v2_types_database.save_type_database_entry(
        "ROOT",
        "Root",
        groups,
        database_path,
    )
    original_database = database_path.read_bytes()
    assert entry.groups[0].selection_probability == 100

    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2.question_generator_ui import clear_generator_state

st.session_state["vabanque_engine_v2_question_generator_category_context"] = "old"
st.session_state["vabanque_engine_v2_question_generator_agent_1_of_5_messages"] = []
clear_generator_state()
"""
    ).run()

    assert not app.exception
    assert (
        "vabanque_engine_v2_question_generator_category_context"
        not in app.session_state
    )
    assert database_path.read_bytes() == original_database
    loaded_entry = v2_types_database.load_type_database_entry(
        "ROOT",
        database_path,
    )
    assert loaded_entry is not None
    assert loaded_entry.groups[0].types[0].form == "osoba"
    assert loaded_entry.category_brief == ""
    assert loaded_entry.avoid == ()


def test_v2_type_database_loads_legacy_records_without_new_metadata(tmp_path):
    database_path = tmp_path / "legacy_types_db.json"
    database_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "categories": {
                    "ROOT": {
                        "domain_path": "Root",
                        "updated_at": "2025-01-01T00:00:00+00:00",
                        "groups": [
                            {
                                "group_name": "People",
                                "selection_probability": 100,
                                "types": [
                                    {
                                        "type": "Writer",
                                        "form": "osoba",
                                        "selection_probability": 100,
                                    }
                                ],
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    entry = v2_types_database.load_type_database_entry(
        "ROOT",
        database_path,
    )

    assert entry is not None
    assert entry.category_brief == ""
    assert entry.avoid == ()
    assert entry.groups[0].types[0].answer_shape == ""


def test_v2_forbidden_answer_step_reloads_after_clear_generator(
    monkeypatch,
):
    roots = (
        Domain("ROOT1", None, "Root One", "Root One", 1, 1),
        Domain("ROOT2", None, "Root Two", "Root Two", 1, 1),
    )
    generated_categories = iter(
        (GeneratedCategory(roots[0]), GeneratedCategory(roots[1]))
    )
    comparison_paths = []

    monkeypatch.setattr(v2_ui, "load_domains", lambda: roots)
    monkeypatch.setattr(
        v2_ui,
        "generate_categories",
        lambda *_args, **_kwargs: (next(generated_categories),),
    )
    monkeypatch.setattr(
        v2_ui,
        "load_answer_type_prompt_context",
        lambda domain_id: v2_data.AnswerTypePromptContext(
            domain_id,
            (
                "Root One > Biology"
                if domain_id == "ROOT1"
                else "Root Two > Geology"
            ),
            "well-known",
            "person 100%",
        ),
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "find_similar_categories",
        lambda category_path: comparison_paths.append(category_path) or (),
    )
    app = AppTest.from_string(
        """
from features.vabanque_engine_v2.ui import render

render()
"""
    ).run()
    assert not app.exception

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_categories"
    ).click().run()
    assert (
        app.session_state[
            v2_question_generator_ui._SIMILARITY_CATEGORY_PATH_KEY
        ]
        == "Root One > Biology"
    )
    assert any(
        expander.label == "Dodaj Zakazane Pytania"
        for expander in app.expander
    )

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_clear_generator"
    ).click().run()
    assert (
        v2_question_generator_ui._SIMILARITY_CATEGORY_PATH_KEY
        not in app.session_state
    )
    assert not any(
        expander.label == "Dodaj Zakazane Pytania"
        for expander in app.expander
    )

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_generate_categories"
    ).click().run()
    assert (
        app.session_state[
            v2_question_generator_ui._SIMILARITY_CATEGORY_PATH_KEY
        ]
        == "Root Two > Geology"
    )
    next(
        button
        for button in app.button
        if button.label == "Porównaj kategorię z istniejącą bazą danych"
    ).click().run()
    assert comparison_paths == ["Root Two > Geology"]
    assert (
        app.session_state[
            v2_question_generator_ui._SIMILARITY_CHECKED_PATH_KEY
        ]
        == "Root Two > Geology"
    )


def test_v2_legacy_saved_types_can_be_queued_for_comparison(
    monkeypatch,
    tmp_path,
):
    database_path = tmp_path / "legacy_types_db.json"
    groups = (
        v2_answer_types.GeneratedAnswerTypeGroup(
            "People",
            100,
            (v2_answer_types.GeneratedAnswerType("Writer", "osoba", 100),),
        ),
    )
    v2_types_database.save_type_database_entry(
        "ROOT",
        "Root",
        groups,
        database_path,
    )
    monkeypatch.setattr(v2_ui, "_TYPE_DATABASE_PATH", database_path)
    app = AppTest.from_string(
        """
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2 import ui

ui._send_category_to_type_answer_generator(
    AnswerTypePromptContext("ROOT", "Root", "open", "person 100%"),
    "ROOT",
)
ui._draw_and_send_types()
"""
    ).run()

    assert not app.exception
    assert v2_ui._TYPE_ANSWER_ERROR_KEY not in app.session_state
    assert len(app.session_state[v2_ui._TYPE_ANSWER_DRAWS_KEY]) == 5
    assert (
        v2_question_generator_ui._PENDING_TYPES_KEY
        in app.session_state
    )


def test_v2_new_category_discards_previous_question_state(monkeypatch):
    sampled_roots = []

    def fake_sample_calibrations(main_category_id):
        sampled_roots.append(main_category_id)
        return (
            v2_calibration_ladders.CalibrationReference(
                f"CAL-{len(sampled_roots)}",
                "Other",
                "Other example",
                ("One", "Two", "Three", "Four", "Five"),
            ),
        )

    monkeypatch.setattr(
        v2_question_generator_ui,
        "sample_calibration_references",
        fake_sample_calibrations,
    )
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerType,
    GeneratedAnswerTypeGroup,
)
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2.question_generator_ui import (
    _agent_key_prefix,
    _agent_message,
    _PREVIOUS_QUESTIONS_KEY_PREFIX,
    _CATEGORY_CONTEXT_KEY,
    _CALIBRATIONS_KEY_PREFIX,
    _TYPE_DRAWS_KEY,
    send_types_to_question_generator,
)

groups = (
    GeneratedAnswerTypeGroup(
        "People",
        100,
        (GeneratedAnswerType("Writer", "osoba", 100),),
    ),
)
draws = (DrawnAnswerType("People", "Writer", "osoba"),) * 5
send_types_to_question_generator(
    AnswerTypePromptContext("OLD-LEAF", "Old category", "high", "person 100"),
    "OLD-ROOT",
    groups,
    draws,
)
st.session_state[_PREVIOUS_QUESTIONS_KEY_PREFIX + "_2"] = (
    {"topic": "Old topic", "answer": "Old answer"},
)
st.session_state[_agent_key_prefix(1) + "_messages"] = [
    {"role": "assistant", "content": "Old category output"}
]
send_types_to_question_generator(
    AnswerTypePromptContext("NEW-LEAF", "New category", "high", "person 100"),
    "NEW-ROOT",
    groups,
    draws,
)
st.session_state["test_new_agent_1_message"] = _agent_message(1)
st.session_state["test_new_agent_2_message"] = _agent_message(2)
st.session_state["test_calibration_ids"] = tuple(
    st.session_state[_CALIBRATIONS_KEY_PREFIX + "_" + str(index)][0].main_category_id
    for index in range(1, 6)
)
"""
    ).run()

    assert not app.exception
    assert app.session_state[
        v2_question_generator_ui._CATEGORY_CONTEXT_KEY
    ].domain_id == "NEW-LEAF"
    for key in ("test_new_agent_1_message", "test_new_agent_2_message"):
        message = app.session_state[key]
        assert "New category" in message
        assert "Old category" not in message
        assert "Old topic" not in message
        assert "Old answer" not in message
    assert (
        v2_question_generator_ui._agent_key_prefix(1) + "_messages"
        not in app.session_state
    )
    assert len(
        app.session_state[v2_question_generator_ui._TYPE_DRAWS_KEY]
    ) == 5
    assert sampled_roots == ["OLD-ROOT"] * 5 + ["NEW-ROOT"] * 5
    assert app.session_state["test_calibration_ids"] == tuple(
        f"CAL-{index}" for index in range(6, 11)
    )


def test_v2_question_agent_uses_shared_system_context_and_logs_question(
    monkeypatch,
    tmp_path,
):
    _isolate_v2_type_answer_files(monkeypatch, tmp_path)
    ladder = v2_calibration_ladders.CalibrationReference(
        "OTHER-ROOT",
        "Other",
        "Other category",
        ("Basic", "Known", "Medium", "Hard", "Expert"),
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "QUESTION_REPETITIONS_PER_AGENT",
        2,
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "sample_calibration_references",
        Mock(return_value=(ladder,)),
    )
    monkeypatch.setattr(
        v2_question_generator_ui,
        "load_answer_class_distribution",
        Mock(return_value={"person": 100.0}),
    )
    model_requests = []

    def fake_create_response(**kwargs):
        model_requests.append(kwargs)
        return SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text='{"clue":"Which writer created this work?",'
            '"answer":"Ada Lovelace"}',
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=8,
                output_tokens_details=SimpleNamespace(reasoning_tokens=1),
            ),
        )

    monkeypatch.setattr(free_chat_ui, "create_response", fake_create_response)
    monkeypatch.setattr(free_chat_ui, "load_dotenv", Mock())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerType,
    GeneratedAnswerTypeGroup,
)
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2.calibration_ladders import CalibrationReference
from features.vabanque_engine_v2 import question_generator_ui as question_ui

st.session_state[question_ui._CATEGORY_CONTEXT_KEY] = AnswerTypePromptContext(
    "LEAF", "Root > Child > Leaf", "high", "person 100"
)
st.session_state[question_ui._MAIN_CATEGORY_ID_KEY] = "ROOT"
st.session_state[question_ui._TYPE_GROUPS_KEY] = (
    GeneratedAnswerTypeGroup(
        "People",
        100,
        (GeneratedAnswerType("person", "osoba", 100),),
    ),
)
st.session_state[question_ui._TYPE_DRAWS_KEY] = (
    DrawnAnswerType("People", "person", "osoba"),
) * 5
st.session_state[question_ui._CALIBRATIONS_KEY_PREFIX + "_1"] = (
    CalibrationReference(
        "OTHER-ROOT",
        "Other",
        "Other category",
        ("Basic", "Known", "Medium", "Hard", "Expert"),
    ),
)
st.session_state[question_ui._SERIES_ID_KEY] = "test-series"
question_ui.render()
"""
    ).run()
    assert not app.exception

    next(
        button
        for button in app.button
        if button.key
        == f"{v2_question_generator_ui._agent_key_prefix(1)}_send"
    ).click().run()

    assert not app.exception
    assert len(model_requests) == 2
    assert all(
        request["instructions"] == "Default V2 question-generator context"
        for request in model_requests
    )
    assert all(
        request["prompt_cache_mode"] == "implicit"
        for request in model_requests
    )
    request = model_requests[0]
    assert request["input"][0]["role"] == "user"
    message = request["input"][0]["content"]
    assert "Kategoria: Leaf" in message
    assert "Hierarchia: Root > Child > Leaf" in message
    assert "Wylosowany poziom: 3" in message
    assert (
        f"Głębokość: {v2_question_generation.DEPTH_TEXT[3]}"
        in message
    )
    assert "Opis kategorii: brak danych" in message
    assert "Unikaj: brak danych" in message
    assert "Perspektywa: People" in message
    assert "Typ Odpowiedzi: person" in message
    assert "Kształt odpowiedzi: brak danych" in message
    assert "Skala odniesienia" in message
    assert "Other category" in message
    assert "Poprzednie Pytania:" not in message
    log_path = v2_question_generator_ui.QUESTION_GENERATION_LOG_PATH
    logged_questions = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(logged_questions) == 2
    logged_question = logged_questions[0]
    assert logged_question["domain_id"] == "LEAF"
    assert logged_question["mode"] == "B"
    assert logged_question["perspective"] == "People"
    assert logged_question["difficulty"] == 1
    assert logged_question["calibration_domain_ids"] == ["OTHER-ROOT"]
    assert logged_question["answer"] == "Ada Lovelace"


def test_custom_category_question_log_uses_its_embedded_distribution(
    monkeypatch,
    tmp_path,
):
    log_path = tmp_path / "custom-question-log.jsonl"
    monkeypatch.setattr(
        v2_question_generator_ui,
        "QUESTION_GENERATION_LOG_PATH",
        log_path,
    )
    distribution_loader = Mock(side_effect=AssertionError("database lookup"))
    monkeypatch.setattr(
        v2_question_generator_ui,
        "load_answer_class_distribution",
        distribution_loader,
    )
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine_v2.answer_types import DrawnAnswerType
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2.question_generator_ui import (
    _CATEGORY_CONTEXT_KEY,
    _TYPE_DRAWS_KEY,
    _handle_agent_response,
)

st.session_state[_CATEGORY_CONTEXT_KEY] = AnswerTypePromptContext(
    "CUSTOM-LEAF",
    "Nauki przyrodnicze > Biologia > Ptaki",
    "średnia",
    "organizm (gatunek) 100",
    (("organizm (gatunek)", 100),),
)
st.session_state[_TYPE_DRAWS_KEY] = (
    DrawnAnswerType("Birds", "organizm (gatunek)", "organizm (gatunek)"),
) * 5
_handle_agent_response(1, '{"clue":"This bird migrates south.",'
    '"answer":"Swallow"}')
"""
    ).run()

    assert not app.exception
    distribution_loader.assert_not_called()
    logged_question = json.loads(log_path.read_text(encoding="utf-8"))
    assert logged_question["domain_id"] == "CUSTOM-LEAF"
    assert logged_question["answer_class"] == "organizm (gatunek)"


def test_v2_question_generator_context_can_be_updated_and_restored(
    monkeypatch,
    tmp_path,
):
    _isolate_v2_type_answer_files(monkeypatch, tmp_path)
    history_path = (
        v2_question_generator_ui.QUESTION_GENERATOR_CONTEXT_HISTORY_PATH
    )
    app = AppTest.from_string(
        """
from features.vabanque_engine_v2.question_generator_ui import render

render()
"""
    ).run()
    assert not app.exception

    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_question_generator_toggle_context"
    ).click().run()
    context_key = (
        "vabanque_engine_v2_question_generator_model_context"
    )
    next(
        text_area
        for text_area in app.text_area
        if text_area.key == context_key
    ).set_value("Updated question-generator context")
    app.run()
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_question_generator_update_context"
    ).click().run()

    assert (
        load_model_context_history(history_path).versions[-1].content
        == "Updated question-generator context"
    )
    next(
        button
        for button in app.button
        if button.key
        == "vabanque_engine_v2_question_generator_restore_context"
    ).click().run()
    assert app.session_state[context_key] == (
        "Default V2 question-generator context"
    )


def test_v2_answer_class_report_flags_threshold_and_unmapped_types():
    report = build_report(
        [
            {"domain_id": "ROOT", "answer_class": "person"},
            {"domain_id": "ROOT", "answer_type": "person"},
            {"domain_id": "ROOT", "answer_class": "person"},
            {"domain_id": "ROOT", "answer_type": "place"},
            {"domain_id": "ROOT", "answer_type": "specialist type"},
            {"domain_id": "OTHER", "answer_type": "place"},
        ],
        {"person": 50.0, "place": 50.0},
        "ROOT",
        threshold_percentage_points=20.0,
    )

    assert "Questions logged: 5" in report
    assert "Classified: 4" in report
    assert "Unclassified: 1" in report
    assert "person | 50.0% | 75.0% | +25.0 | EXCEEDED" in report
    assert "place | 50.0% | 25.0% | -25.0 | EXCEEDED" in report
    empty_report = build_report([], {"person": 100.0}, "ROOT")
    assert "person | 100.0% | n/a | n/a | unavailable" in empty_report


def test_v2_page_is_registered_under_engines(monkeypatch, tmp_path):
    _isolate_v2_type_answer_files(monkeypatch, tmp_path)
    domains = (
        Domain("ROOT", None, "Root", "Root", 1, 1),
    )
    monkeypatch.setattr(v2_ui, "load_domains", lambda: domains)

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/vabanque_engine_v2.py")
        .run()
    )

    assert not app.exception
    assert app.title[0].value == "Vabanque Engine v2"
    app.switch_page("pages/vabanque_saved_categories.py").run()
    assert not app.exception
    assert app.title[0].value == "Saved Category Inventory"
    app.switch_page("pages/vabanque_saved_rounds.py").run()
    assert not app.exception
    assert app.title[0].value == "Saved Rounds inventory"


def test_v2_batch_population_uses_per_hierarchy_settings_and_keeps_successes(
    monkeypatch,
):
    calls = []

    def fake_run_automatic_population(**kwargs):
        calls.append(kwargs)
        if kwargs["level1_weights"]["ROOT2"] == 1.0:
            raise ValueError("simulated category failure")
        return v2_ui.AutomaticPopulationResult(
            category="Generated category",
            level_1_hierarchy="Root One",
            record_id=73,
            graph_dot="",
            token_usage=(),
            warnings=(),
            duration_seconds=2.0,
        )

    monkeypatch.setattr(v2_ui, "load_dotenv", Mock())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        v2_ui,
        "run_automatic_population",
        fake_run_automatic_population,
    )
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2 import ui
from features.vabanque_engine_v2.ui import _render_batch_population

if ui._BATCH_DESCEND_PROBABILITY_DEFAULT_VERSION_KEY not in st.session_state:
    for domain_id in ("ROOT1", "ROOT2"):
        previous_value = 0.5 if domain_id == "ROOT1" else 0.8
        st.session_state[
            f"{ui._BATCH_LEVEL2_PROBABILITY_KEY_PREFIX}_{domain_id}"
        ] = previous_value
        st.session_state[
            f"{ui._BATCH_LEVEL3_PROBABILITY_KEY_PREFIX}_{domain_id}"
        ] = previous_value

domains = (
    Domain("ROOT1", None, "Root One", "Root One", 1, 1),
    Domain("CHILD1", "ROOT1", "Child One", "Root One > Child", 2, 1),
    Domain("LEAF1", "CHILD1", "Leaf One", "Root One > Child > Leaf", 3, 1),
    Domain("ROOT2", None, "Root Two", "Root Two", 1, 1),
    Domain("CHILD2", "ROOT2", "Child Two", "Root Two > Child", 2, 1),
    Domain("LEAF2", "CHILD2", "Leaf Two", "Root Two > Child > Leaf", 3, 1),
)
_render_batch_population(domains, (domains[0], domains[3]))
"""
    ).run()

    assert app.selectbox[0].value == "low"
    app.selectbox[0].set_value("high").run()
    app.multiselect[0].set_value(["ROOT1", "ROOT2"]).run()
    for key in (
        "vabanque_engine_v2_batch_level2_probability_ROOT1",
        "vabanque_engine_v2_batch_level3_probability_ROOT1",
    ):
        assert next(slider for slider in app.slider if slider.key == key).value == 1.0
    for key in (
        "vabanque_engine_v2_batch_level2_probability_ROOT2",
        "vabanque_engine_v2_batch_level3_probability_ROOT2",
    ):
        assert next(slider for slider in app.slider if slider.key == key).value == 0.8
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_batch_level2_probability_ROOT1"
    ).set_value(0.2).run()
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_batch_level3_probability_ROOT1"
    ).set_value(0.3).run()
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_batch_level2_probability_ROOT2"
    ).set_value(0.7).run()
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_batch_level3_probability_ROOT2"
    ).set_value(0.8).run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_batch_generate"
    ).click().run()

    assert not app.exception
    assert len(calls) == 2
    assert calls[0]["level1_weights"] == {"ROOT1": 1.0, "ROOT2": 0.0}
    assert calls[0]["level2_probability"] == pytest.approx(0.2)
    assert calls[0]["level3_probability"] == pytest.approx(0.3)
    assert calls[0]["type_settings"].reasoning_effort == "high"
    assert calls[0]["question_settings"].reasoning_effort == "high"
    assert calls[1]["level1_weights"] == {"ROOT1": 0.0, "ROOT2": 1.0}
    assert calls[1]["level2_probability"] == pytest.approx(0.7)
    assert calls[1]["level3_probability"] == pytest.approx(0.8)
    assert calls[1]["type_settings"].reasoning_effort == "high"
    assert calls[1]["question_settings"].reasoning_effort == "high"
    assert len(app.session_state[v2_ui._BATCH_RESULTS_KEY]) == 1
    assert app.session_state[v2_ui._BATCH_RESULTS_KEY][0].record_id == 73
    assert app.session_state[v2_ui._BATCH_FAILURES_KEY] == (
        (
            "Root Two",
            "Generating Category failed: simulated category failure",
        ),
    )


def test_automatic_population_uses_selected_reasoning_level(monkeypatch):
    calls = []

    def fake_run_automatic_population(**kwargs):
        calls.append(kwargs)
        return v2_ui.AutomaticPopulationResult(
            category="Generated category",
            level_1_hierarchy="Root",
            record_id=73,
            graph_dot="",
            token_usage=(),
            warnings=(),
            duration_seconds=2.0,
        )

    monkeypatch.setattr(v2_ui, "load_dotenv", Mock())
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        v2_ui,
        "run_automatic_population",
        fake_run_automatic_population,
    )
    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2.ui import _render_automatic_population

domains = (Domain("ROOT", None, "Root", "Root", 1, 1),)
st.session_state["vabanque_engine_v2_level1_weights"] = {"ROOT": 1.0}
_render_automatic_population(domains, domains)
"""
    ).run()

    reasoning_selector = next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == v2_ui._AUTOMATIC_REASONING_EFFORT_KEY
    )
    assert reasoning_selector.value == "low"
    reasoning_selector.set_value("medium").run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_automatic_population_generate"
    ).click().run()

    assert not app.exception
    assert len(calls) == 1
    assert calls[0]["type_settings"].reasoning_effort == "medium"
    assert calls[0]["question_settings"].reasoning_effort == "medium"
