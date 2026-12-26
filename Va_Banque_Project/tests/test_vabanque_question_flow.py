import csv
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from features.vabanque_engine.answer_types import AnswerTypeGroup
from features.vabanque_engine import ui as vabanque_ui
from features.vabanque_engine.question_flow import (
    GeneratedQuestion,
    QuestionFlow,
    build_question_graph_dot,
    parse_generated_question,
)
from features.vabanque_engine.saved_categories import (
    CSV_HEADERS,
    ForbiddenCategoryRecord,
    load_saved_categories,
    save_category,
)


QUESTIONS = tuple(
    GeneratedQuestion(
        clue=f"Clue {level}",
        answer=f"Answer {level}",
    )
    for level in range(1, 6)
)


def test_parse_generated_question_requires_clue_and_answer():
    assert parse_generated_question(
        '{"clue":"A clue","answer":"An answer"}',
        3,
    ) == GeneratedQuestion("A clue", "An answer")

    with pytest.raises(ValueError, match="Question 3/5 response"):
        parse_generated_question('{"clue":"Missing answer"}', 3)


def test_question_graph_has_dynamic_type_groups_and_five_question_nodes():
    flow = QuestionFlow(
        original_category="Initial category",
        level_1_hierarchy="Level one",
        category="Question category",
        tweaker_performed=False,
        question_type_groups=(
            AnswerTypeGroup("People", 0.4, ("Actor", "Writer")),
            AnswerTypeGroup("Places", 0.3, ("City",)),
            AnswerTypeGroup("Dates", 0.3, ("Year",)),
        ),
        answer_types=("Actor", "City", "Year", "Writer", "Actor"),
        questions=QUESTIONS,
    )

    graph = build_question_graph_dot(flow)

    assert "type_group_3" in graph
    assert "tweaker -> type_group_1;" in graph
    assert "tweaker -> type_group_3;" in graph
    assert "type_group_2 -> drawn_types;" in graph
    assert "drawn_types -> question_5;" in graph
    assert "tailport=e, headport=w" in graph
    assert "Category: Question category" in graph
    assert "Question type: Actor" in graph
    assert "Clue: Clue 1" in graph
    assert "Correct answer: Answer 5" in graph


def test_question_graph_represents_twister_bypassing_answer_types():
    flow = QuestionFlow(
        original_category="Initial category",
        level_1_hierarchy="Level one",
        category="Twisted category",
        tweaker_performed=True,
        question_type_groups=(),
        answer_types=None,
        questions=QUESTIONS,
    )

    graph = build_question_graph_dot(flow)

    assert "Tweaker: performed" in graph
    assert "Tweaked category: Twisted category" in graph
    assert "Type generation bypassed" in graph
    assert "Not drawn (category twist applied)" in graph


def test_save_category_writes_level_columns_and_matching_csv_export(tmp_path):
    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"

    record_id = save_category(
        "A generated category",
        "Level one",
        QUESTIONS,
        database_path=database_path,
        csv_path=csv_path,
    )

    assert record_id == 1
    with sqlite3.connect(database_path) as connection:
        columns = tuple(
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(saved_categories)"
            )
        )
        row = connection.execute(
            "SELECT category, level_1_hierarchy, question_1, question_5 "
            "FROM saved_categories WHERE id = ?",
            (record_id,),
        ).fetchone()

    assert columns == CSV_HEADERS
    assert not any("round" in column.casefold() for column in columns)
    assert row[:2] == ("A generated category", "Level one")
    assert json.loads(row[2]) == {"clue": "Clue 1", "answer": "Answer 1"}
    assert json.loads(row[3]) == {"clue": "Clue 5", "answer": "Answer 5"}

    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        exported_rows = list(csv.reader(csv_file))
    assert tuple(exported_rows[0]) == CSV_HEADERS
    assert exported_rows[1][1:3] == ["A generated category", "Level one"]
    assert json.loads(exported_rows[1][3]) == {
        "clue": "Clue 1",
        "answer": "Answer 1",
    }
    saved_records = load_saved_categories(database_path)
    assert len(saved_records) == 1
    assert saved_records[0].category == "A generated category"
    assert saved_records[0].questions == QUESTIONS


def test_save_category_persists_token_usage_and_cost(tmp_path):
    from services.ai import GPT_6_LUNA_MODEL

    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"
    usage = (
        {
            "model": GPT_6_LUNA_MODEL,
            "input_tokens": 100,
            "cached_input_tokens": 10,
            "cache_write_tokens": 5,
            "output_tokens": 20,
            "reasoning_tokens": 4,
        },
    )
    forbidden_categories = (
        ForbiddenCategoryRecord(
            category_path="Earlier category > Specific topic",
            similarity=0.875,
            answers=("Earlier answer", "Another answer"),
        ),
    )

    record_id = save_category(
        "A generated category",
        "Level one",
        QUESTIONS,
        token_usage=usage,
        forbidden_categories=forbidden_categories,
        database_path=database_path,
        csv_path=csv_path,
    )

    saved_record = load_saved_categories(database_path)[0]
    assert saved_record.record_id == record_id
    assert saved_record.token_usage_summary.input_tokens == 100
    assert saved_record.token_usage_summary.output_tokens == 20
    assert saved_record.token_usage_summary.reasoning_tokens == 4
    assert saved_record.token_usage_summary.gpt_6_luna_cost_usd == (
        saved_record.token_usage[0]["cost_usd"]
    )
    assert saved_record.token_usage_summary.gpt_6_luna_cost_usd > 0
    assert saved_record.forbidden_categories == forbidden_categories

    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        exported_record = next(csv.DictReader(csv_file))
    assert exported_record["input_tokens"] == "100"
    assert float(exported_record["gpt_6_luna_cost_usd"]) > 0
    assert json.loads(exported_record["token_usage_json"])[0]["cost_usd"] > 0
    assert json.loads(exported_record["forbidden_categories_json"]) == [
        {
            "category_path": "Earlier category > Specific topic",
            "similarity": 0.875,
            "answers": ["Earlier answer", "Another answer"],
        }
    ]


def test_save_category_uses_deepest_hierarchy_name(tmp_path):
    database_path = tmp_path / "saved_categories.sqlite3"
    csv_path = tmp_path / "saved_categories.csv"

    record_id = save_category(
        "Polska > Ustrój Polski > Urzędy",
        "Polska",
        QUESTIONS,
        database_path=database_path,
        csv_path=csv_path,
    )

    saved_record = load_saved_categories(database_path)[0]
    assert saved_record.record_id == record_id
    assert saved_record.category == "Urzędy"

    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        exported_rows = list(csv.DictReader(csv_file))
    assert exported_rows[0]["category"] == "Urzędy"


def test_load_saved_categories_returns_empty_for_uninitialized_database(
    tmp_path,
):
    assert load_saved_categories(tmp_path / "not_created.sqlite3") == ()


def test_save_category_rejects_incomplete_question_lists(tmp_path):
    with pytest.raises(ValueError, match="Exactly five questions"):
        save_category(
            "A category",
            "Level one",
            QUESTIONS[:4],
            database_path=tmp_path / "saved.sqlite3",
            csv_path=tmp_path / "saved.csv",
        )


def test_question_flow_controls_generate_graph_and_clear_workflow(monkeypatch):
    saved_categories = []

    def fake_save_category(
        category,
        level_1_hierarchy,
        questions,
        **_kwargs,
    ):
        saved_categories.append((category, level_1_hierarchy, questions))
        return 42

    monkeypatch.setattr(vabanque_ui, "save_category", fake_save_category)
    app = AppTest.from_string(
        """
import json
import streamlit as st
from features.vabanque_engine.answer_types import AnswerTypeGroup
from features.vabanque_engine.ui import (
    _question_key_prefix,
    _render_automatic_population,
    _render_question_flow_controls,
)

if not st.session_state.get("test_flow_initialized"):
    st.session_state["test_flow_initialized"] = True
    st.session_state["vabanque_engine_category_tweaker_input_category_context"] = (
        "Original category",
        "Level one",
    )
    st.session_state["vabanque_engine_provided_category_context"] = (
        "Final category",
        "Level one",
    )
    st.session_state["vabanque_engine_category_tweaker_outcome"] = "no_twist"
    st.session_state["vabanque_engine_provided_answer_type_groups"] = (
        AnswerTypeGroup("Entities", 1.0, ("Person", "Place")),
    )
    st.session_state["vabanque_engine_provided_answer_types"] = (
        "Person",
        "Place",
        "Person",
        "Place",
        "Person",
    )
    st.session_state["vabanque_engine_generated_categories"] = ("old draw",)
    st.session_state["vabanque_engine_level1_weights"] = {"A": 1.0}
    st.session_state["vabanque_category_tweaker_messages"] = [
        {
            "role": "assistant",
            "usage": {
                "input_tokens": 1,
                "output_tokens": 2,
                "reasoning_tokens": 1,
            },
        }
    ]
    st.session_state["vabanque_type_answers_generator_messages"] = [
        {
            "role": "assistant",
            "usage": {
                "input_tokens": 3,
                "output_tokens": 4,
                "reasoning_tokens": 2,
            },
        }
    ]
    for question_number in range(1, 6):
        prefix = _question_key_prefix(question_number)
        st.session_state[f"{prefix}_messages"] = [
            {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "clue": f"Clue {question_number}",
                        "answer": f"Answer {question_number}",
                    }
                ),
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 20,
                    "reasoning_tokens": 5,
                },
            }
        ]

_render_question_flow_controls()
_render_automatic_population((), ())
"""
    ).run()

    assert not app.exception
    assert any(button.label == "Save Category" for button in app.button)
    next(
        button
        for button in app.button
        if button.label == "Save Category"
    ).click().run()

    assert not app.exception
    assert saved_categories == [
        (
            "Final category",
            "Level one",
            QUESTIONS,
        )
    ]
    next(
        button
        for button in app.button
        if button.label == "Generate question flow"
    ).click().run()

    assert not app.exception
    graph = app.session_state["vabanque_engine_question_graph_dot"]
    assert "drawn_types -> question_5;" in graph
    assert app.get("graphviz_chart")
    assert any(metric.value == "160" for metric in app.metric)
    assert any(
        "Input: 54 · Output: 106 · Reasoning: 28" in caption.value
        for caption in app.caption
    )

    next(
        button
        for button in app.button
        if button.label == "Clear generator"
    ).click().run()

    assert not app.exception
    assert "vabanque_engine_generated_categories" not in app.session_state
    assert "vabanque_engine_question_graph_dot" not in app.session_state
    assert "vabanque_question_generation_gpt_messages" not in app.session_state
    assert "vabanque_engine_level1_weights" in app.session_state
    assert not any(button.label == "Save Category" for button in app.button)


def test_automatic_population_runs_agents_in_order_and_saves_category(
    monkeypatch,
):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    api_calls = []
    recorded_prompts = []
    saved_categories = []
    sample_hierarchies = []
    calibration_draws = []
    responses = [
        '{"groups":[{"name":"Entities","probability":1.0,"types":["Person"]}]}',
        *(
            json.dumps(
                {"clue": f"Clue {question}", "answer": f"Answer {question}"}
            )
            for question in range(1, 6)
        ),
    ]

    def fake_create_response(**kwargs):
        response_index = len(api_calls)
        api_calls.append(kwargs)
        return SimpleNamespace(
            status="completed",
            output_text=responses[response_index],
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=20,
                output_tokens_details=SimpleNamespace(reasoning_tokens=5),
            ),
            incomplete_details=None,
        )

    def fake_save_category(
        category,
        level_1_hierarchy,
        questions,
        **_kwargs,
    ):
        saved_categories.append((category, level_1_hierarchy, questions))
        return 73

    def fake_record_prompt(prompt, history_path):
        recorded_prompts.append((prompt, history_path))
        return SimpleNamespace(prompt_id=str(len(recorded_prompts)))

    monkeypatch.setattr(vabanque_ui, "create_response", fake_create_response)
    monkeypatch.setattr(
        vabanque_ui,
        "record_prompt",
        fake_record_prompt,
    )
    saved_prompt_responses = Mock()
    monkeypatch.setattr(vabanque_ui, "save_prompt_response", saved_prompt_responses)
    monkeypatch.setattr(vabanque_ui, "save_category", fake_save_category)
    monkeypatch.setattr(vabanque_ui, "load_dotenv", Mock(return_value=False))
    monkeypatch.setattr(
        vabanque_ui,
        "sample_calibration_ladders",
        lambda hierarchy: (
            sample_hierarchies.append(hierarchy)
            or calibration_draws.append(len(calibration_draws) + 1)
            or (
                SimpleNamespace(
                    as_prompt_value=lambda draw=calibration_draws[-1]: {
                        "sample": draw,
                        "hierarchy": hierarchy,
                    }
                ),
            )
        ),
    )

    app = AppTest.from_string(
        """
import streamlit as st
from features.vabanque_engine.data import Domain
from features.vabanque_engine.ui import (
    _run_automatic_population,
    _has_question_agent_conversation,
)

domains = (
    Domain("ROOT", None, "Root", "Root", 1, 1),
    Domain("CHILD", "ROOT", "Child", "Root > Child", 2, 1),
    Domain("LEAF", "CHILD", "Leaf", "Root > Child > Leaf", 3, 1),
)
st.session_state["vabanque_engine_level1_weights"] = {"ROOT": 1.0}
st.session_state[
    "vabanque_engine_automatic_population_level1_mode"
] = "current"
st.session_state[
    "vabanque_engine_automatic_population_level2_probability"
] = 1.0
st.session_state[
    "vabanque_engine_automatic_population_level3_probability"
] = 1.0
for prefix in (
    "vabanque_type_answers_generator_settings",
    "vabanque_question_generation_gpt",
):
    st.session_state[f"{prefix}_model"] = "test-model"
    st.session_state[f"{prefix}_max_tokens"] = 1000
    st.session_state[f"{prefix}_reasoning_effort"] = "low"
    st.session_state[f"{prefix}_verbosity"] = "low"
    st.session_state[f"{prefix}_instructions"] = ""
    st.session_state[f"{prefix}_model_context"] = "Test context"

manual_prefixes = (
    "vabanque_category_tweaker",
    "vabanque_type_answers_generator",
    "vabanque_question_generation_gpt",
    "vabanque_question_generation_gpt_2",
    "vabanque_question_generation_gpt_3",
    "vabanque_question_generation_gpt_4",
    "vabanque_question_generation_gpt_5",
)
for prefix in manual_prefixes:
    st.session_state[f"{prefix}_messages"] = [
        {"role": "assistant", "content": "Existing manual response"}
    ]

if not st.session_state.get("automatic_population_test_complete"):
    for prefix in manual_prefixes:
        st.text_area("Message", key=f"{prefix}_input_draft")

    _run_automatic_population(domains, (domains[0],), st.empty())
    st.session_state["question_expander_should_be_open"] = (
        _has_question_agent_conversation()
    )
    st.session_state["automatic_population_test_complete"] = True
else:
    for prefix in manual_prefixes:
        st.text_area("Message", key=f"{prefix}_input_draft")
"""
    ).run()

    assert not app.exception
    assert len(api_calls) == 6
    assert len(recorded_prompts) == 6
    assert saved_prompt_responses.call_count == 6
    assert len(sample_hierarchies) == 5
    assert calibration_draws == [1, 2, 3, 4, 5]
    assert set(sample_hierarchies) == {"Root"}
    assert "Leaf" in api_calls[0]["input"][-1]["content"]
    assert "Person" in api_calls[1]["input"][-1]["content"]
    assert '"sample": 1' in api_calls[1]["input"][-1]["content"]
    assert "Clue 1" in api_calls[2]["input"][-1]["content"]
    assert '"sample": 2' in api_calls[2]["input"][-1]["content"]
    assert saved_categories == [("Leaf", "Root", QUESTIONS)]
    assert app.session_state[
        "vabanque_engine_automatic_population_saved"
    ]
    assert "record 73" in app.session_state[
        "vabanque_engine_automatic_population_status"
    ]
    assert "question_5" in app.session_state[
        "vabanque_engine_automatic_population_graph_dot"
    ]
    assert "vabanque_engine_question_graph_dot" not in app.session_state
    assert len(
        app.session_state[
            "vabanque_engine_automatic_population_token_usage"
        ]
    ) == 6
    assert app.session_state["question_expander_should_be_open"] is False
    assert all(
        app.session_state[f"{prefix}_messages"]
        == [{"role": "assistant", "content": "Existing manual response"}]
        for prefix in (
            "vabanque_category_tweaker",
            "vabanque_type_answers_generator",
            "vabanque_question_generation_gpt",
            "vabanque_question_generation_gpt_2",
            "vabanque_question_generation_gpt_3",
            "vabanque_question_generation_gpt_4",
            "vabanque_question_generation_gpt_5",
        )
    )
    app.run()
    assert not app.exception
    assert app.session_state[
        "vabanque_question_generation_gpt_input_draft"
    ] == ""
    assert app.session_state[
        "vabanque_question_generation_gpt_2_input_draft"
    ] == ""


def test_automatic_population_controls_show_success_and_elapsed_time(
    monkeypatch,
):
    def fake_run_automatic_population(
        domains,
        level1_domains,
        progress_display,
    ):
        assert domains[0].domain_name == "Root"
        assert level1_domains == domains
        progress_display.info("Generating Category...")
        vabanque_ui.st.session_state[
            "vabanque_engine_automatic_population_status"
        ] = "Category successfully generated and saved to inventory."
        vabanque_ui.st.session_state[
            "vabanque_engine_automatic_population_duration"
        ] = 12.0
        vabanque_ui.st.session_state[
            "vabanque_engine_automatic_population_graph_dot"
        ] = "digraph { category -> question; }"
        vabanque_ui.st.session_state[
            "vabanque_engine_automatic_population_token_usage"
        ] = [
            {
                "input_tokens": 1,
                "output_tokens": 2,
                "reasoning_tokens": 1,
            },
        ]

    monkeypatch.setattr(
        vabanque_ui,
        "_run_automatic_population",
        fake_run_automatic_population,
    )
    app = AppTest.from_string(
        """
from features.vabanque_engine.data import Domain
from features.vabanque_engine.ui import _render_automatic_population

domains = (Domain("ROOT", None, "Root", "Root", 1),)
_render_automatic_population(domains, domains)
"""
    ).run()

    assert not app.exception
    assert any(box.label == "Automatic Population" for box in app.expander)
    assert any(
        control.label == "Level 1 category weighting"
        for control in app.selectbox
    )
    next(
        button
        for button in app.button
        if button.label == "Generate Category"
    ).click().run()

    assert not app.exception
    assert any(
        "successfully generated" in message.value
        for message in app.success
    )
    assert any(
        "Processing time: 00:00:12" in caption.value
        for caption in app.caption
    )
    assert app.get("graphviz_chart")
    assert any(metric.value == "3" for metric in app.metric)
    assert any(
        "Input: 1 · Output: 2 · Reasoning: 1" in caption.value
        for caption in app.caption
    )
    assert any(button.label == "Clear generator" for button in app.button)


def test_saved_category_inventory_opens_category_details_in_dialog(
    monkeypatch,
    tmp_path,
):
    database_path = tmp_path / "saved_categories.sqlite3"
    save_category(
        "Inventory category",
        "Inventory hierarchy",
        QUESTIONS,
        database_path=database_path,
        csv_path=tmp_path / "saved_categories.csv",
    )
    monkeypatch.setattr(
        vabanque_ui,
        "load_saved_categories",
        lambda: load_saved_categories(database_path),
    )
    app = AppTest.from_string(
        """
from features.vabanque_engine.ui import _render_saved_category_inventory

_render_saved_category_inventory()
"""
    ).run()

    assert not app.exception
    assert any(
        expander.label == "Saved Category Inventory"
        for expander in app.expander
    )
    next(
        button
        for button in app.button
        if button.label == "1. Inventory category"
    ).click().run()
    assert not app.exception
    assert any(
        "Clue: Clue 1" == markdown.value
        for markdown in app.markdown
    )
    assert any(
        "Correct answer: Answer 5" == markdown.value
        for markdown in app.markdown
    )
