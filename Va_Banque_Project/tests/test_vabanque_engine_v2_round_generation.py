import csv
import json
import sqlite3
from types import SimpleNamespace

from services.ai import GPT_6_LUNA_MODEL
from streamlit.testing.v1 import AppTest

from features.vabanque_engine.data import Domain
from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.question_flow import GeneratedQuestion
from features.vabanque_engine.generation import GeneratedCategory
from features.vabanque_engine.saved_categories import ForbiddenCategoryRecord
from features.vabanque_engine_v2 import round_generation
from features.vabanque_engine_v2.automatic_population import (
    AutomaticPopulationResult,
)
from features.vabanque_engine_v2.data import AnswerTypePromptContext
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundCategory,
    load_saved_rounds,
    save_round,
)


def _questions() -> tuple[GeneratedQuestion, ...]:
    return tuple(
        GeneratedQuestion(
            clue=f"Clue {question_number}",
            answer=f"Answer {question_number}",
        )
        for question_number in range(1, 6)
    )


def _saved_categories() -> tuple[SavedRoundCategory, ...]:
    return tuple(
        SavedRoundCategory(
            category=f"Category {category_number}",
            level_1_hierarchy=f"Root {category_number}",
            questions=_questions(),
            token_usage=(
                {
                    "model": GPT_6_LUNA_MODEL,
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "reasoning_tokens": 10,
                    "cached_input_tokens": 0,
                    "cache_write_tokens": 0,
                    "output_token_limit": 1500,
                },
            ),
            forbidden_categories=(
                ForbiddenCategoryRecord(
                    category_path=f"Earlier root > Earlier category "
                    f"{category_number}",
                    similarity=0.812,
                    answers=(f"Earlier answer {category_number}",),
                ),
            ),
        )
        for category_number in range(1, 7)
    )


def _settings() -> OpenAIChatSettings:
    return OpenAIChatSettings(
        model="gpt-4o-mini",
        max_output_tokens=1500,
        reasoning_effort="low",
        verbosity="medium",
        instructions="",
        context_message="context",
    )


def test_saved_rounds_round_trip_and_csv_export(tmp_path):
    database_path = tmp_path / "rounds.sqlite3"
    csv_path = tmp_path / "rounds.csv"

    record_id = save_round(
        _saved_categories(),
        database_path=database_path,
        csv_path=csv_path,
    )

    records = load_saved_rounds(database_path)
    assert len(records) == 1
    assert records[0].record_id == record_id
    assert len(records[0].categories) == 6
    assert len(records[0].categories[0].questions) == 5
    assert records[0].categories[0].questions[0] == GeneratedQuestion(
        clue="Clue 1",
        answer="Answer 1",
    )
    summary = records[0].token_usage_summary
    assert summary.input_tokens == 600
    assert summary.output_tokens == 300
    assert summary.reasoning_tokens == 60
    assert summary.gpt_6_luna_cost_usd is not None
    assert records[0].categories[0].token_usage[0]["cost_usd"] > 0
    assert records[0].categories[0].forbidden_categories == (
        ForbiddenCategoryRecord(
            category_path="Earlier root > Earlier category 1",
            similarity=0.812,
            answers=("Earlier answer 1",),
        ),
    )
    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        rows = list(csv.reader(csv_file))
    assert len(rows) == 7
    assert rows[0][0:5] == [
        "round_id",
        "saved_at",
        "category_position",
        "category",
        "level_1_hierarchy",
    ]
    assert rows[0][-6:] == [
        "input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "gpt_6_luna_cost_usd",
        "token_usage_json",
        "forbidden_categories_json",
    ]


def test_saved_round_requires_six_categories(tmp_path):
    try:
        save_round(
            _saved_categories()[:-1],
            database_path=tmp_path / "rounds.sqlite3",
            csv_path=tmp_path / "rounds.csv",
        )
    except ValueError as error:
        assert "exactly six" in str(error)
    else:
        raise AssertionError("Saving an incomplete round should fail.")


def test_saved_round_normalizes_compatible_question_objects(tmp_path):
    categories = list(_saved_categories())
    categories[0] = SavedRoundCategory(
        category=categories[0].category,
        level_1_hierarchy=categories[0].level_1_hierarchy,
        questions=tuple(
            SimpleNamespace(
                clue=f" Clue {question_number} ",
                answer=f" Answer {question_number} ",
            )
            for question_number in range(1, 6)
        ),
    )
    categories[1] = SavedRoundCategory(
        category=categories[1].category,
        level_1_hierarchy=categories[1].level_1_hierarchy,
        questions=tuple(
            {
                "clue": f"Clue {question_number}",
                "answer": f"Answer {question_number}",
            }
            for question_number in range(1, 6)
        ),
    )

    record_id = save_round(
        tuple(categories),
        database_path=tmp_path / "rounds.sqlite3",
        csv_path=tmp_path / "rounds.csv",
    )

    record = load_saved_rounds(tmp_path / "rounds.sqlite3")[0]
    assert record.record_id == record_id
    assert record.categories[0].questions[0] == GeneratedQuestion(
        clue="Clue 1",
        answer="Answer 1",
    )
    assert record.categories[1].questions[0] == GeneratedQuestion(
        clue="Clue 1",
        answer="Answer 1",
    )


def test_saved_round_rejects_malformed_question_shape(tmp_path):
    categories = list(_saved_categories())
    categories[0] = SavedRoundCategory(
        category=categories[0].category,
        level_1_hierarchy=categories[0].level_1_hierarchy,
        questions=(
            SimpleNamespace(clue=" ", answer="Answer"),
            *_questions()[1:],
        ),
    )

    try:
        save_round(
            tuple(categories),
            database_path=tmp_path / "rounds.sqlite3",
            csv_path=tmp_path / "rounds.csv",
        )
    except ValueError as error:
        assert "clue" in str(error)
        assert "answer" in str(error)
    else:
        raise AssertionError("Saving a malformed question should fail.")


def test_saving_migrates_existing_rounds_without_usage_columns(tmp_path):
    database_path = tmp_path / "legacy-rounds.sqlite3"
    csv_path = tmp_path / "rounds.csv"
    questions = tuple(
        json.dumps(question.as_dict())
        for question in _questions()
    )
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "CREATE TABLE saved_rounds (id INTEGER PRIMARY KEY, saved_at TEXT)"
        )
        connection.execute(
            """
            CREATE TABLE saved_round_categories (
                round_id INTEGER NOT NULL,
                category_position INTEGER NOT NULL,
                category TEXT NOT NULL,
                level_1_hierarchy TEXT NOT NULL,
                question_1 TEXT NOT NULL,
                question_2 TEXT NOT NULL,
                question_3 TEXT NOT NULL,
                question_4 TEXT NOT NULL,
                question_5 TEXT NOT NULL,
                PRIMARY KEY (round_id, category_position)
            )
            """
        )
        connection.execute(
            "INSERT INTO saved_rounds VALUES (1, '2026-01-01T00:00:00+00:00')"
        )
        connection.executemany(
            """
            INSERT INTO saved_round_categories
                (round_id, category_position, category, level_1_hierarchy,
                 question_1, question_2, question_3, question_4, question_5)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tuple(
                (
                    1,
                    index,
                    f"Legacy {index}",
                    f"Root {index}",
                    *questions,
                )
                for index in range(1, 7)
            ),
        )

    save_round(
        _saved_categories(),
        database_path=database_path,
        csv_path=csv_path,
    )

    records = load_saved_rounds(database_path)
    assert len(records) == 2
    legacy_record = next(record for record in records if record.record_id == 1)
    assert legacy_record.token_usage_summary.input_tokens is None
    assert len(legacy_record.categories[0].questions) == 5


def test_random_round_uses_six_distinct_roots_and_slot_probabilities(
    monkeypatch,
    tmp_path,
):
    domains = tuple(
        Domain(
            domain_id=f"ROOT{index}",
            parent_domain_id=None,
            domain_name=f"Root {index}",
            domain_path=f"Root {index}",
            hierarchy_level=1,
            waga=1.0,
        )
        for index in range(1, 7)
    )
    calls = []

    def fake_run_automatic_population(**kwargs):
        calls.append(kwargs)
        root = next(
            domain_id
            for domain_id, weight in kwargs["level1_weights"].items()
            if weight
        )
        return AutomaticPopulationResult(
            category=f"Category for {root}",
            level_1_hierarchy=root,
            record_id=None,
            graph_dot="",
            token_usage=(),
            warnings=(),
            duration_seconds=1.0,
        )

    monkeypatch.setattr(
        round_generation,
        "run_automatic_population",
        fake_run_automatic_population,
    )
    level2_probabilities = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
    level3_probabilities = (0.6, 0.5, 0.4, 0.3, 0.2, 0.1)

    result = round_generation.run_random_round(
        domains=domains,
        level2_probabilities=level2_probabilities,
        level3_probabilities=level3_probabilities,
        type_settings=_settings(),
        question_settings=_settings(),
        previous_questions_mode="answers_only",
        type_prompt_history_path=tmp_path,
        question_prompt_history_directory=tmp_path,
        type_api_key="type-key",
        question_api_key="question-key",
        set_step=lambda _step: None,
    )

    selected_roots = tuple(
        next(
            domain_id
            for domain_id, weight in call["level1_weights"].items()
            if weight
        )
        for call in calls
    )
    assert len(result.categories) == 6
    assert result.failures == ()
    assert len(set(selected_roots)) == 6
    assert tuple(call["level2_probability"] for call in calls) == (
        level2_probabilities
    )
    assert tuple(call["level3_probability"] for call in calls) == (
        level3_probabilities
    )
    assert all(call["save_to_category_inventory"] for call in calls)


def test_random_round_retries_with_unused_level_one_roots(monkeypatch, tmp_path):
    domains = tuple(
        Domain(
            domain_id=f"ROOT{index}",
            parent_domain_id=None,
            domain_name=f"Root {index}",
            domain_path=f"Root {index}",
            hierarchy_level=1,
            waga=1.0,
        )
        for index in range(1, 8)
    )
    roots = tuple(GeneratedCategory(domain) for domain in domains)
    monkeypatch.setattr(
        round_generation,
        "generate_categories",
        lambda **_kwargs: roots,
    )
    calls = []

    def fake_run_automatic_population(**kwargs):
        root = next(
            domain_id
            for domain_id, weight in kwargs["level1_weights"].items()
            if weight
        )
        calls.append(kwargs)
        if root == "ROOT1":
            raise ValueError("simulated category failure")
        return AutomaticPopulationResult(
            category=f"Category for {root}",
            level_1_hierarchy=root,
            record_id=None,
            graph_dot="",
            token_usage=(),
            warnings=(),
            duration_seconds=1.0,
        )

    monkeypatch.setattr(
        round_generation,
        "run_automatic_population",
        fake_run_automatic_population,
    )
    level2_probabilities = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
    level3_probabilities = (0.6, 0.5, 0.4, 0.3, 0.2, 0.1)

    result = round_generation.run_random_round(
        domains=domains,
        level2_probabilities=level2_probabilities,
        level3_probabilities=level3_probabilities,
        type_settings=_settings(),
        question_settings=_settings(),
        previous_questions_mode="answers_only",
        type_prompt_history_path=tmp_path,
        question_prompt_history_directory=tmp_path,
        type_api_key="type-key",
        question_api_key="question-key",
        set_step=lambda _step: None,
    )

    assert len(result.categories) == 6
    assert result.failures == ()
    assert len(calls) == 7
    roots_used = tuple(
        next(
            domain_id
            for domain_id, weight in call["level1_weights"].items()
            if weight
        )
        for call in calls
    )
    assert len(set(roots_used)) == 7
    assert tuple(call["level2_probability"] for call in calls) == (
        0.1,
        0.1,
        0.2,
        0.3,
        0.4,
        0.5,
        0.6,
    )
    assert len(result.warnings) == 1
    assert "a different Level 1 category" in result.warnings[0]


def test_suggested_round_passes_each_custom_context_through_existing_flow(
    monkeypatch,
    tmp_path,
):
    domains = (
        Domain("HISTORY", None, "History", "History", 1, 1.0),
    )
    contexts = []
    calls = []

    def fake_custom_category_context(*, topic, token_usage, **_kwargs):
        token_usage.append({"input_tokens": 1})
        return AnswerTypePromptContext(
            domain_id=f"custom-{topic}",
            domain_path=f"History > {topic}",
            ocena="otwarta",
            rozklad="osoba 100",
            answer_class_distribution=(("osoba", 100),),
        )

    def fake_run_automatic_population(**kwargs):
        calls.append(kwargs)
        contexts.append(kwargs["category_context"])
        return AutomaticPopulationResult(
            category=kwargs["category_context"].domain_path,
            level_1_hierarchy="History",
            record_id=None,
            graph_dot="",
            token_usage=({"output_tokens": 2},),
            warnings=(),
            duration_seconds=1.0,
        )

    monkeypatch.setattr(
        round_generation,
        "generate_custom_category_context",
        fake_custom_category_context,
    )
    monkeypatch.setattr(
        round_generation,
        "run_automatic_population",
        fake_run_automatic_population,
    )
    topics = tuple(f"Topic {index}" for index in range(1, 7))

    result = round_generation.run_suggested_round(
        domains=domains,
        topics=topics,
        custom_category_settings=_settings(),
        type_settings=_settings(),
        question_settings=_settings(),
        previous_questions_mode="answers_only",
        type_prompt_history_path=tmp_path,
        question_prompt_history_directory=tmp_path,
        custom_category_api_key="custom-key",
        type_api_key="type-key",
        question_api_key="question-key",
        set_step=lambda _step: None,
    )

    assert result.failures == ()
    assert len(result.categories) == 6
    assert tuple(context.category_name for context in contexts) == topics
    assert tuple(result.categories[0].token_usage) == (
        {"input_tokens": 1},
        {"output_tokens": 2},
    )
    assert all(call["save_to_category_inventory"] for call in calls)


def test_suggested_round_accepts_missing_category_retries(monkeypatch, tmp_path):
    domains = (
        Domain("HISTORY", None, "History", "History", 1, 1.0),
    )
    calls = []

    def fake_custom_category_context(*, topic, **_kwargs):
        return AnswerTypePromptContext(
            domain_id=f"custom-{topic}",
            domain_path=f"History > {topic}",
            ocena="otwarta",
            rozklad="osoba 100",
            answer_class_distribution=(("osoba", 100),),
        )

    def fake_run_automatic_population(**kwargs):
        calls.append(kwargs)
        if kwargs["category_context"].category_name == "Malformed":
            raise ValueError(
                "Question 5/5 must contain non-empty clue and answer fields."
            )
        return AutomaticPopulationResult(
            category=kwargs["category_context"].domain_path,
            level_1_hierarchy="History",
            record_id=1,
            graph_dot="",
            token_usage=(),
            warnings=(),
            duration_seconds=1.0,
            questions=_questions(),
        )

    monkeypatch.setattr(
        round_generation,
        "generate_custom_category_context",
        fake_custom_category_context,
    )
    monkeypatch.setattr(
        round_generation,
        "run_automatic_population",
        fake_run_automatic_population,
    )

    result = round_generation.run_suggested_round(
        domains=domains,
        topics=("Malformed", "Additional category"),
        custom_category_settings=_settings(),
        type_settings=_settings(),
        question_settings=_settings(),
        previous_questions_mode="answers_only",
        type_prompt_history_path=tmp_path,
        question_prompt_history_directory=tmp_path,
        custom_category_api_key="custom-key",
        type_api_key="type-key",
        question_api_key="question-key",
        set_step=lambda _step: None,
    )

    assert len(result.categories) == 1
    assert len(result.failures) == 1
    assert result.failures[0][0] == "Malformed"
    assert "Question 5/5" in result.failures[0][1]
    assert all(call["save_to_category_inventory"] for call in calls)


def test_round_ui_locks_selected_mode_and_renders_twelve_probability_sliders():
    app = AppTest.from_string(
        """
from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2.round_generation_ui import render

domains = tuple(
    Domain(f"ROOT{index}", None, f"Root {index}", f"Root {index}", 1, 1.0)
    for index in range(1, 7)
)
settings = lambda reasoning: OpenAIChatSettings(
    model="gpt-4o-mini",
    max_output_tokens=1500,
    reasoning_effort=reasoning,
    verbosity="medium",
    instructions="",
    context_message="context",
)
render(
    domains,
    domains,
    type_settings_for_reasoning=settings,
    question_settings_for_reasoning=settings,
    render_usage_summary=lambda _usage: None,
)
"""
    ).run()

    assert not app.exception
    random_button = next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_select_random"
    )
    suggested_button = next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_select_suggested"
    )
    assert random_button.label == "Generate randomly"
    assert suggested_button.label == "Generate with user suggested categories"

    random_button.click().run()

    assert not app.exception
    assert not any(
        button.key == "vabanque_engine_v2_full_round_select_suggested"
        for button in app.button
    )
    selected_button = next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_selected_random"
    )
    assert selected_button.disabled
    assert sum(
        slider.key.startswith("vabanque_engine_v2_full_round_level")
        for slider in app.slider
    ) == 12
    max_tokens = next(
        number_input
        for number_input in app.number_input
        if number_input.key
        == "vabanque_engine_v2_full_round_max_output_tokens"
    )
    assert max_tokens.value == 2500

    for index in range(1, 7):
        next(
            slider
            for slider in app.slider
            if slider.key
            == f"vabanque_engine_v2_full_round_level2_probability_{index}"
        ).set_value(0.5).run()
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_full_round_bulk_adjustment_2_slider"
    ).set_value(0.2).run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_level2_adjustment_apply"
    ).click().run()
    assert all(
        next(
            slider
            for slider in app.slider
            if slider.key
            == f"vabanque_engine_v2_full_round_level2_probability_{index}"
        ).value
        == 0.7
        for index in range(1, 7)
    )
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_full_round_bulk_adjustment_2_slider"
    ).set_value(0.8).run()
    next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key
        == "vabanque_engine_v2_full_round_bulk_adjustment_2_direction"
    ).set_value("Add").run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_level2_adjustment_apply"
    ).click().run()
    assert all(
        next(
            slider
            for slider in app.slider
            if slider.key
            == f"vabanque_engine_v2_full_round_level2_probability_{index}"
        ).value
        == 1.0
        for index in range(1, 7)
    )
    next(
        slider
        for slider in app.slider
        if slider.key
        == "vabanque_engine_v2_full_round_bulk_adjustment_2_slider"
    ).set_value(1.0).run()
    next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key
        == "vabanque_engine_v2_full_round_bulk_adjustment_2_direction"
    ).set_value("Deduct").run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_level2_adjustment_apply"
    ).click().run()
    assert all(
        next(
            slider
            for slider in app.slider
            if slider.key
            == f"vabanque_engine_v2_full_round_level2_probability_{index}"
        ).value
        == 0.0
        for index in range(1, 7)
    )

    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_clear"
    ).click().run()
    next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_select_suggested"
    ).click().run()
    assert not app.exception
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.key
        == "vabanque_engine_v2_full_round_max_output_tokens"
    ).value == 2500


def test_suggested_round_shows_only_missing_category_inputs_after_failure():
    app = AppTest.from_string(
        """
import streamlit as st
from features.free_chat.ui import OpenAIChatSettings
from features.vabanque_engine.data import Domain
from features.vabanque_engine_v2.automatic_population import (
    AutomaticPopulationResult,
)
from features.vabanque_engine_v2.round_generation_ui import render
from features.vabanque_engine_v2 import round_generation_ui as round_ui

domains = (Domain("ROOT", None, "Root", "Root", 1, 1.0),)
st.session_state[round_ui._ROUND_MODE_KEY] = "suggested"
st.session_state[round_ui._ROUND_RESULTS_KEY] = tuple(
    AutomaticPopulationResult(
        category=f"Root > Existing {index}",
        level_1_hierarchy="Root",
        record_id=None,
        graph_dot="",
        token_usage=(),
        warnings=(),
        duration_seconds=1.0,
    )
    for index in range(1, 5)
)
st.session_state[round_ui._ROUND_FAILURES_KEY] = (
    ("Topic 5", "failed"),
    ("Topic 6", "failed"),
)
st.session_state[round_ui._ROUND_MISSING_TOPICS_KEY] = ("Topic 5", "Topic 6")
st.session_state[round_ui._ROUND_RETRY_COUNT_KEY] = 0
for index in range(1, 7):
    st.session_state[f"{round_ui._TOPIC_KEY_PREFIX}_{index}"] = f"Topic {index}"
settings = lambda reasoning: OpenAIChatSettings(
    model="gpt-4o-mini",
    max_output_tokens=1500,
    reasoning_effort=reasoning,
    verbosity="medium",
    instructions="",
    context_message="context",
)
render(
    domains,
    domains,
    type_settings_for_reasoning=settings,
    question_settings_for_reasoning=settings,
    render_usage_summary=lambda _usage: None,
)
"""
    ).run()

    assert not app.exception
    assert any("4 out of 6 categories generated." in item.value for item in app.info)
    additional_inputs = [
        text_input
        for text_input in app.text_input
        if text_input.key.startswith(
            "vabanque_engine_v2_full_round_additional_topic_"
        )
    ]
    assert len(additional_inputs) == 2
    assert tuple(item.value for item in additional_inputs) == (
        "Topic 5",
        "Topic 6",
    )
    assert next(
        button
        for button in app.button
        if button.key == "vabanque_engine_v2_full_round_generate_missing"
    ).disabled is False
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.key
        == "vabanque_engine_v2_full_round_max_output_tokens"
    ).value == 2500
