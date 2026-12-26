from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
from uuid import uuid4
import asyncio

from fastapi.testclient import TestClient
import pytest
from streamlit.testing.v1 import AppTest

from features.vabanque_game import api as game_api
from features.vabanque_game import components, ui
from features.vabanque_game.api_client import CommandReceipt
from features.vabanque_game.commands import (
    InvalidGameCommand,
    transition_game_state,
)
from features.vabanque_game.game_service import GameService
from features.vabanque_game.repository import SQLiteGameRepository
from features.vabanque_game.state import (
    ANSWER_SECONDS,
    BUZZ_SECONDS,
    FINAL_ANSWER_SECONDS,
    FINAL_QUESTION_ID,
    PREMIA_ROW_DEFAULT_WEIGHTS,
    SOUND_DURATION_SECONDS,
    game_state_from_dict,
    game_state_to_dict,
    initial_game_state,
    questions_for_game_state,
)


HOST_TOKEN = "test-host-token"


def _start_game_payload(
    team_names: tuple[str, str, str] = ("One", "Two", "Three"),
    *,
    first_record_id: int = 1,
    category_prefix: str = "Saved Category",
    clue_prefix: str = "Clue",
    answer_prefix: str = "Answer",
) -> dict[str, object]:
    category_id = (
        lambda offset, position: (
            first_record_id + offset + position
            if first_record_id > 0
            else (
                first_record_id + position
                if offset == 0
                else first_record_id - offset + position
            )
        )
    )

    def category_payload(offset: int, prefix: str) -> list[dict[str, object]]:
        return [
            {
                "source_record_id": category_id(
                    offset,
                    category_number - 1,
                ),
                "category": f"{prefix} {category_number}",
                "level_1_hierarchy": f"Test hierarchy {category_number}",
                "questions": [
                    {
                        "clue": (
                            f"{clue_prefix} {category_number} question "
                            f"{question_number}"
                        ),
                        "answer": (
                            f"{answer_prefix} {category_number} question "
                            f"{question_number}"
                        ),
                    }
                    for question_number in range(1, 6)
                ],
            }
            for category_number in range(1, 7)
        ]

    return {
        "team_names": list(team_names),
        "premia_row_weights": [0.0, 1.0, 0.0, 0.0, 0.0],
        "quiz_categories": category_payload(0, category_prefix),
        "round_2_categories": category_payload(
            6,
            f"{category_prefix} Round 2",
        ),
        "final_category": [
            {
                "source_record_id": category_id(12, 0),
                "category": f"{category_prefix} Final",
                "level_1_hierarchy": "Final hierarchy",
                "questions": [
                    {
                        "clue": f"{clue_prefix} Final question {question_number}",
                        "answer": f"{answer_prefix} Final question {question_number}",
                    }
                    for question_number in range(1, 6)
                ],
            }
        ],
        "final_question_number": 1,
    }


def _saved_category_records(count: int = 6) -> tuple[SimpleNamespace, ...]:
    return tuple(
        SimpleNamespace(
            record_id=category_number,
            category=f"Inventory Category {category_number}",
            level_1_hierarchy="Test hierarchy",
            questions=tuple(
                SimpleNamespace(
                    clue=f"Inventory clue {category_number}-{question_number}",
                    answer=f"Inventory answer {category_number}-{question_number}",
                )
                for question_number in range(1, 6)
            ),
        )
        for category_number in range(1, count + 1)
    )


def _saved_round_records(
    record_ids: tuple[int, ...] = (42, 41),
) -> tuple[SimpleNamespace, ...]:
    return tuple(
        SimpleNamespace(
            record_id=record_id,
            saved_at=f"2026-12-24T12:{index:02}:00+00:00",
            categories=tuple(
                SimpleNamespace(
                    category=f"Full Round {record_id} Category {category_number}",
                    level_1_hierarchy="Full-round hierarchy",
                    questions=tuple(
                        SimpleNamespace(
                            clue=(
                                f"Full-round clue {record_id}-"
                                f"{category_number}-{question_number}"
                            ),
                            answer=(
                                f"Full-round answer {record_id}-"
                                f"{category_number}-{question_number}"
                            ),
                        )
                        for question_number in range(1, 6)
                    ),
                )
                for category_number in range(1, 7)
            ),
        )
        for index, record_id in enumerate(record_ids)
    )


def _open_setup_expanders(monkeypatch):
    original_expander = ui.st.expander

    def always_expanded(label, expanded=False, **kwargs):
        return original_expander(label, expanded=True, **kwargs)

    monkeypatch.setattr(ui.st, "expander", always_expanded)


def _host_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {HOST_TOKEN}"}


def test_repository_persists_changes_and_deduplicates_commands(tmp_path):
    database_path = tmp_path / "vabanque.sqlite3"
    repository = SQLiteGameRepository(database_path)
    repository.initialize()

    started = repository.apply_command(
        "start-game",
        "START_GAME",
        _start_game_payload(("North", "South", "West")),
    )
    assert started.state.status == "active"

    score_update = repository.apply_command(
        "adjust-score-1",
        "ADJUST_SCORE",
        {"team_index": 1, "delta": 300},
    )
    duplicate = repository.apply_command(
        "adjust-score-1",
        "ADJUST_SCORE",
        {"team_index": 1, "delta": 300},
    )

    assert score_update.state.scores == (0, 300, 0)
    assert duplicate.duplicate
    assert duplicate.state.scores == (0, 300, 0)
    assert duplicate.state.state_version == score_update.state.state_version
    persisted = SQLiteGameRepository(database_path).load_state()
    assert persisted.scores == (0, 300, 0)
    assert persisted.quiz_categories == started.state.quiz_categories


def test_repository_migrates_display_defaults_for_each_app_start(tmp_path):
    database_path = tmp_path / "vabanque-display-defaults.sqlite3"
    old_animation_defaults = {
        "opening_title": 324,
        "sliding_title": 120,
        "sliding_category": 64,
        "board_values": 116,
        "board_categories": 32,
        "selected_question": 32,
    }
    old_host_defaults = {
        "question_cell_height_px": 40,
        "category_cell_height_px": 48,
        "category_font_size_px": 28,
        "question_value_font_size_px": 80,
        "controller_text_font_size_px": 16,
    }
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE game_preferences (
                preference_key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO game_preferences (preference_key, value_json)
            VALUES (?, ?)
            """,
            (
                (
                    "animation_font_defaults_px",
                    json.dumps(old_animation_defaults),
                ),
                (
                    "host_display_defaults_px",
                    json.dumps(old_host_defaults),
                ),
            ),
        )

    started = SQLiteGameRepository(database_path).initialize("first-run")

    assert started.animation_font_settings.opening_title == 314
    assert started.animation_font_settings.sliding_title == 155
    assert started.animation_font_settings.sliding_category == 128
    assert started.animation_font_settings.board_values == 115
    assert started.animation_font_settings.board_categories == 34
    assert started.animation_font_settings.selected_question == 103
    assert started.host_display_settings.question_cell_height_px == 42
    assert started.host_display_settings.category_cell_height_px == 78
    assert started.host_display_settings.question_value_font_size_px == 56
    assert started.host_display_settings.category_font_size_px == 21
    assert started.host_display_settings.controller_text_font_size_px == 17

    restarted = SQLiteGameRepository(database_path).initialize("second-run")
    assert restarted.animation_font_settings == started.animation_font_settings
    assert restarted.host_display_settings == started.host_display_settings


def test_question_scoring_tracks_and_reverts_every_score_change():
    state, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(("Radek", "Tomek", "Third")),
    )
    state, _ = transition_game_state(
        state,
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_4"},
    )
    state, _ = transition_game_state(
        state,
        "OPEN_BUZZERS",
        {},
        now=1000,
    )
    state, _ = transition_game_state(
        state,
        "SUBMIT_BUZZ",
        {"key": "ControlLeft"},
        now=1001,
    )
    assert state.timer_started_at == 1001
    assert game_state_to_dict(state)["timer_started_at"] == 1001

    scored, event_type = transition_game_state(
        state,
        "SET_QUESTION_SCORE",
        {"team_index": 1, "result": "award"},
    )
    assert event_type == "SCORE_UPDATED"
    assert scored.scores == (0, 400, 0)
    assert scored.score_history[-1].question_id == (
        "round_1_category_1_question_4"
    )
    assert scored.score_history[-1].source == "question"
    assert game_state_from_dict(game_state_to_dict(scored)) == scored
    rescored, _ = transition_game_state(
        scored,
        "SET_QUESTION_SCORE",
        {"team_index": 1, "result": "deduct"},
    )
    assert rescored.scores == (0, 0, 0)
    assert len(rescored.score_history) == 2

    manually_edited, _ = transition_game_state(
        rescored,
        "EDIT_TEAM_SCORE",
        {"team_index": 2, "delta": -100},
    )
    assert manually_edited.scores == (0, 0, -100)
    assert len(manually_edited.score_history) == 3
    manual_revert, _ = transition_game_state(
        manually_edited,
        "REVERT_SCORE",
        {},
    )
    assert manual_revert.scores == (0, 0, 0)
    assert len(manual_revert.score_history) == 2
    question_revert, _ = transition_game_state(
        manual_revert,
        "REVERT_SCORE",
        {},
    )
    assert question_revert.scores == (0, 400, 0)
    assert len(question_revert.score_history) == 1
    question_revert, _ = transition_game_state(
        question_revert,
        "REVERT_SCORE",
        {},
    )
    assert question_revert.scores == (0, 0, 0)
    assert question_revert.score_history == ()

    reset, _ = transition_game_state(
        manually_edited,
        "RESET_GAME",
        {},
    )
    assert reset.scores == (0, 0, 0)
    assert reset.score_history == ()


def test_animation_font_settings_are_validated_and_persisted():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    updated, event_type = transition_game_state(
        started,
        "SET_ANIMATION_FONT_SETTING",
        {"setting": "opening_title", "value": 150},
    )
    assert event_type == "ANIMATION_FONT_SETTING_CHANGED"
    assert updated.animation_font_settings.opening_title == 150
    assert game_state_from_dict(game_state_to_dict(updated)) == updated

    maxed, _ = transition_game_state(
        updated,
        "SET_ANIMATION_FONT_SETTING",
        {"setting": "opening_title", "value": 960},
    )
    assert maxed.animation_font_settings.opening_title == 960
    with pytest.raises(InvalidGameCommand, match="between 120px and 960px"):
        transition_game_state(
            updated,
            "SET_ANIMATION_FONT_SETTING",
            {"setting": "opening_title", "value": 961},
        )
    with pytest.raises(InvalidGameCommand, match="Unknown animation font"):
        transition_game_state(
            updated,
            "SET_ANIMATION_FONT_SETTING",
            {"setting": "unknown", "value": 100},
        )

    legacy_payload = game_state_to_dict(initial_game_state())
    legacy_payload.pop("animation_font_settings")
    legacy_payload.pop("animation_font_settings_unit")
    legacy_state = game_state_from_dict(legacy_payload)
    assert legacy_state.animation_font_settings.opening_title == 240


def test_phase_timer_uses_shared_font_and_box_size(monkeypatch):
    rendered: dict[str, object] = {}

    def capture_html(html: str, **kwargs: object) -> None:
        rendered["html"] = html
        rendered.update(kwargs)

    monkeypatch.setattr(components.components, "html", capture_html)

    components.render_phase_timer(
        "Time to buzzer",
        None,
        font_size_px=48,
        box_height_px=68,
    )

    html = rendered["html"]
    assert isinstance(html, str)
    assert html.count("font-size:48px;") == 2
    assert "height:68px;" in html
    assert rendered["height"] == 68 + round(48 * 1.2) + 3


def test_new_games_receive_distinct_ids_and_persist_them():
    first, first_event = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    assert first_event == "GAME_STARTED"
    assert first.game_id is not None
    assert game_state_from_dict(game_state_to_dict(first)) == first

    reset, _ = transition_game_state(first, "RESET_GAME", {})
    assert reset.game_id is None
    second, _ = transition_game_state(
        reset,
        "START_GAME",
        _start_game_payload(),
    )
    assert second.game_id is not None
    assert second.game_id != first.game_id

    legacy_payload = game_state_to_dict(initial_game_state())
    legacy_payload.pop("game_id")
    legacy_payload.pop("quiz_categories")
    legacy_payload.pop("used_category_record_ids")
    legacy_payload.pop("buzzer_state")
    assert game_state_from_dict(legacy_payload).game_id is None


def test_board_animation_can_be_started_once_before_question_selection():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )

    animated, event_type = transition_game_state(
        started,
        "START_BOARD_ANIMATION",
        {},
    )

    assert event_type == "BOARD_ANIMATION_STARTED"
    assert animated.board_animation_id is not None
    with pytest.raises(InvalidGameCommand):
        transition_game_state(
            animated,
            "START_BOARD_ANIMATION",
            {},
        )


def test_game_uses_selected_inventory_clues_and_answers():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    assert tuple(
        category.category for category in started.quiz_categories
    ) == tuple(f"Saved Category {number}" for number in range(1, 7))
    assert game_state_from_dict(game_state_to_dict(started)) == started

    selected, event_type = transition_game_state(
        started,
        "SELECT_QUESTION",
        {"question_id": "round_1_category_4_question_3"},
    )
    assert event_type == "QUESTION_SELECTED"
    assert selected.selected_category == "Saved Category 4"
    assert selected.question_text == "Clue 4 question 3"
    assert selected.answer_text == "Answer 4 question 3"
    selected_question = game_state_to_dict(selected)["selected_question"]
    assert selected_question["category"] == "Saved Category 4"


def test_premia_draw_uses_configured_row_weights_for_each_round(monkeypatch):
    row_draws = iter((4, 2))
    selected_weights = []

    def choose_row(population, *, weights, k):
        selected_weights.append(tuple(weights))
        return [next(row_draws)]

    monkeypatch.setattr(
        "features.vabanque_game.commands.random.randint",
        lambda _minimum, _maximum: 4,
    )
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.choices",
        choose_row,
    )
    weights = (0.10, 0.20, 0.30, 0.25, 0.15)
    start_payload = _start_game_payload()
    start_payload["premia_row_weights"] = list(weights)
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        start_payload,
    )

    assert started.premia_question_id == "round_1_category_4_question_4"
    assert started.premia_row_weights == weights

    completed_round = replace(
        started,
        used_question_ids=tuple(
            f"round_1_category_{category}_question_{question}"
            for category in range(1, 7)
            for question in range(1, 6)
        ),
    )
    next_round_payload = _start_game_payload(
        first_record_id=7,
        category_prefix="Round Two Category",
    )
    next_round, _ = transition_game_state(
        completed_round,
        "CHANGE_ROUND",
        {"quiz_categories": next_round_payload["quiz_categories"]},
    )

    assert next_round.premia_question_id == "round_2_category_4_question_2"
    assert selected_weights == [weights, weights]


@pytest.mark.parametrize(
    ("score", "result", "expected_score"),
    ((200, "award", 700), (-100, "deduct", -600)),
)
def test_premia_lifecycle_validates_player_wager_and_cancels_live_timer(
    monkeypatch,
    score,
    result,
    expected_score,
):
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.randint",
        lambda _minimum, _maximum: 2,
    )
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.choices",
        lambda *_args, **_kwargs: [3],
    )
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    started = replace(
        started,
        teams=(
            replace(started.teams[0], score=score),
            started.teams[1],
            started.teams[2],
        ),
    )
    question_id = started.premia_question_id
    assert question_id == "round_1_category_2_question_3"

    selected, _ = transition_game_state(
        started,
        "SELECT_QUESTION",
        {"question_id": question_id},
        now=50,
    )
    assert selected.is_premia_question
    assert not selected.question_revealed
    assert selected.sound_kind == "premia"
    with pytest.raises(InvalidGameCommand, match="Select the Premia player"):
        transition_game_state(
            selected,
            "SET_PREMIA_WAGER",
            {"wager": 100},
        )

    player_selected, _ = transition_game_state(
        selected,
        "SELECT_PREMIA_PLAYER",
        {"player_index": 0},
    )
    with pytest.raises(InvalidGameCommand, match="between 1 and 500"):
        transition_game_state(
            player_selected,
            "SET_PREMIA_WAGER",
            {"wager": 501},
        )
    with pytest.raises(InvalidGameCommand, match="between 1 and 500"):
        transition_game_state(
            replace(player_selected, premia_wager=501),
            "DISPLAY_PREMIA_QUESTION",
            {},
        )

    all_in, _ = transition_game_state(
        player_selected,
        "SET_PREMIA_WAGER",
        {"all_in": True},
    )
    assert all_in.premia_wager == 500
    displayed, _ = transition_game_state(
        all_in,
        "DISPLAY_PREMIA_QUESTION",
        {},
    )
    assert displayed.question_revealed
    timer_started, event_type = transition_game_state(
        displayed,
        "START_PREMIA_TIME",
        {},
        now=100,
    )
    assert event_type == "PREMIA_TIME_STARTED"
    assert timer_started.buzzed_player_index == 0
    assert timer_started.eligible_player_indices == (0,)
    assert timer_started.timer_deadline == (
        100 + ANSWER_SECONDS + SOUND_DURATION_SECONDS
    )
    assert transition_game_state(
        timer_started,
        "SUBMIT_BUZZ",
        {"key": "Space"},
        now=101,
    ) is None

    resolved, event_type = transition_game_state(
        timer_started,
        "RESOLVE_PREMIA",
        {"result": result},
        now=102,
    )
    assert event_type == "PREMIA_RESOLVED"
    assert resolved.scores[0] == expected_score
    assert resolved.phase == "awaiting_host"
    assert resolved.premia_resolved
    assert resolved.timer_deadline is None
    assert resolved.sound_event_id is None
    assert resolved.score_history[-1].source == "premia"

    closed, _ = transition_game_state(resolved, "CLOSE_QUESTION", {}, now=103)
    assert closed.selected_question_id is None
    assert closed.premia_player_index is None
    assert closed.premia_wager is None


def test_round_two_premia_all_in_uses_one_thousand_floor():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    question_id = "round_2_category_1_question_1"
    round_two_premia = replace(
        started,
        current_round=2,
        selected_question_id=question_id,
        phase="reading",
        premia_question_id=question_id,
        premia_player_index=1,
        teams=(
            started.teams[0],
            replace(started.teams[1], score=900),
            started.teams[2],
        ),
    )

    wagered, _ = transition_game_state(
        round_two_premia,
        "SET_PREMIA_WAGER",
        {"all_in": True},
    )

    assert wagered.premia_wager == 1000


def test_premia_timeout_keeps_wager_open_for_host_resolution(monkeypatch):
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.randint",
        lambda _minimum, _maximum: 3,
    )
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.choices",
        lambda *_args, **_kwargs: [2],
    )
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    selected, _ = transition_game_state(
        started,
        "SELECT_QUESTION",
        {"question_id": started.premia_question_id},
        now=10,
    )
    player_selected, _ = transition_game_state(
        selected,
        "SELECT_PREMIA_PLAYER",
        {"player_index": 1},
    )
    wagered, _ = transition_game_state(
        player_selected,
        "SET_PREMIA_WAGER",
        {"wager": 200},
    )
    displayed, _ = transition_game_state(
        wagered,
        "DISPLAY_PREMIA_QUESTION",
        {},
    )
    timer_started, _ = transition_game_state(
        displayed,
        "START_PREMIA_TIME",
        {},
        now=20,
    )
    timeout_sound_id = timer_started.sound_event_id
    expired, event_type = transition_game_state(
        timer_started,
        "TIMER_EXPIRED",
        {"sound_event_id": timeout_sound_id},
        now=timer_started.timer_deadline,
    )

    assert event_type == "ANSWER_TIME_EXPIRED"
    assert expired.phase == "awaiting_host"
    assert expired.feedback == "Two's Premia time expired. Award or deduct the wager."
    assert not expired.premia_resolved
    assert expired.sound_event_id is None

    resolved, _ = transition_game_state(
        expired,
        "RESOLVE_PREMIA",
        {"result": "deduct"},
    )
    assert resolved.scores[1] == -200
    assert resolved.premia_resolved


def test_premia_probability_adjustment_preserves_total_and_shortfall_split():
    below_total = ui._rebalance_premia_row_weights(
        (0.03, 0.07, 0.20, 0.30, 0.20)
    )
    above_total = ui._rebalance_premia_row_weights(
        (0.20, 0.10, 0.40, 0.40, 0.20)
    )

    assert below_total == PREMIA_ROW_DEFAULT_WEIGHTS
    assert sum(below_total) == 1
    assert above_total == (0.2, 0.1, 0.1, 0.4, 0.2)
    assert sum(above_total) == 1


def test_premia_host_controls_gate_player_wager_and_resolution(monkeypatch):
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.randint",
        lambda _minimum, _maximum: 1,
    )
    monkeypatch.setattr(
        "features.vabanque_game.commands.random.choices",
        lambda *_args, **_kwargs: [3],
    )
    start_payload = _start_game_payload(("North", "South", "West"))
    start_payload["premia_row_weights"] = [0.0, 0.0, 1.0, 0.0, 0.0]
    state_box = [
        transition_game_state(
            initial_game_state(),
            "START_GAME",
            start_payload,
        )[0]
    ]

    def fake_send_command(
        command_type: str,
        payload: dict[str, object] | None = None,
    ) -> CommandReceipt:
        transition = transition_game_state(
            state_box[0],
            command_type,
            payload or {},
        )
        if transition is not None:
            state_box[0] = transition[0]
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(
        ui,
        "load_saved_categories",
        lambda: _saved_category_records(),
    )
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )
    monkeypatch.setattr(
        components,
        "render_phase_timer",
        lambda *_args, **_kwargs: None,
    )

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception

    premia_id = "round_1_category_1_question_3"
    next(
        button
        for button in app.button
        if button.key == f"vabanque-question-{premia_id}"
    ).click().run()
    assert state_box[0].is_premia_question
    assert not state_box[0].question_revealed
    wager_input = next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-premia-wager"
    )
    assert wager_input.disabled
    assert next(
        button
        for button in app.button
        if button.key == "vabanque-premia-all-in"
    ).disabled

    next(
        button
        for button in app.button
        if button.key == "vabanque-premia-player-0"
    ).click().run()
    assert state_box[0].premia_player_index == 0
    all_in_button = next(
        button
        for button in app.button
        if button.key == "vabanque-premia-all-in"
    )
    assert all_in_button.label == "UBER VA BANQUE"
    assert not all_in_button.disabled

    wager_input = next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-premia-wager"
    )
    wager_input.set_value(0).run()
    assert state_box[0].premia_wager is None
    display_button = next(
        button
        for button in app.button
        if button.key == "vabanque-display-premia-question"
    )
    assert display_button.disabled

    next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-premia-wager"
    ).set_value(250).run()
    assert state_box[0].premia_wager == 250
    display_button = next(
        button
        for button in app.button
        if button.key == "vabanque-display-premia-question"
    )
    assert not display_button.disabled
    display_button.click().run()
    assert state_box[0].question_revealed
    next(
        button
        for button in app.button
        if button.key == "vabanque-start-premia-time"
    ).click().run()
    assert state_box[0].phase == "answering"
    assert next(
        button
        for button in app.button
        if button.key == "vabanque-premia-award"
    ).label == "Award 250"
    next(
        button
        for button in app.button
        if button.key == "vabanque-premia-deduct"
    ).click().run()
    assert state_box[0].scores[0] == -250
    assert not any(
        button.key == "vabanque-premia-deduct"
        for button in app.button
    )
    assert not next(
        button
        for button in app.button
        if button.key == "vabanque-close-question"
    ).disabled


def test_start_game_requires_six_saved_categories():
    with pytest.raises(InvalidGameCommand, match="exactly six"):
        transition_game_state(
            initial_game_state(),
            "START_GAME",
            {"team_names": ["One", "Two", "Three"]},
        )

    payload = _start_game_payload()
    payload["quiz_categories"] = payload["quiz_categories"][:-1]
    with pytest.raises(InvalidGameCommand, match="exactly six"):
        transition_game_state(
            initial_game_state(),
            "START_GAME",
            payload,
        )


def test_repository_migrates_existing_sqlite_game_state(tmp_path):
    database_path = tmp_path / "legacy-game.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE game_state (
                id INTEGER PRIMARY KEY,
                started INTEGER NOT NULL,
                scores_json TEXT NOT NULL,
                used_question_ids_json TEXT NOT NULL,
                active_question_id TEXT,
                phase TEXT NOT NULL,
                eligible_player_indices_json TEXT NOT NULL,
                buzzed_player_index INTEGER,
                timer_deadline REAL,
                feedback TEXT NOT NULL,
                player_names_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO game_state VALUES (
                1, 1, ?, ?, NULL, 'ready', '[0,1,2]', NULL, NULL, '', ?
            )
            """,
            (
                json.dumps([100, 200, 300]),
                json.dumps(["category_1_question_1"]),
                json.dumps(["North", "South", "West"]),
            ),
        )

    migrated = SQLiteGameRepository(database_path).initialize()

    assert migrated.status == "active"
    assert migrated.buzzer_state == "CLOSED"
    assert migrated.player_names == ("North", "South", "West")
    assert migrated.scores == (100, 200, 300)
    assert migrated.used_question_ids == ("round_1_category_1_question_1",)
    with sqlite3.connect(database_path) as connection:
        table_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "game_state" in table_names
    assert "game_state_legacy" not in table_names


def test_round_question_ids_remain_distinct_for_legacy_state():
    game_state = initial_game_state()
    game_state = replace(
        game_state,
        status="active",
        current_round=2,
    )

    transition = transition_game_state(
        game_state,
        "SELECT_QUESTION",
        {"question_id": "round_2_category_1_question_1"},
    )

    assert transition is not None
    selected_state, event_type = transition
    assert event_type == "QUESTION_SELECTED"
    assert selected_state.current_round == 2
    assert selected_state.selected_question_id == "round_2_category_1_question_1"


def test_next_round_requires_six_categories_not_used_before():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    completed_round = replace(
        started,
        used_question_ids=tuple(
            f"round_1_category_{category}_question_{question}"
            for category in range(1, 7)
            for question in range(1, 6)
        ),
    )

    with pytest.raises(InvalidGameCommand, match="not used in previous rounds"):
        transition_game_state(
            completed_round,
            "CHANGE_ROUND",
            {"quiz_categories": _start_game_payload()["quiz_categories"]},
        )

    round_two_payload = _start_game_payload(
        first_record_id=7,
        category_prefix="Round Two Category",
        clue_prefix="Round Two clue",
        answer_prefix="Round Two answer",
    )
    next_round, event_type = transition_game_state(
        completed_round,
        "CHANGE_ROUND",
        {"quiz_categories": round_two_payload["quiz_categories"]},
    )
    assert event_type == "ROUND_CHANGED"
    assert next_round.current_round == 2
    assert tuple(
        category.source_record_id for category in next_round.quiz_categories
    ) == (7, 8, 9, 10, 11, 12)
    assert next_round.used_category_record_ids == tuple(range(1, 13))

    selected, _ = transition_game_state(
        next_round,
        "SELECT_QUESTION",
        {"question_id": "round_2_category_1_question_1"},
    )
    assert selected.selected_category == "Round Two Category 1"
    assert selected.question_text == "Round Two clue 1 question 1"
    assert selected.answer_text == "Round Two answer 1 question 1"


def test_full_round_categories_use_distinct_nonzero_ids_across_rounds():
    first_round_payload = _start_game_payload(
        first_record_id=-6,
        category_prefix="Full Round One Category",
    )
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        first_round_payload,
    )
    assert tuple(
        category.source_record_id for category in started.quiz_categories
    ) == (-6, -5, -4, -3, -2, -1)
    assert game_state_from_dict(game_state_to_dict(started)) == started

    completed_round = replace(
        started,
        used_question_ids=tuple(
            f"round_1_category_{category}_question_{question}"
            for category in range(1, 7)
            for question in range(1, 6)
        ),
    )
    with pytest.raises(InvalidGameCommand, match="not used in previous rounds"):
        transition_game_state(
            completed_round,
            "CHANGE_ROUND",
            {"quiz_categories": first_round_payload["quiz_categories"]},
        )

    second_round_payload = _start_game_payload(
        first_record_id=-12,
        category_prefix="Full Round Two Category",
    )
    next_round, _ = transition_game_state(
        completed_round,
        "CHANGE_ROUND",
        {"quiz_categories": second_round_payload["quiz_categories"]},
    )
    assert next_round.used_category_record_ids == (
        -6,
        -5,
        -4,
        -3,
        -2,
        -1,
        -12,
        -11,
        -10,
        -9,
        -8,
        -7,
    )
def test_three_stage_round_flow_doubles_round_two_and_resolves_final():
    payload = _start_game_payload()
    payload["quiz_categories"][0]["category"] = (
        "General > Specific > Deepest category"
    )
    started, event_type = transition_game_state(
        initial_game_state(),
        "START_GAME",
        payload,
    )
    assert event_type == "GAME_STARTED"
    assert started.quiz_categories[0].category == "Deepest category"

    scored_teams = (
        replace(started.teams[0], score=800),
        started.teams[1],
        replace(started.teams[2], score=-100),
    )
    round_one_complete = replace(
        started,
        teams=scored_teams,
        used_question_ids=tuple(
            question.question_id
            for question in questions_for_game_state(started, 1)
        ),
    )
    round_two, event_type = transition_game_state(
        round_one_complete,
        "GO_TO_ROUND_2",
        {},
    )
    assert event_type == "ROUND_2_STARTED"
    assert round_two.current_round == 2
    assert questions_for_game_state(round_two, 2)[0].points == 200
    assert questions_for_game_state(round_two, 2)[-1].points == 1000

    round_two_complete = replace(
        round_two,
        used_question_ids=(
            *round_two.used_question_ids,
            *(
                question.question_id
                for question in questions_for_game_state(round_two, 2)
            ),
        ),
    )
    final_state, event_type = transition_game_state(
        round_two_complete,
        "GO_TO_FINAL",
        {},
    )
    assert event_type == "FINAL_STARTED"
    assert final_state.current_round == 3
    assert final_state.eligible_player_indices == (0,)
    final_state, _ = transition_game_state(
        final_state,
        "PRESENT_FINAL_CATEGORY",
        {},
    )
    final_state, _ = transition_game_state(
        final_state,
        "SET_FINAL_WAGER",
        {"player_index": 0, "all_in": True},
    )
    final_state, _ = transition_game_state(
        final_state,
        "DISPLAY_FINAL_QUESTION",
        {},
        now=100.0,
    )
    assert final_state.selected_question_id == FINAL_QUESTION_ID
    assert final_state.timer_deadline == (
        100.0 + FINAL_ANSWER_SECONDS + SOUND_DURATION_SECONDS
    )
    final_state, event_type = transition_game_state(
        final_state,
        "TIMER_EXPIRED",
        {"sound_event_id": final_state.sound_event_id},
        now=final_state.timer_deadline,
    )
    assert event_type == "FINAL_ANSWER_TIME_EXPIRED"
    final_state, _ = transition_game_state(
        final_state,
        "REVEAL_FINAL_ANSWER",
        {},
    )
    final_state, event_type = transition_game_state(
        final_state,
        "RESOLVE_FINAL_WAGER",
        {"player_index": 0, "result": "award"},
    )
    assert event_type == "FINAL_WAGER_RESOLVED"
    assert final_state.status == "finished"
    assert final_state.scores == (1600, 0, -100)
    assert final_state.score_history[-1].source == "final"
    assert game_state_from_dict(game_state_to_dict(final_state)) == final_state


def test_start_game_rejects_round_two_root_reuse_when_enabled():
    payload = _start_game_payload()
    payload["round_2_excludes_roots"] = True
    with pytest.raises(
        InvalidGameCommand,
        match="cannot use a Round 1 Level 1 category",
    ):
        transition_game_state(initial_game_state(), "START_GAME", payload)


def test_buzzer_rules_allow_only_one_player_and_close_correct_answers(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "buzzer-game.sqlite3")
    initial = repository.initialize()
    assert initial.buzzer_state == "CLOSED"
    repository.apply_command(
        "start",
        "START_GAME",
        _start_game_payload(),
    )
    repository.apply_command(
        "select",
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_1"},
    )
    opened = repository.apply_command(
        "open-buzzers",
        "OPEN_BUZZERS",
        {},
        now=1000,
    )
    assert opened.state.phase == "buzz_open"
    assert opened.state.buzzer_state == "OPEN"
    assert opened.state.eligible_player_indices == (0, 1, 2)

    first_buzz = repository.apply_command(
        "first-buzz",
        "SUBMIT_BUZZ",
        {"key": "ControlLeft"},
        now=1001,
    )
    assert first_buzz.state.phase == "answering"
    assert first_buzz.state.buzzer_state == "LOCKED"
    assert first_buzz.state.buzzed_player_index == 0
    assert first_buzz.state.eligible_player_indices == (0, 1, 2)

    ignored_buzz = repository.apply_command(
        "second-buzz-too-early",
        "SUBMIT_BUZZ",
        {"key": "Space"},
        now=1002,
    )
    assert ignored_buzz.event is None
    assert ignored_buzz.state.buzzed_player_index == 0

    correct = repository.apply_command(
        "correct",
        "MARK_ANSWER_CORRECT",
        {},
        now=1003,
    )
    assert correct.state.buzzer_state == "CLOSED"
    closed = repository.apply_command(
        "close",
        "CLOSE_QUESTION",
        {},
        now=1004,
    )
    assert closed.state.phase == "ready"
    assert closed.state.question_history[-1].result == "correct"
    assert "round_1_category_1_question_1" in closed.state.used_question_ids


def test_incorrect_answer_reopens_buzzer_for_remaining_players(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "buzzer-chances.sqlite3")
    repository.initialize()
    repository.apply_command(
        "start",
        "START_GAME",
        _start_game_payload(),
    )
    repository.apply_command(
        "select",
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_1"},
    )

    ignored_while_closed = repository.apply_command(
        "buzz-while-closed",
        "SUBMIT_BUZZ",
        {"key": "Space"},
        now=999,
    )
    assert ignored_while_closed.event is None

    opened = repository.apply_command(
        "open-buzzers",
        "OPEN_BUZZERS",
        {},
        now=1000,
    )
    assert opened.state.buzzer_state == "OPEN"
    assert opened.state.timer_deadline == (
        1000 + BUZZ_SECONDS + SOUND_DURATION_SECONDS
    )

    first_buzz = repository.apply_command(
        "buzz-player-one",
        "SUBMIT_BUZZ",
        {"key": "ControlLeft"},
        now=1001,
    )
    assert first_buzz.state.buzzer_state == "LOCKED"
    chance = repository.apply_command(
        "chance-player-two",
        "CHANCE_REMAINING",
        {},
        now=1002,
    )
    assert chance.state.buzzer_state == "OPEN"
    assert chance.state.eligible_player_indices == (1, 2)
    assert chance.state.timer_deadline == (
        1002 + BUZZ_SECONDS + SOUND_DURATION_SECONDS
    )

    ignored_ineligible = repository.apply_command(
        "buzz-player-one-again",
        "SUBMIT_BUZZ",
        {"key": "ControlLeft"},
        now=1003,
    )
    assert ignored_ineligible.event is None
    assert ignored_ineligible.state.buzzer_state == "OPEN"

    second_buzz = repository.apply_command(
        "buzz-player-two",
        "SUBMIT_BUZZ",
        {"key": "Space"},
        now=1004,
    )
    assert second_buzz.state.buzzer_state == "LOCKED"
    assert second_buzz.state.buzzed_player_index == 1
    next_chance = repository.apply_command(
        "chance-player-three",
        "CHANCE_REMAINING",
        {},
        now=1005,
    )
    assert next_chance.state.buzzer_state == "OPEN"
    assert next_chance.state.eligible_player_indices == (2,)

    third_buzz = repository.apply_command(
        "buzz-player-three",
        "SUBMIT_BUZZ",
        {"key": "NumpadEnter"},
        now=1006,
    )
    exhausted = repository.apply_command(
        "no-players-left",
        "CHANCE_REMAINING",
        {},
        now=1007,
    )
    assert third_buzz.state.buzzer_state == "LOCKED"
    assert exhausted.event is not None
    assert exhausted.event.event_type == "CHANCE_EXHAUSTED"
    assert exhausted.state.buzzer_state == "CLOSED"
    assert exhausted.state.eligible_player_indices == ()


def test_backend_timer_expires_and_publishes_without_streamlit_polling(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "timer-game.sqlite3")
    repository.initialize()
    repository.apply_command(
        "start",
        "START_GAME",
        _start_game_payload(),
    )
    repository.apply_command(
        "select",
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_1"},
    )
    repository.apply_command(
        "open-buzzers",
        "OPEN_BUZZERS",
        {},
        now=time.time() - 10,
    )

    events: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        events.append(event)

    service = GameService(repository, publish)

    async def expire() -> None:
        await service.initialize()
        await asyncio.sleep(0.05)
        await service.shutdown()

    asyncio.run(expire())

    assert repository.load_state().phase == "awaiting_host"
    assert repository.load_state().buzzer_state == "CLOSED"
    assert events[-1]["type"] == "BUZZ_WINDOW_CLOSED"
    assert repository.load_state().last_answer_result == "no_answer"
    assert repository.load_state().feedback == "No player clicked for question."


def test_controller_websocket_accepts_buzz_and_broadcasts_state(
    monkeypatch,
    tmp_path,
):
    repository = SQLiteGameRepository(tmp_path / "controller-buzzer.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        with client.websocket_connect("/ws/controller") as controller_socket:
            sync_event = controller_socket.receive_json()
            assert sync_event["type"] == "STATE_SYNC"

            for command_type, payload, expected_event in (
                ("START_GAME", _start_game_payload(), "GAME_STARTED"),
                (
                    "SELECT_QUESTION",
                    {"question_id": "round_1_category_1_question_1"},
                    "QUESTION_SELECTED",
                ),
                ("OPEN_BUZZERS", {}, "BUZZERS_OPENED"),
            ):
                response = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": command_type,
                        "payload": payload,
                    },
                )
                assert response.status_code == 200
                assert controller_socket.receive_json()["type"] == expected_event

            controller_socket.send_json(
                {"type": "buzz", "key": "Space"}
            )
            buzz_event = controller_socket.receive_json()

            assert buzz_event["type"] == "PLAYER_BUZZED"
            assert buzz_event["payload"]["state"]["buzzed_player_index"] == 1
            assert buzz_event["payload"]["state"]["buzzer_state"] == "LOCKED"


def test_fastapi_initial_sync_commands_and_broadcast(monkeypatch, tmp_path):
    repository = SQLiteGameRepository(tmp_path / "api-game.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        with client.websocket_connect("/ws/question") as question_socket:
            question_sync = question_socket.receive_json()
            assert question_sync["type"] == "STATE_SYNC"
            assert question_sync["payload"]["state"]["state_version"] == 0

            with client.websocket_connect("/ws/scoreboard") as score_socket:
                score_sync = score_socket.receive_json()
                assert score_sync["type"] == "STATE_SYNC"
                question_page = client.get("/display/question")
                scoreboard_page = client.get("/display/scoreboard")
                display_script = client.get("/static/display.js")
                assert question_page.status_code == 200
                assert scoreboard_page.status_code == 200
                assert "welcome-screen" in question_page.text
                assert "<h1>Va banque!</h1>" in question_page.text
                assert (
                    'id="question-board" class="question-board hidden"'
                    in question_page.text
                )
                assert "display.js?v=29" in question_page.text
                assert 'id="answer-text"' not in question_page.text
                assert 'id="board-intro"' not in question_page.text
                assert question_page.headers["cache-control"] == "no-store"
                assert "team-scores" in scoreboard_page.text
                assert 'id="buzzer-status"' not in scoreboard_page.text
                assert "new WebSocket" in display_script.text
                assert 'id="fullscreen-toggle"' in question_page.text
                assert 'id="fullscreen-toggle"' in scoreboard_page.text

                started = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "START_GAME",
                        "payload": _start_game_payload(("A", "B", "C")),
                    },
                )
                assert started.status_code == 200
                assert started.json()["event"]["type"] == "GAME_STARTED"
                question_started = question_socket.receive_json()
                assert question_started["type"] == "GAME_STARTED"
                public_state = question_started["payload"]["state"]
                assert "answer_text" not in public_state
                assert public_state["question_text"] == ""
                assert all(
                    "questions" not in category
                    for category in public_state["quiz_categories"]
                )
                assert score_socket.receive_json()["type"] == "GAME_STARTED"

                animation_started = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "START_BOARD_ANIMATION",
                        "payload": {},
                    },
                )
                assert animation_started.status_code == 200
                assert (
                    animation_started.json()["event"]["type"]
                    == "BOARD_ANIMATION_STARTED"
                )
                assert (
                    animation_started.json()["state"]["board_animation_id"]
                )
                assert (
                    question_socket.receive_json()["type"]
                    == "BOARD_ANIMATION_STARTED"
                )
                assert (
                    score_socket.receive_json()["type"]
                    == "BOARD_ANIMATION_STARTED"
                )

                selected = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "SELECT_QUESTION",
                        "payload": {
                            "question_id": "round_1_category_2_question_3"
                        },
                    },
                )
                assert selected.status_code == 200
                question_event = question_socket.receive_json()
                assert question_event["type"] == "QUESTION_SELECTED"
                public_state = question_event["payload"]["state"]
                assert public_state["question_revealed"] is True
                assert public_state["question_text"] == (
                    "Clue 2 question 3"
                )
                assert "answer_text" not in public_state
                assert "answer_text" not in public_state["selected_question"]
                assert "Answer 2 question 3" not in json.dumps(public_state)
                assert started.json()["state"]["quiz_categories"][1][
                    "questions"
                ][2]["answer"] == "Answer 2 question 3"
                assert score_socket.receive_json()["type"] == "QUESTION_SELECTED"

                opened = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "OPEN_BUZZERS",
                        "payload": {},
                    },
                )
                assert opened.status_code == 200
                assert question_socket.receive_json()["type"] == "BUZZERS_OPENED"
                assert score_socket.receive_json()["type"] == "BUZZERS_OPENED"

                question_socket.send_json(
                    {"type": "buzz", "key": "ControlLeft"}
                )
                buzz_event = question_socket.receive_json()
                assert buzz_event["type"] == "PLAYER_BUZZED"
                assert buzz_event["payload"]["state"]["buzzed_player_index"] == 0
                assert buzz_event["payload"]["state"]["buzzer_state"] == "LOCKED"
                scoreboard_buzz = score_socket.receive_json()
                assert scoreboard_buzz["type"] == "PLAYER_BUZZED"
                assert (
                    scoreboard_buzz["payload"]["state"]["buzzer_state"]
                    == "LOCKED"
                )
                score_command_id = str(uuid4())
                updated_score = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": score_command_id,
                        "type": "ADJUST_SCORE",
                        "payload": {"team_index": 0, "delta": 250},
                    },
                )
                assert updated_score.status_code == 200
                assert updated_score.json()["event"]["type"] == "SCORE_UPDATED"
                score_event = score_socket.receive_json()
                assert score_event["type"] == "SCORE_UPDATED"
                assert score_event["payload"]["state"]["teams"][0]["score"] == 250
                repeated_score = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": score_command_id,
                        "type": "ADJUST_SCORE",
                        "payload": {"team_index": 0, "delta": 250},
                    },
                )
                assert repeated_score.json()["duplicate"] is True
                assert repeated_score.json()["state"]["teams"][0]["score"] == 250

                unauthorized = client.post(
                    "/api/commands",
                    json={
                        "command_id": str(uuid4()),
                        "type": "REVEAL_QUESTION",
                        "payload": {},
                    },
                )
                assert unauthorized.status_code == 401


def test_animation_display_route_and_websocket_commands(monkeypatch, tmp_path):
    repository = SQLiteGameRepository(tmp_path / "animation-game.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        animation_page = client.get("/display/animation")
        assert animation_page.status_code == 200
        assert animation_page.headers["cache-control"] == "no-store"
        assert "<title>Vabanque Animation Display</title>" in animation_page.text
        assert 'data-display="animation"' in animation_page.text
        assert "<h1>VA BANQUE!</h1>" in animation_page.text
        assert 'id="board-intro"' in animation_page.text
        assert 'id="board-intro-current"' in animation_page.text
        assert 'id="board-intro-next"' in animation_page.text
        assert 'id="selected-question"' in animation_page.text
        assert 'id="premia-title"' in animation_page.text
        assert 'id="question-text"' in animation_page.text
        assert 'id="selected-category"' in animation_page.text
        assert 'id="selected-label"' in animation_page.text
        assert 'id="answer-text"' not in animation_page.text
        assert "display.css?v=38" in animation_page.text
        assert "display.js?v=29" in animation_page.text
        assert 'id="question-feedback"' not in animation_page.text

        with client.websocket_connect("/ws/animation") as animation_socket:
            assert animation_socket.receive_json()["type"] == "STATE_SYNC"

            started = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "START_GAME",
                    "payload": _start_game_payload(),
                },
            )
            assert started.status_code == 200
            assert animation_socket.receive_json()["type"] == "GAME_STARTED"

            animation_started = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "START_BOARD_ANIMATION",
                    "payload": {},
                },
            )
            assert animation_started.status_code == 200
            assert (
                animation_started.json()["event"]["type"]
                == "BOARD_ANIMATION_STARTED"
            )
            assert (
                animation_socket.receive_json()["type"]
                == "BOARD_ANIMATION_STARTED"
            )

            selected = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "SELECT_QUESTION",
                    "payload": {
                        "question_id": "round_1_category_2_question_1",
                    },
                },
            )
            assert selected.status_code == 200
            selected_event = animation_socket.receive_json()
            assert selected_event["type"] == "QUESTION_SELECTED"
            selected_state = selected_event["payload"]["state"]
            assert (
                selected_state["selected_question_id"]
                == "round_1_category_2_question_1"
            )
            assert selected_state["selected_question"] is not None


def test_game_setup_requires_six_inventory_categories_before_starting(
    monkeypatch,
):
    saved_categories = _saved_category_records(12)
    state_box = [initial_game_state()]
    sent_commands: list[tuple[str, dict[str, object]]] = []

    def fake_send_command(
        command_type: str,
        payload: dict[str, object] | None = None,
    ) -> CommandReceipt:
        command_payload = payload or {}
        sent_commands.append((command_type, command_payload))
        transition = transition_game_state(
            state_box[0],
            command_type,
            command_payload,
        )
        if transition is not None:
            state_box[0] = transition[0]
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui, "load_saved_categories", lambda: saved_categories)
    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )
    _open_setup_expanders(monkeypatch)

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)
    assert {expander.label for expander in app.expander} == {
        "Round 1",
        "Round 2",
        "Final",
    }
    premia_slider_keys = {
        slider.key: slider
        for slider in app.slider
        if slider.key
        and slider.key.startswith("vabanque-premia-row-slider-")
    }
    assert {
        key: slider.value for key, slider in premia_slider_keys.items()
    } == {
        "vabanque-premia-row-slider-0": 0.03,
        "vabanque-premia-row-slider-1": 0.07,
        "vabanque-premia-row-slider-2": 0.30,
        "vabanque-premia-row-slider-3": 0.40,
        "vabanque-premia-row-slider-4": 0.20,
    }
    next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-premia-row-input-0"
    ).set_value(0.45).run()
    assert next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-premia-row-slider-0"
    ).value == 0.45
    next(
        button
        for button in app.button
        if button.key == "vabanque-validate-premia-probabilities"
    ).click().run()
    assert {
        slider.key: slider.value
        for slider in app.slider
        if slider.key
        and slider.key.startswith("vabanque-premia-row-slider-")
    } == {
        "vabanque-premia-row-slider-0": 0.03,
        "vabanque-premia-row-slider-1": 0.07,
        "vabanque-premia-row-slider-2": 0.30,
        "vabanque-premia-row-slider-3": 0.40,
        "vabanque-premia-row-slider-4": 0.20,
    }

    category_picker = next(
        picker
        for picker in app.multiselect
        if picker.key == "vabanque-setup-round-1-category-record-ids"
    )
    category_picker.set_value([1, 2, 3, 4, 5]).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)

    category_picker = next(
        picker
        for picker in app.multiselect
        if picker.key == "vabanque-setup-round-1-category-record-ids"
    )
    category_picker.set_value([1, 2, 3, 4, 5, 6, 7]).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)

    category_picker = next(
        picker
        for picker in app.multiselect
        if picker.key == "vabanque-setup-round-1-category-record-ids"
    )
    category_picker.set_value([1, 2, 3, 4, 5, 6]).run()
    assert not app.exception
    finalize_button = next(
        button
        for button in app.button
        if button.key == "vabanque-setup-round-1-finalize-existing"
    )
    finalize_button.click().run()

    assert not app.exception
    assert sent_commands == []
    quiz_categories = app.session_state["vabanque-setup-round-1-payload"]
    assert len(quiz_categories) == 6
    assert quiz_categories[0]["questions"][0] == {
        "clue": "Inventory clue 1-1",
        "answer": "Inventory answer 1-1",
    }
    assert tuple(
        next(
            picker
            for picker in app.multiselect
            if picker.key == "vabanque-setup-round-1-category-record-ids"
        ).options
    ) == tuple(
        f"Inventory Category {number} (Test hierarchy) - inventory #{number}"
        for number in range(1, 13)
    )
    assert not any(button.label == "Start Quiz" for button in app.button)


def test_game_can_load_saved_full_rounds_and_reject_used_rounds(monkeypatch):
    state_box = [initial_game_state()]
    sent_commands: list[tuple[str, dict[str, object]]] = []

    def fake_send_command(
        command_type: str,
        payload: dict[str, object] | None = None,
    ) -> CommandReceipt:
        command_payload = payload or {}
        sent_commands.append((command_type, command_payload))
        transition = transition_game_state(
            state_box[0],
            command_type,
            command_payload,
        )
        if transition is not None:
            state_box[0] = transition[0]
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui, "load_saved_categories", _saved_category_records)
    monkeypatch.setattr(ui, "load_saved_rounds", _saved_round_records)
    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )
    _open_setup_expanders(monkeypatch)

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception

    next(
        radio
        for radio in app.radio
        if radio.key == "vabanque-setup-round-1-selection-mode"
    ).set_value("Select whole rounds").run()
    round_picker = next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == "vabanque-setup-round-1-saved-round-record-id"
    )
    assert tuple(round_picker.options) == (
        "Full round #42 - 2026-12-24T12:00:00+00:00",
        "Full round #41 - 2026-12-24T12:01:00+00:00",
    )
    round_picker.set_value(42).run()
    next(
        button
        for button in app.button
        if button.key == "vabanque-setup-round-1-finalize-existing"
    ).click().run()

    assert not app.exception
    assert sent_commands == []
    quiz_categories = app.session_state["vabanque-setup-round-1-payload"]
    assert len(quiz_categories) == 6
    assert quiz_categories[0]["category"] == "Full Round 42 Category 1"
    assert quiz_categories[0]["questions"][0] == {
        "clue": "Full-round clue 42-1-1",
        "answer": "Full-round answer 42-1-1",
    }
    assert tuple(
        category["source_record_id"] for category in quiz_categories
    ) == tuple(range(-247, -253, -1))

    next(
        radio
        for radio in app.radio
        if radio.key == "vabanque-setup-round-2-selection-mode"
    ).set_value("Select whole rounds").run()
    round_picker = next(
        selectbox
        for selectbox in app.selectbox
        if selectbox.key == "vabanque-setup-round-2-saved-round-record-id"
    )
    assert tuple(round_picker.options) == (
        "Full round #41 - 2026-12-24T12:01:00+00:00",
    )
    assert state_box[0].status == "not_started"
    assert not any(button.label == "Start Quiz" for button in app.button)


def test_controller_board_sends_unique_question_id_and_highlights_tile(
    monkeypatch,
):
    initial_state = initial_game_state()
    initial_state = replace(
        initial_state,
        status="active",
        teams=(
            replace(initial_state.teams[0], name="Radek"),
            initial_state.teams[1],
            initial_state.teams[2],
        ),
    )
    state_box = [initial_state]
    sent_commands: list[tuple[str, dict[str, object]]] = []

    def fake_send_command(
        command_type: str,
        payload: dict[str, object] | None = None,
    ) -> CommandReceipt:
        command_payload = payload or {}
        sent_commands.append((command_type, command_payload))
        transition = transition_game_state(
            state_box[0],
            command_type,
            command_payload,
        )
        if transition is not None:
            state_box[0] = replace(
                transition[0],
                state_version=state_box[0].state_version + 1,
            )
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(
        ui,
        "load_saved_categories",
        lambda: _saved_category_records(),
    )
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )
    rendered_timers: list[tuple[str, float | None, int, int]] = []
    monkeypatch.setattr(
        components,
        "render_phase_timer",
        lambda label, deadline, *, font_size_px, box_height_px: (
            rendered_timers.append(
                (label, deadline, font_size_px, box_height_px)
            )
        ),
    )
    rendered_text_areas: list[tuple[str, int]] = []
    render_text_area = ui._render_controller_text_area

    def capture_text_area(
        label: str,
        *,
        value: str,
        key: str,
        height: int,
    ) -> None:
        rendered_text_areas.append((label, height))
        render_text_area(label, value=value, key=key, height=height)

    monkeypatch.setattr(ui, "_render_controller_text_area", capture_text_area)

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception
    assert len(app.info) == 0
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert {
        "Question to be read",
        "Answer",
        "Information",
    }.issubset(panel_text_areas)
    assert panel_text_areas["Question to be read"].value == (
        ""
    )
    assert panel_text_areas["Answer"].value == ""
    font_sliders = {
        slider.key: slider
        for slider in app.slider
        if slider.key
        and slider.key.startswith("vabanque-animation-font-")
    }
    assert len(font_sliders) == 6
    host_display_sliders = {
        slider.key: slider
        for slider in app.slider
        if slider.key and slider.key.startswith("vabanque-host-display-")
    }
    assert len(host_display_sliders) == 5
    question_cell_height_key = (
        "vabanque-host-display-question_cell_height_px"
    )
    assert {
        key: slider.value for key, slider in font_sliders.items()
    } == {
        "vabanque-animation-font-opening_title": 314,
        "vabanque-animation-font-sliding_title": 155,
        "vabanque-animation-font-sliding_category": 128,
        "vabanque-animation-font-board_values": 115,
        "vabanque-animation-font-board_categories": 34,
        "vabanque-animation-font-selected_question": 103,
    }
    assert {
        key: slider.value for key, slider in host_display_sliders.items()
    } == {
        "vabanque-host-display-question_cell_height_px": 42,
        "vabanque-host-display-category_cell_height_px": 78,
        "vabanque-host-display-question_value_font_size_px": 56,
        "vabanque-host-display-category_font_size_px": 21,
        "vabanque-host-display-controller_text_font_size_px": 17,
    }
    font_sliders["vabanque-animation-font-opening_title"].set_value(
        125
    ).run()
    assert state_box[0].animation_font_settings.opening_title == 125
    board_values_key = "vabanque-animation-font-board_values"
    app.session_state[board_values_key] = 90
    updated_state, _ = transition_game_state(
        state_box[0],
        "SET_ANIMATION_FONT_SETTING",
        {"setting": "sliding_title", "value": 121},
    )
    state_box[0] = replace(
        updated_state,
        state_version=state_box[0].state_version + 1,
    )
    app.run()
    updated_font_sliders = {
        slider.key: slider
        for slider in app.slider
        if slider.key
        and slider.key.startswith("vabanque-animation-font-")
    }
    assert updated_font_sliders[board_values_key].value == 115
    assert updated_font_sliders[
        "vabanque-animation-font-sliding_title"
    ].value == 121
    app.session_state[question_cell_height_key] = 73
    updated_state, _ = transition_game_state(
        state_box[0],
        "SET_HOST_DISPLAY_SETTING",
        {"setting": "controller_text_font_size_px", "value": 48},
    )
    state_box[0] = replace(
        updated_state,
        state_version=state_box[0].state_version + 1,
    )
    app.run()
    updated_host_display_sliders = {
        slider.key: slider
        for slider in app.slider
        if slider.key and slider.key.startswith("vabanque-host-display-")
    }
    assert updated_host_display_sliders[question_cell_height_key].value == 42
    assert updated_host_display_sliders[
        "vabanque-host-display-controller_text_font_size_px"
    ].value == 48
    assert rendered_timers[-1] == ("Time to buzzer", None, 48, 78)
    assert rendered_text_areas[-3:] == [
        ("Question to be read", 78),
        ("Answer", 78),
        ("Information", 78),
    ]
    initial_score_buttons = [
        button
        for button in app.button
        if button.key
        and (
            button.key.startswith("vabanque-award-")
            or button.key.startswith("vabanque-deduct-")
        )
    ]
    assert len(initial_score_buttons) == 6
    assert all(not button.disabled for button in initial_score_buttons)
    assert next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-score-adjustment"
    ).value == 100
    panel_buttons = {
        button.key: button
        for button in app.button
        if button.key in {
            "vabanque-open-buzzers",
            "vabanque-answer-correct",
            "vabanque-chance-remaining",
            "vabanque-close-question",
        }
    }
    assert len(panel_buttons) == 4
    assert all(button.disabled for button in panel_buttons.values())

    question_buttons = [
        button
        for button in app.button
        if button.key and button.key.startswith("vabanque-question-")
    ]
    assert len(question_buttons) == 30
    assert all(not button.disabled for button in question_buttons)

    target_id = "round_1_category_2_question_4"
    target_button = next(
        button
        for button in question_buttons
        if button.key == f"vabanque-question-{target_id}"
    )
    target_button.click().run()

    assert sent_commands[-1] == (
        "SELECT_QUESTION",
        {"question_id": target_id},
    )
    assert state_box[0].selected_question_id == target_id
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Question to be read"].value == (
        "Question Category 2 400"
    )
    assert panel_text_areas["Answer"].value == "Answer Category 2 400"
    points_input = next(
        number_input
        for number_input in app.number_input
        if number_input.key == "vabanque-score-adjustment"
    )
    assert points_input.value == 400
    assert points_input.disabled
    score_buttons = [
        button
        for button in app.button
        if button.key
        and (
            button.key.startswith("vabanque-award-")
            or button.key.startswith("vabanque-deduct-")
        )
    ]
    assert len(score_buttons) == 6
    assert all(not button.disabled for button in score_buttons)
    next(
        button
        for button in app.button
        if button.key == "vabanque-award-1"
    ).click().run()
    assert state_box[0].scores == (0, 400, 0)
    assert state_box[0].score_history[-1].team_index == 1
    next(
        button
        for button in app.button
        if button.key == "vabanque-revert-score"
    ).click().run()
    assert state_box[0].scores == (0, 0, 0)

    next(
        button
        for button in app.button
        if button.key == "vabanque-open-buzzers"
    ).click().run()
    assert state_box[0].phase == "buzz_open"
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Information"].value == "Buzzer Open"

    fake_send_command("SUBMIT_BUZZ", {"key": "ControlLeft"})
    app.run()
    assert state_box[0].phase == "answering"
    assert state_box[0].buzzer_state == "LOCKED"
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Information"].value == (
        "Radek Takes the question — Buzzer Locked"
    )
    award_button = next(
        button
        for button in app.button
        if button.key == "vabanque-award-0"
    )
    other_award_button = next(
        button
        for button in app.button
        if button.key == "vabanque-award-1"
    )
    assert not award_button.disabled
    assert not other_award_button.disabled
    award_button.click().run()
    assert state_box[0].scores == (400, 0, 0)
    assert state_box[0].score_history[-1].delta == 400
    next(
        button for button in app.button if button.key == "vabanque-revert-score"
    ).click().run()
    assert state_box[0].scores == (0, 0, 0)
    assert state_box[0].score_history == ()

    next(
        button
        for button in app.button
        if button.key == "vabanque-score-edit-1"
    ).click().run()
    plus_button = next(
        button
        for button in app.button
        if button.key == "vabanque-score-plus-1"
    )
    plus_button.click().run()
    assert state_box[0].scores == (0, 100, 0)
    next(
        button
        for button in app.button
        if button.key == "vabanque-score-history"
    ).click().run()
    assert any(
        "Question ID" in markdown.value for markdown in app.markdown
    )
    assert any(
        "round_1_category_2_question_4" in markdown.value
        for markdown in app.markdown
    )
    next(
        button for button in app.button if button.key == "vabanque-revert-score"
    ).click().run()
    assert state_box[0].scores == (0, 0, 0)
    assert state_box[0].score_history == ()
    panel_buttons = {
        button.key: button
        for button in app.button
        if button.key in {
            "vabanque-open-buzzers",
            "vabanque-answer-correct",
            "vabanque-chance-remaining",
            "vabanque-close-question",
        }
    }
    assert panel_buttons["vabanque-open-buzzers"].disabled
    assert not panel_buttons["vabanque-answer-correct"].disabled
    assert any(
        f".st-key-vabanque-question-{target_id} button" in markdown.value
        for markdown in app.markdown
    )

    reset_button = next(
        button
        for button in app.button
        if button.key == "vabanque-reset-game"
    )
    reset_button.click().run()

    assert app.multiselect[0].label == "Select exactly 6 categories"
    assert not any(button.label == "Start Quiz" for button in app.button)
    assert len(
        [
            slider
            for slider in app.slider
            if slider.key
            and slider.key.startswith("vabanque-premia-row-slider-")
        ]
    ) == 5
